"""Refine gaze from normal use, wherever the user sits.

Three kinds of samples pair gaze features with a point the user was looking at:

* **taught** — the user looks at the pointer and double-clicks the top button. The most trusted
  samples (weight 1, like calibration dots); never dropped, and each one triggers a refit.
* **thumb** — a thumb (MOVE) press places the pointer by gaze, the wrist corrects it, and the user
  clicks. Features come from the 0.2 s aim window (weight 0.5).
* **click** — any other controller click. People look at what they click, so the gaze in the
  half second before the click is used (weight 0.3).
* **pause** — a thumb press where the wrist steered the pointer and it rested 0.5 s, then the
  thumb was released without a click (weight 0.15).

Thumb and click samples are accepted when the gaze was off by less than a few times the typical
error (``plausible_limit``, 250–700 pt). Inside the correction each click is weighted by how well
the other samples predict it (a leave-one-out check): clicks that agree with their neighbours count
fully, a click that contradicts them (the user looked elsewhere) fades to a tenth.

They are used at two levels:

* **local corrections** interpolate the residuals (point − model prediction) in gaze-feature
  space (a Gaussian process over head angles, eyes and head position). A narrow part pins each
  taught spot: the same gaze lands on it right after teaching. A wide part spans a whole display
  but only that head position, so one or two taught points shift the whole display for the seat
  they were taught from. Far from every sample the correction fades to none.
* **refits** of the 3D model move only how head position maps onto the screens (scale, centre,
  depth, head-turn lever arm, head-position scale); the angle and eye gains stay as calibrated.
  Two predictors are kept: the calibration plus corrections and the newest refit plus its own
  corrections. Every teach and accepted click scores both on where they would have put that
  gaze before it is learned (right screen, distance). Once there are enough of these events, the
  one with fewer wrong-screen jumps (then shorter distance) drives the pointer, switching only
  when the other is clearly ahead. Until then a held-out check of taught points decides, wrong
  screens first. The calibration file is never modified; ``reset`` returns to it.

Click samples are kept spread over head positions: at most a few per 5 cm cell of head position,
display and third of the display, replacing the oldest in the same cell, so sitting one way for a week does not erase
what was learned for another posture.
"""

from __future__ import annotations

import json
import math
import statistics
import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .gaze import GazeInput, GazeModel
from .gaze_geometry import GeometricGaze
from .head_map import display_index, layout_key
from .mouse_output import Rect

Point = tuple[float, float]


class GazeMap(Protocol):
    def apply(self, sample: Sequence[float | None]) -> Point: ...


@dataclass
class LearningSettings:
    max_click_delay_s: float = 3.0   # A thumb click must follow the end of the aim window this soon.
    # A click is plausible when the gaze was off by less than plausible_k × the typical error
    # (at least plausible_floor, at most plausible_max). Beyond that the user was looking
    # elsewhere or changed their mind.
    plausible_floor: float = 250.0
    plausible_k: float = 3.0
    plausible_max: float = 700.0
    typical_error: float = 150.0     # Typical error before anything is learned.
    # Clicks that disagree with the other samples fade out: their weight falls as
    # 1 / (1 + (d / (consistency_k × typical error))²), d = how far the others predict them off.
    consistency_k: float = 2.5
    min_consistency: float = 0.1
    pause_s: float = 0.5             # Thumb: the pointer rests this long after the wrist moved it.
    pause_weight: float = 0.15       # ... and the thumb is released without a click.
    pause_min_move: float = 15.0     # The wrist must have moved the pointer at least this far.
    free_window_s: tuple[float, float] = (0.5, 0.05)  # Gaze from 0.5 s to 0.05 s before a click.
    # Local corrections interpolate in gaze-feature space; a sample reaches about this far:
    angle_width: float = 6.0         # ... in head yaw and pitch, degrees,
    eye_width: float = 0.06          # ... in eye position,
    head_width_cm: float = 8.0       # ... and in head position.
    # A second, wide part spans a whole display but only that head position, so one or two
    # taught points shift the whole display for the seat they were taught from.
    wide_angle_width: float = 40.0
    wide_eye_width: float = 0.4
    wide_amp: float = 1.0            # Its share of the correction relative to the narrow part.
    taught_noise: float = 0.02       # How loosely a taught point is reproduced (0 = exactly).
    sample_noise: float = 0.1        # Thumb and click samples, divided by their weight.
    same_teach: float = 0.5          # Re-teaching within this (in widths) replaces the older point.
    max_local: float = 1500.0        # Largest correction, points.
    cell_cm: float = 5.0             # Click samples kept per cell of head position and display.
    per_cell: int = 6
    keep_clicks: int = 400
    refit_every: int = 5             # Try a refit after this many new click samples.
    min_refit_samples: int = 10      # Click samples needed before the first click refit.
    thumb_weight: float = 0.5
    click_weight: float = 0.3
    taught_weight: float = 1.0
    novel_boost: float = 1.0         # Extra weight for a head position nothing else covers (→ 2×).
    min_improvement: float = 0.95    # A refit must cut the held-out error by at least 5 %.
    calibration_fade: float = 10.0   # Calibration weight halves after this many click samples.
    # A 3D refit only moves how head position maps onto the screens (scale, centre, depth, the
    # head-turn lever arm); the angle and eye gains stay as calibrated. Fewer unknowns, so a few
    # taught points cannot bend the whole model.
    refit_params: tuple[str, ...] = ("cu", "cv", "log_s", "z", "px", "py", "log_kp", "dz")
    measure_last: int = 30           # Held-out measurement uses at most this many taught points.
    # Shadow scoring: both predictors (calibration + correction, refit + correction) are scored
    # on every teach and accepted click before it is learned. Once there are enough events, the
    # one in use changes only when the other is clearly ahead.
    shadow_keep: int = 200           # Events kept (and saved).
    shadow_window: int = 50          # The newest events compared.
    shadow_min: int = 10             # Events needed before real use decides.
    shadow_screens: int = 2          # Switch when the other has this many fewer wrong screens,
    shadow_travel: float = 0.9       # ... or as many and at most this × the median distance.
    lean_cm: float = 5.0             # Head this much farther than upright calibration = leaning back.
    novel_cm: float = 8.0            # Reported only: farther than this from every taught position.
    seat_cm: float = 5.0             # Measuring "unseen seat": hide every sample this close.


def median_features(samples: Sequence[GazeInput]) -> GazeInput | None:
    if not samples:
        return None
    width = max(len(sample) for sample in samples)
    features: list[float | None] = []
    for index in range(width):
        values = [s[index] for s in samples if index < len(s) and s[index] is not None]
        features.append(statistics.median(values) if len(values) * 2 >= len(samples) else None)
    if features[0] is None or features[1] is None:
        return None
    if len(features) >= 4 and (features[2] is None or features[3] is None):
        features[2] = features[3] = None  # Both eye values or neither.
        if len(features) > 7:
            features[7] = None
    return tuple(features)


def _rms(errors: list[float]) -> float:
    return math.sqrt(sum(e * e for e in errors) / len(errors)) if errors else 0.0


def _head(features: Sequence[float | None]) -> tuple[float, float, float] | None:
    if len(features) >= 7 and all(v is not None for v in features[4:7]):
        return float(features[4]), float(features[5]), float(features[6])
    return None


@dataclass
class Sample:
    features: GazeInput
    point: Point
    weight: float
    kind: str  # "taught", "thumb" or "click"
    order: int
    # Cached against the model in use: its prediction and the display it falls on.
    predicted: Point | None = None
    display: int | None = None
    spot: tuple[float, float] | None = field(default=None, repr=False)


class GazeLearner:
    def __init__(
        self,
        path: Path | None = None,
        settings: LearningSettings | None = None,
        background: bool = False,
    ) -> None:
        self.path = path
        self.settings = settings or LearningSettings()
        self.background = background  # Refit in a thread (the 3D model takes a moment to fit).
        self._thread_lock = threading.Lock()
        self._base: GazeModel | None = None
        self._displays: list[Rect] = []
        self._clear()

    def _clear(self) -> None:
        self.samples: list[Sample] = []
        self._order = 0
        self.errors: deque[float] = deque(maxlen=20)  # Prediction-to-click distance, points.
        # (error, display index, posture) for the per-screen and per-posture breakdown.
        self.breakdown: deque[tuple[float, int | None, str | None]] = deque(maxlen=60)
        self.counts = {"taught": 0, "thumb": 0, "click": 0, "pause": 0}
        # Clicks not learned from, by reason: no gaze before it, too far off, too late after aim.
        self.rejected_clicks = {"no_gaze": 0, "too_far": 0}
        self.typical = self.settings.typical_error  # Robust typical error, from the samples.
        self._consistency: dict[int, float] = {}    # Sample order -> consistency weight.
        self._paused: Point | None = None
        self.refits = self.rejected = self.since_refit = 0
        self.refined = False
        self._refitting = False
        self._ready: GazeModel | None = None
        self._aim: list[GazeInput] = []
        self._pending: tuple[GazeInput, Point, float] | None = None
        self._recent: deque[tuple[float, GazeInput]] = deque(maxlen=120)
        self.last_teach: dict[str, Any] | None = None
        self._solved: tuple[np.ndarray, np.ndarray] | None = None  # Interpolation, see correct().
        self.generalization: dict[str, Any] | None = None  # See measure().
        # Shadow scoring: one event per teach or accepted click, scored before it is learned:
        # {"kind", "new" (head far from known positions), "calibration"/"refit": [hit, distance]}.
        self.shadow: deque[dict[str, Any]] = deque(maxlen=self.settings.shadow_keep)
        self._active: GazeMap | None = None       # The model in use (base or a refit).
        self._refit_model: GazeMap | None = None  # The newest refit, used or not.
        self._helper: tuple[tuple, GazeLearner] | None = None  # Corrections for the other model.
        self.decided_by = "calibration"            # "calibration", "held-out" or "real use".

    @property
    def taught(self) -> list[Sample]:
        return [s for s in self.samples if s.kind == "taught"]

    @property
    def clicks(self) -> list[Sample]:
        return [s for s in self.samples if s.kind != "taught"]

    # Model lifecycle ---------------------------------------------------------------------------

    def start(self, base: GazeModel | None, displays: list[Rect]) -> GazeModel | None:
        """Use ``base`` (the saved calibration); return a saved refinement of it if there is one."""
        self._base, self._displays = base, displays
        self._clear()
        self._active = base
        data = self._read()
        if data is None:
            return None
        settings = self.settings
        rows = data.get("samples")
        if rows is None:  # Older files: separate click and taught lists.
            rows = [
                [r[0], r[1], float(r[2]) if len(r) > 2 else settings.thumb_weight, "thumb", i]
                for i, r in enumerate(data.get("clicks", []))
            ] + [[f, p, settings.taught_weight, "taught", 10_000 + i]
                 for i, (f, p) in enumerate(data.get("taught", []))]
        for f, p, w, kind, order in rows:
            self.samples.append(Sample(tuple(f), (p[0], p[1]), float(w), kind, int(order)))
        self._order = max((s.order for s in self.samples), default=-1) + 1
        self.refits = int(data.get("refits", 0))
        self.counts.update(data.get("counts") or {})
        model = GazeModel.from_dict(data["model"], displays) if data.get("model") else None
        self.refined = model is not None
        self._active = model or base
        self._refit_model = model
        self.shadow.extend(data.get("shadow") or [])
        self.decided_by = data.get("decided_by") or ("held-out" if model else "calibration")
        self._recache(model or base)
        if self.background and len(self.taught) >= 2 and base is not None:
            # Re-decide refit vs corrections with the current rules (and show the measurement).
            self._start_refit(model or base, "teach")
        return model

    def rebase(self, base: GazeModel, displays: list[Rect]) -> None:
        """The calibration grew (a posture or a screen was added): keep the samples, drop the
        refined model (it was fitted around the old calibration), re-anchor the corrections."""
        with self._thread_lock:
            self._base, self._displays = base, displays
            self._ready = None
            self.refined = False
            self._active, self._refit_model, self._helper = base, None, None
            self.shadow.clear()  # Scores were against the old calibration.
            self._recache(base)
        self._write(None, drop_model=True)

    def reset(self, base: GazeModel | None = None, displays: list[Rect] | None = None) -> None:
        """Forget everything learned (new calibration or the user asked)."""
        self._base = base if base is not None else self._base
        self._displays = displays if displays is not None else self._displays
        with self._thread_lock:
            self._clear()
            self._active = self._base
        if self.path is not None:
            self.path.unlink(missing_ok=True)

    # Posture -----------------------------------------------------------------------------------

    def posture(self, features: Sequence[float | None]) -> str | None:
        if len(features) < 7 or features[6] is None or not self._base:
            return None
        depths = [f[6] for f, _, _ in self._base.training if len(f) >= 7 and f[6] is not None]
        if not depths:
            return None
        upright = [d for d in depths if d - min(depths) <= self.settings.lean_cm]
        return "leaning back" if features[6] - statistics.median(upright) > self.settings.lean_cm else "upright"

    def _known_heads(self) -> list[tuple[float, float, float]]:
        known = [_head(f) for f, _, _ in (self._base.training if self._base else [])]
        known += [_head(s.features) for s in self.taught]
        return [h for h in known if h is not None]

    def novelty(self, features: Sequence[float | None]) -> float | None:
        """Distance (cm) from the head position to the nearest calibrated or taught position."""
        head = _head(features)
        known = self._known_heads()
        if head is None or not known:
            return None
        return round(min(math.dist(head, k) for k in known), 1)

    # Local corrections -------------------------------------------------------------------------

    def _display(self, point: Point) -> int | None:
        """The display under ``point``, or the nearest one (predictions can land just off)."""
        if not self._displays:
            return None
        inside = display_index(point, self._displays)
        if inside is not None:
            return inside
        return min(
            range(len(self._displays)),
            key=lambda i: math.hypot(
                max(self._displays[i][0] - point[0], 0.0, point[0] - self._displays[i][0] - self._displays[i][2]),
                max(self._displays[i][1] - point[1], 0.0, point[1] - self._displays[i][1] - self._displays[i][3]),
            ),
        )

    def _spot(self, point: Point, display: int) -> tuple[float, float]:
        left, top, width, height = self._displays[display]
        return (point[0] - left) / width, (point[1] - top) / height

    def _cache(self, sample: Sample, model: GazeMap | None) -> None:
        if model is None:
            sample.predicted = sample.display = sample.spot = None
            return
        sample.predicted = model.apply(sample.features)
        sample.display = self._display(sample.predicted)
        sample.spot = None if sample.display is None else self._spot(sample.predicted, sample.display)

    def _recache(self, model: GazeMap | None) -> None:
        for sample in self.samples:
            self._cache(sample, model)
        self._solved = None

    def _scaled(self, features: Sequence[float | None]) -> np.ndarray:
        """Gaze features in units of how far a sample reaches (NaN where not measured)."""
        settings = self.settings
        widths = (settings.angle_width,) * 2 + (settings.eye_width,) * 2 + (settings.head_width_cm,) * 3
        values = list(features[:7]) + [None] * (7 - len(features[:7]))
        return np.array([np.nan if v is None else float(v) / w for v, w in zip(values, widths, strict=True)])

    def _wide_ratio(self) -> np.ndarray:
        settings = self.settings
        return np.array([settings.wide_angle_width / settings.angle_width] * 2
                        + [settings.wide_eye_width / settings.eye_width] * 2 + [1.0] * 3)

    @staticmethod
    def _distance2(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Squared distances over the features both sides measured (broadcasts over rows)."""
        return np.nansum((a - b) ** 2, axis=-1)

    def _kernel(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Narrow (this spot) plus wide (this display, this head position) similarity."""
        ratio = self._wide_ratio()
        return np.exp(-0.5 * self._distance2(a, b)) + self.settings.wide_amp * np.exp(
            -0.5 * self._distance2(a / ratio, b / ratio)
        )

    def _solve(self) -> tuple[np.ndarray, np.ndarray] | None:
        if self._solved is not None:
            return self._solved
        rows = [s for s in self.samples if s.predicted is not None]
        if not rows:
            return None
        settings = self.settings
        X = np.array([self._scaled(s.features) for s in rows])
        Y = np.array([(s.point[0] - s.predicted[0], s.point[1] - s.predicted[1]) for s in rows])
        K = self._kernel(X[:, None, :], X[None, :, :])
        base_noise = np.array([
            (settings.taught_noise if s.kind == "taught" else settings.sample_noise) / max(s.weight, 1e-3)
            for s in rows
        ])
        # Consistency: how well the trend of the other samples (the wide part only: this display,
        # this seat) predicts each one. A near-duplicate that disagrees cannot vouch for itself.
        ratio = self._wide_ratio()
        trend = (1 + settings.wide_amp) * np.exp(
            -0.5 * self._distance2(X[:, None, :] / ratio, X[None, :, :] / ratio)
        )
        robust = np.array([s.kind != "taught" for s in rows])
        factor = np.ones(len(rows))
        for _ in range(3):  # Re-weight clicks by how well the others predict them.
            A = trend + np.diag(base_noise / factor)
            try:
                inverse = np.linalg.inv(A)
            except np.linalg.LinAlgError:
                inverse = np.linalg.pinv(A)
            # Leave-one-out residual of a Gaussian process: (A⁻¹ y)_i / (A⁻¹)_ii.
            loo = np.hypot(*((inverse @ Y) / np.diag(inverse)[:, None]).T)
            self.typical = float(np.clip(np.median(loo), 60.0, 400.0))
            if not robust.any():
                break
            scale = settings.consistency_k * self.typical
            factor = np.where(robust, np.maximum(1 / (1 + (loo / scale) ** 2), settings.min_consistency), 1.0)
        self._consistency = {s.order: float(f) for s, f in zip(rows, factor, strict=True) if s.kind != "taught"}
        try:
            alpha = np.linalg.solve(K + np.diag(base_noise / factor), Y)
        except np.linalg.LinAlgError:
            alpha = np.linalg.lstsq(K + np.diag(base_noise / factor), Y, rcond=None)[0]
        self._solved = (X, alpha)
        return self._solved

    def correct(self, point: Point, features: Sequence[float | None] = ()) -> Point:
        """``point`` (the model's prediction) plus the learned local correction.

        The residuals of the samples are interpolated in gaze-feature space (a Gaussian process):
        the same gaze as a taught point lands on that point, gazes between samples blend smoothly,
        and far from every sample the correction fades to none. Features rather than the predicted
        spot decide what is near, so two gazes the model confuses still get their own corrections.
        """
        solved = self._solve()
        if solved is None or not features:
            return point
        X, alpha = solved
        weights = self._kernel(X, self._scaled(features))
        shift = weights @ alpha
        size = float(np.hypot(*shift))
        if size > self.settings.max_local:
            shift *= self.settings.max_local / size
        return point[0] + float(shift[0]), point[1] + float(shift[1])

    # Samples -----------------------------------------------------------------------------------

    def recent_sample(self, now: float, sample: GazeInput) -> None:
        """Every fresh camera sample, so a click can look back at the gaze just before it."""
        self._recent.append((now, sample))

    def gaze_before(self, now: float) -> GazeInput | None:
        start, end = self.settings.free_window_s
        window = [s for t, s in self._recent if now - start <= t <= now - end]
        return median_features(window) if len(window) >= 3 else None

    def begin_aim(self) -> None:
        self._aim, self._pending = [], None

    def aim_sample(self, sample: GazeInput) -> None:
        self._aim.append(sample)

    def end_aim(self, now: float, placed: Point | None) -> None:
        features = median_features(self._aim)
        self._aim = []
        self._pending = (features, placed, now) if features is not None and placed else None

    def click(self, point: Point, now: float, current: GazeMap | None) -> GazeModel | None:
        """A button went down at ``point``. Returns a better model when a refit succeeded."""
        pending, self._pending = self._pending, None
        if current is None:
            return None
        settings = self.settings
        self._paused = None  # A click supersedes any pause in this press.
        if pending is not None and now - pending[2] <= settings.max_click_delay_s:
            features, placed, _ = pending
            off = math.dist(placed, point)
            kind, weight = "thumb", settings.thumb_weight
        else:
            features = self.gaze_before(now)
            if features is None:
                self.rejected_clicks["no_gaze"] += 1
                return None
            off = math.dist(self.correct(current.apply(features), features), point)
            kind, weight = "click", settings.click_weight
        if off > self.plausible_limit():
            self.rejected_clicks["too_far"] += 1
            return None
        self._score(features, point, kind)
        return self._add(features, point, weight, kind, current)

    def plausible_limit(self) -> float:
        """How far off gaze may be for a click to count: a few times the typical error."""
        settings = self.settings
        self._solve()  # Updates the typical error.
        return min(settings.plausible_max, max(settings.plausible_floor, settings.plausible_k * self.typical))

    def pause(self, point: Point) -> None:
        """Thumb held: the wrist moved the pointer and it has rested here (no click yet)."""
        pending = self._pending
        if pending is not None and math.dist(pending[1], point) >= self.settings.pause_min_move:
            self._paused = point

    def end_press(self, now: float, current: GazeMap | None) -> GazeModel | None:
        """Thumb released. If it rested after steering and was not clicked, learn weakly."""
        pending, paused = self._pending, self._paused
        self._pending = self._paused = None
        if current is None or pending is None or paused is None:
            return None
        if now - pending[2] > self.settings.max_click_delay_s + 5.0:
            return None
        if math.dist(pending[1], paused) > self.plausible_limit():
            self.rejected_clicks["too_far"] += 1
            return None
        return self._add(pending[0], paused, self.settings.pause_weight, "pause", current)

    def teach(self, features: GazeInput, point: Point, current: GazeMap | None) -> GazeModel | None:
        """The user was looking at ``point`` (double-clicked the top button)."""
        if current is None:
            return None
        error = math.dist(self.correct(current.apply(features), features), point)
        novelty = self.novelty(features)
        self._score(features, point, "taught")
        self.last_teach = {
            "point": [round(point[0]), round(point[1])], "error": round(error, 1),
            "new_position": novelty is not None and novelty > self.settings.head_width_cm,
        }
        self._store(features, point, self.settings.taught_weight, "taught", current, error)
        self.last_teach["after"] = round(math.dist(self.correct(current.apply(features), features), point), 1)
        return self._start_refit(current, "teach")

    def _store(self, features, point, weight, kind, current, error) -> Sample:
        self.errors.append(error)
        self.breakdown.append((error, display_index(point, self._displays), self.posture(features)))
        sample = Sample(features, point, weight, kind, self._order)
        self._order += 1
        self._cache(sample, current)
        if kind == "taught":
            self._replace_nearby(sample)
        self.samples.append(sample)
        self._solved = None
        self.counts[kind] += 1
        if kind != "taught":
            self._thin(sample)
        return sample

    def _cell(self, sample: Sample) -> tuple:
        """Display, 5 cm cell of head position, and third of the display (3 × 3) the gaze is in."""
        head = _head(sample.features)
        size = self.settings.cell_cm
        spot = None if sample.spot is None else tuple(min(2, max(0, int(v * 3))) for v in sample.spot)
        return (sample.display, None if head is None else tuple(round(v / size) for v in head), spot)

    def _thin(self, newest: Sample) -> None:
        """Keep click samples spread over head positions: drop the oldest in a full cell."""
        settings = self.settings
        cell = self._cell(newest)
        same = sorted((s for s in self.clicks if self._cell(s) == cell), key=lambda s: s.order)
        drop = {id(s) for s in same[: max(0, len(same) - settings.per_cell)]}
        clicks = sorted((s for s in self.clicks if id(s) not in drop), key=lambda s: s.order)
        drop |= {id(s) for s in clicks[: max(0, len(clicks) - settings.keep_clicks)]}
        if drop:
            self.samples = [s for s in self.samples if id(s) not in drop]
            self._solved = None

    def _replace_nearby(self, newest: Sample) -> None:
        """Teaching again at (almost) the same gaze replaces the older taught point."""
        here = self._scaled(newest.features)
        limit = self.settings.same_teach**2
        self.samples = [
            s for s in self.samples
            if s.kind != "taught" or float(self._distance2(self._scaled(s.features), here)) > limit
        ]

    def _add(self, features, point, weight, kind, current) -> GazeModel | None:
        error = math.dist(self.correct(current.apply(features), features), point)
        self._store(features, point, weight, kind, current, error)
        self.since_refit += 1
        settings = self.settings
        if self.since_refit >= settings.refit_every and len(self.clicks) >= settings.min_refit_samples:
            self.since_refit = 0
            return self._start_refit(current, "clicks")
        self._write(None)
        return None

    # Refits ------------------------------------------------------------------------------------

    def _start_refit(self, current: GazeMap, reason: str) -> GazeModel | None:
        if self._refitting:
            self._write(None)
            return None
        samples = list(self.samples)
        if not self.background:
            return self._accept(self._refit(current, samples, reason))
        self._refitting = True
        threading.Thread(
            target=self._refit_in_background, args=(current, samples, reason),
            name="gaze-refit", daemon=True,
        ).start()
        self._write(None)
        return None

    def take_refined(self) -> GazeModel | None:
        """A model refitted in the background, once (call from the mouse loop)."""
        with self._thread_lock:
            model, self._ready = self._ready, None
        return self._accept(model) if model is not None else None

    def _refit_in_background(self, current, samples, reason) -> None:
        try:
            model = self._refit(current, samples, reason)
        finally:
            self._refitting = False
        if model is None:
            self._write(None)
            return
        with self._thread_lock:
            self._ready = model

    def _accept(self, model: GazeModel | None) -> GazeModel | None:
        if model is None:
            self._write(None)
            return None
        self.refits += 1
        self.refined = model is not self._base
        self._active = model
        self._recache(model)  # Residuals are relative to the model in use.
        self._write(model if self.refined else None, drop_model=not self.refined)
        return model

    def _refit(self, current, samples: list[Sample], reason: str) -> GazeModel | None:
        """Refit the geometry, then decide which predictor to use. Returns the model to switch to
        (a refit, or the calibration again), or None to keep the current one."""
        try:
            candidate = self._fit(samples, current)
        except (ValueError, np.linalg.LinAlgError):
            self.rejected += 1
            return None
        self._refit_model = candidate  # Scored in the shadow even when not used.
        using_refit = current is not self._base
        verdict = self._shadow_verdict(using_refit)
        if verdict is not None:
            use_refit, self.decided_by = verdict, "real use"
        elif reason == "teach":
            use_refit = self._held_out_verdict(samples)
            if use_refit is None:
                self.rejected += 1
                return None  # Too few taught points to tell: corrections only.
            self.decided_by = "held-out"
        else:
            use_refit = using_refit  # Clicks alone do not switch before real use has decided.
        if use_refit:
            return candidate  # Also keeps a refit in use up to date.
        if using_refit and self._base is not None:
            return self._base  # An earlier refit no longer pays off.
        self.rejected += 1
        return None

    def _held_out_verdict(self, samples: list[Sample]) -> bool | None:
        """Refit or not, from held-out taught points: fewer wrong screens first, then a clearly
        lower mean distance (the mean counts the big misses, which a median hides)."""
        with_refit = self.measure(samples, refit=True)
        without = self.measure(samples, refit=False)
        if with_refit is None or without is None:
            return None

        def totals(result: dict[str, Any]) -> tuple[int, float]:
            parts = [result[k] for k in ("spot", "seat") if result.get(k)]
            if not parts:
                return 0, math.inf
            return sum(p["wrong"] for p in parts), statistics.mean(p["mean"] for p in parts)

        (wrong_r, mean_r), (wrong_c, mean_c) = totals(with_refit), totals(without)
        refit_wins = wrong_r < wrong_c or (wrong_r == wrong_c and mean_r <= mean_c * self.settings.min_improvement)
        self.generalization = {**(with_refit if refit_wins else without), "refit": refit_wins,
                               "other": {k: without.get(k) if refit_wins else with_refit.get(k)
                                         for k in ("spot", "seat")}}
        return refit_wins

    # Shadow scoring ----------------------------------------------------------------------------

    def _predict_with(self, model: GazeMap, features: GazeInput) -> Point:
        """Where ``model`` plus its own local correction would have put the gaze."""
        if model is self._active:
            return self.correct(model.apply(features), features)
        key = (id(model), len(self.samples), self._order)
        if self._helper is None or self._helper[0] != key:
            helper = GazeLearner(None, self.settings)
            helper._base, helper._displays = self._base, self._displays
            helper.samples = [Sample(s.features, s.point, s.weight, s.kind, s.order) for s in self.samples]
            helper._recache(model)
            self._helper = (key, helper)
        return self._helper[1].correct(model.apply(features), features)

    def _score(self, features: GazeInput, point: Point, kind: str) -> None:
        """Score both predictors on this event, before it is learned."""
        if self._base is None:
            return
        novelty = self.novelty(features)
        event: dict[str, Any] = {"kind": kind, "new": novelty is not None and novelty > self.settings.novel_cm}
        target = self._display(point)
        for name, model in (("calibration", self._base), ("refit", self._refit_model)):
            if model is None:
                continue
            guess = self._predict_with(model, features)
            event[name] = [int(self._display(guess) == target), round(math.dist(guess, point), 1)]
        self.shadow.append(event)

    def _shadow_verdict(self, using_refit: bool) -> bool | None:
        """Use the refit? From real-use scores, or None while there are too few events. Switches
        only when the other predictor is clearly ahead."""
        settings = self.settings
        both = [e for e in self.shadow if "calibration" in e and "refit" in e][-settings.shadow_window:]
        if len(both) < settings.shadow_min:
            return None
        current, other = ("refit", "calibration") if using_refit else ("calibration", "refit")
        wrong = {name: sum(1 - e[name][0] for e in both) for name in (current, other)}
        travel = {name: statistics.median(e[name][1] for e in both) for name in (current, other)}
        switch = wrong[other] <= wrong[current] - settings.shadow_screens or (
            wrong[other] <= wrong[current] and travel[other] <= travel[current] * settings.shadow_travel
        )
        return (other == "refit") if switch else using_refit

    def _shadow_summary(self) -> dict[str, Any]:
        def stats(rows: list[list[float]]) -> dict[str, Any] | None:
            if not rows:
                return None
            return {"events": len(rows), "wrong": int(sum(1 - r[0] for r in rows)),
                    "distance": round(statistics.median(r[1] for r in rows), 1)}

        recent = list(self.shadow)[-self.settings.shadow_window:]
        out: dict[str, Any] = {}
        for name in ("calibration", "refit"):
            rows = [e for e in recent if name in e]
            out[name] = {
                "all": stats([e[name] for e in rows]),
                "known": stats([e[name] for e in rows if not e.get("new")]),
                "new": stats([e[name] for e in rows if e.get("new")]),
            }
        out["using"] = "refit" if self.refined else "calibration"
        out["decided_by"] = self.decided_by
        out["needed"] = self.settings.shadow_min
        return out

    def _boost(self, sample: Sample, others: list[tuple[float, float, float]]) -> float:
        """Up to 2× for a taught point whose head position nothing else covers."""
        head = _head(sample.features)
        if sample.kind != "taught" or head is None:
            return 1.0
        near = sum(1 for other in others if math.dist(head, other) <= self.settings.head_width_cm)
        return 1.0 + self.settings.novel_boost / (1 + max(0, near - 1))  # It is near itself.

    def _fit(self, samples: list[Sample], current: Any = None) -> GazeModel:
        settings = self.settings
        clicks = sum(1 for s in samples if s.kind != "taught")
        # Calibration dots count fully at first and fade as clicks show how the user sits now.
        fade = 1.0 / (1.0 + clicks / settings.calibration_fade)
        rows = [
            (tuple(f), (p[0], p[1]), w * fade)
            for f, p, w in (self._base.training if self._base else [])
        ]
        heads = [h for h in (_head(f) for f, _, _ in rows) if h is not None]
        heads += [h for h in (_head(s.features) for s in samples if s.kind == "taught") if h is not None]
        rows += [(s.features, s.point, s.weight * self._boost(s, heads)) for s in samples]
        fit_samples, weights = [(f, p) for f, p, _ in rows], [w for _, _, w in rows]
        if isinstance(self._base, GeometricGaze):
            init = self._base  # The fixed gains stay as calibrated.
            model = GeometricGaze._fit(fit_samples, self._base.rects, weights, init=init,
                                       only=settings.refit_params)
        else:
            displays = self._base.calibrated_displays if self._base else 1
            model = GazeModel._fit(fit_samples, displays, weights)
        if self._base is not None:
            model.validation_error = self._base.validation_error
            model.per_display_error = dict(self._base.per_display_error)
        return model

    # Measuring how well teaching generalizes ---------------------------------------------------

    def measure(self, samples: list[Sample] | None = None, refit: bool = True) -> dict[str, Any] | None:
        """How well the learning predicts taught points it has not seen.

        * ``spot``: each taught point hidden in turn, predicted by a refit plus corrections built
          from everything else (other spots, same seat).
        * ``seat``: every sample within ``seat_cm`` of a taught point's head position hidden, so the
          point is predicted from other seats only.

        Each is reported with the calibration alone on the same points, so the gain is visible.
        ``refit=False`` keeps the calibration model and measures the corrections alone. With a
        refit it takes one fit per hidden spot or seat: run it off the mouse loop.
        """
        base = self._base
        source = self.samples if samples is None else samples
        samples = [Sample(s.features, s.point, s.weight, s.kind, s.order) for s in source]
        taught = [s for s in samples if s.kind == "taught"]
        if base is None or len(taught) < 2:
            return None
        targets = sorted(taught, key=lambda s: s.order)[-self.settings.measure_last:]
        fits: dict[frozenset[int], tuple[GazeMap, GazeLearner] | None] = {}
        spot: list[tuple[float, float, bool]] = []
        seat: list[tuple[float, float, bool]] = []
        for target in targets:
            alone = math.dist(base.apply(target.features), target.point)
            others = [s for s in samples if s is not target]
            if (guess := self._held_out(others, target, fits, refit)) is not None:
                spot.append(self._judge(guess, target, alone))
            head = _head(target.features)
            if head is None:
                continue
            far = [
                s for s in samples
                if (h := _head(s.features)) is None or math.dist(h, head) > self.settings.seat_cm
            ]
            if any(s.kind == "taught" for s in far) and (guess := self._held_out(far, target, fits, refit)) is not None:
                seat.append(self._judge(guess, target, alone))

        def summary(rows: list[tuple[float, float, bool]]) -> dict[str, Any] | None:
            if not rows:
                return None
            return {
                "error": round(statistics.median(e for e, _, _ in rows), 1),
                "mean": round(statistics.mean(e for e, _, _ in rows), 1),
                "calibration": round(statistics.median(a for _, a, _ in rows), 1),
                "points": len(rows),
                "wrong": sum(1 for _, _, hit in rows if not hit),
            }

        return {"spot": summary(spot), "seat": summary(seat)}

    def _judge(self, guess: Point, target: Sample, alone: float) -> tuple[float, float, bool]:
        return math.dist(guess, target.point), alone, self._display(guess) == self._display(target.point)

    def _held_out(self, kept: list[Sample], target: Sample, fits: dict, refit: bool) -> Point | None:
        key = frozenset(s.order for s in kept)
        if key not in fits:
            try:
                model: GazeMap = self._fit(kept, self._base) if refit else self._base
            except (ValueError, np.linalg.LinAlgError):
                fits[key] = None
                return None
            helper = GazeLearner(None, self.settings)
            helper._base, helper._displays = self._base, self._displays
            helper.samples = [Sample(s.features, s.point, s.weight, s.kind, s.order) for s in kept]
            helper._recache(model)
            fits[key] = (model, helper)
        if fits[key] is None:
            return None
        model, helper = fits[key]
        return helper.correct(model.apply(target.features), target.features)

    # Persistence -------------------------------------------------------------------------------

    def _read(self) -> dict[str, Any] | None:
        if self.path is None:
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if data.get("displays") != layout_key(self._displays):
            return None
        return data

    def _write(self, model: GazeModel | None, drop_model: bool = False) -> None:
        if self.path is None:
            return
        previous = self._read() or {}
        data = {
            "displays": layout_key(self._displays),
            "samples": [[list(s.features), list(s.point), s.weight, s.kind, s.order] for s in self.samples],
            "counts": self.counts,
            "refits": self.refits,
            "shadow": list(self.shadow),
            "decided_by": self.decided_by,
            "model": None if drop_model else model.to_dict(self._displays) if model else previous.get("model"),
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass

    def _means(self, key) -> dict[str, float]:
        groups: dict[str, list[float]] = {}
        for row in self.breakdown:
            label = key(row)
            if label is not None:
                groups.setdefault(str(label), []).append(row[0])
        return {label: round(statistics.mean(values), 1) for label, values in groups.items()}

    def snapshot(self) -> dict[str, Any]:
        self._solve()  # Brings the typical error up to date.
        per_display: dict[str, int] = {}
        for s in self.samples:
            if s.display is not None:
                per_display[str(s.display)] = per_display.get(str(s.display), 0) + 1
        return {
            "clicks_learned": len(self.clicks),
            "taught": len(self.taught),
            "counts": dict(self.counts),
            "rejected_clicks": dict(self.rejected_clicks),
            "faded": sum(1 for f in self._consistency.values() if f < 0.5),
            "typical_error": round(self.typical, 1),
            "plausible_limit": round(self.plausible_limit(), 1),
            "recent_error": round(statistics.mean(self.errors), 1) if self.errors else None,
            "recent_clicks": len(self.errors),
            "corrections": {d: {"samples": n} for d, n in sorted(per_display.items())},
            "refits": self.refits,
            "rejected_refits": self.rejected,
            "refined": self.refined,
            "refitting": self._refitting,
            "last_teach": self.last_teach,
            "generalization": self.generalization,
            "shadow": self._shadow_summary(),
            "per_display": self._means(lambda row: row[1]),
            "per_posture": self._means(lambda row: row[2]),
        }
