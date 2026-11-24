"""Gaze estimation from head pose plus iris position, and its on-screen calibration.

Features per camera sample: head yaw, head pitch (degrees), the iris offsets ``eye_x`` and
``eye_y`` from ``head_pose.estimate_eye_gaze``, and the head position ``head_x``, ``head_y``,
``head_z`` (cm from the camera). Position matters because leaning sideways or sitting nearer or
farther moves the gazed point without changing any angle. A ridge-regularised linear model maps
the standardised features to a point in global display coordinates. Position features get a
stronger ridge, so they only gain weight when the training data really varies in position. A
second, head-only model is fitted from the same samples and used while the iris is not
available (blinks, glasses glare).

Calibration shows targets at known points on every display, then three more on every display
while the user leans back in the chair. For each target the user looks at it; once the head and
eyes are steady the median features are recorded. After the calibration targets, separate
validation targets measure accuracy without being used for fitting.

``fit_best`` fits this linear model and the 3D gaze-ray model of ``gaze_geometry`` and keeps the
3D one unless its leave-one-out error is clearly worse: it extrapolates to postures the
calibration saw only briefly. Models keep their training samples, so ``gaze_learning`` can refit
them with samples collected from clicks during normal use.
"""

from __future__ import annotations

import json
import math
import statistics
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .head_map import display_index, layout_key
from .mouse_output import Rect

Point = tuple[float, float]
# (yaw, pitch, eye_x, eye_y, head_x, head_y, head_z, eye_open); eye values are None when the iris
# is unavailable, position values when it is not known, eye_open (lid gap / eye width) when the
# lids were not measured. Shorter tuples from older saves are accepted.
GazeInput = tuple[float | None, ...]

FEATURES = ("yaw", "pitch", "eye_x", "eye_y", "head_x", "head_y", "head_z", "eye_open")
_INDEX = {name: index for index, name in enumerate(FEATURES)}
FLOOR = {"yaw": 1.0, "pitch": 1.0, "eye_x": 0.01, "eye_y": 0.01,
         "head_x": 1.0, "head_y": 1.0, "head_z": 1.0, "eye_open": 0.01}
RIDGE = {"head_x": 1.0, "head_y": 1.0, "head_z": 1.0}  # Everything else: DEFAULT_RIDGE.
DEFAULT_RIDGE = 0.05
HEAD_FEATURES = ("yaw", "pitch")
EYE_FEATURES = ("eye_x", "eye_y")
POSITION_FEATURES = ("head_x", "head_y", "head_z")
# The eyelids open wider when looking up and close a little when looking down. Head pitch and the
# iris barely move between the top and bottom of a display, so this is a useful vertical cue.
LID_FEATURES = ("eye_open",)

CALIBRATION_FRACTIONS = ((0.5, 0.5), (0.1, 0.12), (0.9, 0.12), (0.9, 0.88), (0.1, 0.88))
# After the regular dots, every display again while leaning back: (instruction, dots per display).
POSTURE_ROUNDS = (
    ("Now lean back in your chair the way you usually do, and look at the dots from there.",
     ((0.5, 0.5), (0.15, 0.2), (0.85, 0.8))),
)
ADD_POSTURE_FRACTIONS = ((0.3, 0.35), (0.7, 0.65))  # "Add this posture": dots per display.
GEOMETRIC_TOLERANCE = 1.1  # Keep the 3D model unless its leave-one-out error is 10 % worse.
VALIDATION_FRACTIONS = ((0.32, 0.64), (0.7, 0.36))  # Per display: two check dots each.
BLINK_OPENNESS = 0.12


def has_eyes(sample: Sequence[float | None]) -> bool:
    return len(sample) >= 4 and sample[2] is not None and sample[3] is not None


def has_position(sample: Sequence[float | None]) -> bool:
    return len(sample) >= 7 and all(value is not None for value in sample[4:7])


def has_lids(sample: Sequence[float | None]) -> bool:
    return len(sample) >= 8 and sample[7] is not None


def _value(sample: Sequence[float | None], name: str) -> float | None:
    index = _INDEX[name]
    return sample[index] if index < len(sample) else None


@dataclass
class _Linear:
    mean: list[float]
    scale: list[float]
    weights: list[list[float]]  # 2 rows (x, y) of len(mean) + 1 (bias last)
    names: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.names:  # Saved before features were named: yaw, pitch[, eye_x, eye_y].
            self.names = list(FEATURES[: len(self.mean)])

    def predict(self, sample: Sequence[float | None]) -> Point:
        z = []
        for name, m, s in zip(self.names, self.mean, self.scale, strict=True):
            value = _value(sample, name)
            z.append(0.0 if value is None else (float(value) - m) / s)  # Unknown: assume typical.
        z.append(1.0)
        return (
            float(sum(w * v for w, v in zip(self.weights[0], z, strict=True))),
            float(sum(w * v for w, v in zip(self.weights[1], z, strict=True))),
        )

    @classmethod
    def fit(
        cls,
        samples: Sequence[Sequence[float | None]],
        points: np.ndarray,
        names: Sequence[str],
        weights: np.ndarray | None = None,
    ) -> _Linear:
        features = np.array([[float(_value(s, name)) for name in names] for s in samples])
        w = np.ones(len(features)) if weights is None else np.asarray(weights, dtype=float)
        mean = np.average(features, axis=0, weights=w)
        spread = np.sqrt(np.average((features - mean) ** 2, axis=0, weights=w))
        scale = np.maximum(spread, np.array([FLOOR[name] for name in names]))
        design = np.hstack([(features - mean) / scale, np.ones((len(features), 1))])
        penalty = np.diag([RIDGE.get(name, DEFAULT_RIDGE) for name in names] + [0.0])
        weighted = design * w[:, None]  # The bias is not shrunk (last penalty entry is 0).
        solution = np.linalg.solve(weighted.T @ design + penalty, weighted.T @ points)
        return cls(mean.tolist(), scale.tolist(), solution.T.tolist(), list(names))

    def shifted(self, delta: Point) -> _Linear:
        weights = [row[:] for row in self.weights]
        weights[0][-1] += delta[0]
        weights[1][-1] += delta[1]
        return _Linear(self.mean, self.scale, weights, list(self.names))

    @property
    def uses_position(self) -> bool:
        return any(name in POSITION_FEATURES for name in self.names)


@dataclass
class GazeModel:
    head: _Linear
    full: _Linear | None
    calibrated_displays: int = 0
    samples: int = 0
    training_error: float | None = None    # Leave-one-out RMS, points.
    validation_error: float | None = None  # RMS on validation targets, points.
    per_display_error: dict[str, float] = field(default_factory=dict)
    kind = "linear"
    # Samples the model was fitted from: (features, point, weight). Kept so it can be refitted.
    training: list[tuple[list[float | None], list[float], float]] = field(default_factory=list)

    uses_eyes = property(lambda self: self.full is not None)
    uses_position = property(lambda self: self.head.uses_position)
    uses_lids = property(lambda self: self.full is not None and "eye_open" in self.full.names)

    def apply(self, sample: Sequence[float | None]) -> Point:
        if self.full is not None and has_eyes(sample):
            return self.full.predict(sample)
        return self.head.predict(sample)

    def recentered(self, sample: Sequence[float | None], point: Point) -> GazeModel:
        """Shift both models so the current sample maps to ``point`` (user moved their seat)."""
        head_now = self.head.predict(sample)
        delta = (point[0] - head_now[0], point[1] - head_now[1])
        full = None
        if self.full is not None:
            full_delta = delta
            if has_eyes(sample):
                full_now = self.full.predict(sample)
                full_delta = (point[0] - full_now[0], point[1] - full_now[1])
            full = self.full.shifted(full_delta)
        return GazeModel(
            self.head.shifted(delta),
            full,
            self.calibrated_displays,
            self.samples,
            self.training_error,
            self.validation_error,
            dict(self.per_display_error),
            list(self.training),
        )

    @classmethod
    def fit(
        cls,
        samples: list[tuple[GazeInput, Point]],
        displays: int,
        weights: Sequence[float] | None = None,
    ) -> GazeModel:
        model = cls._fit(samples, displays, weights)
        model.training_error = model._leave_one_out(samples)
        return model

    @classmethod
    def _fit(
        cls,
        samples: list[tuple[GazeInput, Point]],
        displays: int,
        weights: Sequence[float] | None = None,
    ) -> GazeModel:
        if len(samples) < 3:
            raise ValueError("At least 3 targets must be captured")
        w = np.ones(len(samples)) if weights is None else np.asarray(weights, dtype=float)
        points = np.array([point for _, point in samples], dtype=float)
        position = (
            POSITION_FEATURES if all(has_position(sample) for sample, _ in samples) else ()
        )
        head = _Linear.fit([s for s, _ in samples], points, HEAD_FEATURES + position, w)
        eye_rows = [index for index, (sample, _) in enumerate(samples) if has_eyes(sample)]
        full = None
        if len(eye_rows) >= 5 and len(eye_rows) >= 0.6 * len(samples):
            lids = LID_FEATURES if all(has_lids(samples[i][0]) for i in eye_rows) else ()
            full = _Linear.fit(
                [samples[i][0] for i in eye_rows],
                points[eye_rows],
                HEAD_FEATURES + EYE_FEATURES + lids + position,
                w[eye_rows],
            )
        training = [
            (list(sample), [float(point[0]), float(point[1])], float(weight))
            for (sample, point), weight in zip(samples, w, strict=True)
        ]
        return cls(head, full, displays, len(samples), training=training)

    def _leave_one_out(self, samples: list[tuple[GazeInput, Point]]) -> float | None:
        if len(samples) < 4:
            return None
        errors = []
        for index in range(len(samples)):
            rest = samples[:index] + samples[index + 1:]
            try:
                model = GazeModel._fit(rest, self.calibrated_displays)
            except (ValueError, np.linalg.LinAlgError):
                continue
            sample, point = samples[index]
            errors.append(math.dist(model.apply(sample), point))
        return round(math.sqrt(sum(e * e for e in errors) / len(errors)), 1) if errors else None

    # Persistence ---------------------------------------------------------------------------

    def save(self, path: Path, displays: list[Rect]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(displays), indent=2), encoding="utf-8")

    def to_dict(self, displays: list[Rect]) -> dict[str, Any]:
        return {
            "version": 3,
            "displays": layout_key(displays),
            "head": self.head.__dict__,
            "full": self.full.__dict__ if self.full else None,
            "calibrated_displays": self.calibrated_displays,
            "samples": self.samples,
            "training_error": self.training_error,
            "validation_error": self.validation_error,
            "per_display_error": self.per_display_error,
            "training": self.training,
        }

    @classmethod
    def load(cls, path: Path, displays: list[Rect]) -> GazeModel | None:
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")), displays)
        except (OSError, ValueError):
            return None

    @classmethod
    def from_dict(cls, data: dict[str, Any], displays: list[Rect]) -> GazeModel | None:
        try:
            if data.get("kind") == "geometric":
                from .gaze_geometry import GeometricGaze

                return GeometricGaze.from_dict(data, displays)  # type: ignore[return-value]
            if data.get("version") not in (2, 3) or data.get("displays") != layout_key(displays):
                return None
            full = _Linear(**data["full"]) if data.get("full") else None
            return cls(
                _Linear(**data["head"]),
                full,
                int(data.get("calibrated_displays", 0)),
                int(data.get("samples", 0)),
                data.get("training_error"),
                data.get("validation_error"),
                dict(data.get("per_display_error") or {}),
                [(list(f), list(p), float(w)) for f, p, w in data.get("training") or []],
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            return None


def fit_best(
    samples: list[tuple[GazeInput, Point]],
    rects: list[Rect],
    weights: Sequence[float] | None = None,
) -> GazeModel:
    """Fit the linear and the 3D model; prefer 3D unless it is clearly worse."""
    from .gaze_geometry import GeometricGaze

    displays = len({display_index(point, rects) for _, point in samples} - {None}) or 1
    linear = GazeModel.fit(samples, displays, weights)
    if len(samples) < 8 or not all(has_position(sample) for sample, _ in samples):
        return linear
    try:
        geometric = GeometricGaze.fit(samples, rects, weights)
    except (ValueError, np.linalg.LinAlgError):
        return linear
    if geometric.training_error is None or linear.training_error is None:
        return linear
    if geometric.training_error <= linear.training_error * GEOMETRIC_TOLERANCE:
        return geometric  # type: ignore[return-value]
    return linear


# Calibration session -------------------------------------------------------------------------


@dataclass
class GazeSample:
    captured_at: float
    yaw: float
    pitch: float
    eye_x: float | None
    eye_y: float | None
    openness: float | None
    head_x: float | None = None  # Head position, cm from the camera (None when unknown).
    head_y: float | None = None
    head_z: float | None = None

    def features(self) -> GazeInput:
        return (self.yaw, self.pitch, self.eye_x, self.eye_y, self.head_x, self.head_y, self.head_z,
                self.openness)


@dataclass
class Target:
    index: int
    screen: int
    point: Point
    kind: str  # "calibration" or "validation"
    status: str = "pending"  # pending, settling, collecting, captured, skipped
    features: GazeInput | None = None
    error: float | None = None
    prompt: str | None = None  # Posture instruction shown before this dot.


class GazeCalibration:
    """Server side of the calibration page. Thread safe; samples the camera in a thread."""

    settle_s = 0.7
    posture_settle_s = 1.5  # Lean-back dots: more time to settle after a big posture change.
    lean_cm = 4.0           # Head this much farther than upright counts as leaning back.
    window_s = 0.6
    timeout_s = 9.0
    min_samples = 8
    max_head_spread = 3.0
    max_eye_spread = 0.06

    def __init__(
        self,
        read_sample: Callable[[], GazeSample | None],
        on_model: Callable[[GazeModel, list[Rect]], None],
        clock: Callable[[], float] = time.monotonic,
        load_base: Callable[[], GazeModel | None] | None = None,
    ) -> None:
        self.read_sample = read_sample
        self.on_model = on_model
        self.load_base = load_base or (lambda: None)
        self._only_screen: int | None = None
        self._add_posture = False
        self._kept: list[tuple[GazeInput, Point, float]] = []  # Saved dots of the other screens.
        self.clock = clock
        self._lock = threading.Lock()
        self._state = "IDLE"
        self._message = "Not started"
        self._screens: list[Rect] = []
        self._targets: list[Target] = []
        self._current: int | None = None
        self._started_at = 0.0
        self._collected: list[GazeSample] = []
        self._last_capture: float | None = None
        self._last_sample: GazeSample | None = None
        self._model: GazeModel | None = None
        self._thread: threading.Thread | None = None
        self._last_status = 0.0
        self._stop = threading.Event()

    # Control -------------------------------------------------------------------------------

    def start(
        self, screens: list[Rect], only_screen: int | None = None, add_posture: bool = False
    ) -> dict[str, Any]:
        """Calibrate every screen; with ``only_screen`` redo that one and keep the others; with
        ``add_posture`` add a few dots in the current posture to the saved calibration."""
        if not screens:
            raise ValueError("No screens were provided")
        kept: list[tuple[GazeInput, Point, float]] = []
        if add_posture:
            base = self.load_base()
            if base is None or not base.training:
                raise ValueError("Calibrate all screens once before adding a posture")
            kept = [(tuple(f), (p[0], p[1]), w) for f, p, w in base.training]
        elif only_screen is not None:
            if not 0 <= only_screen < len(screens):
                raise ValueError("Unknown screen")
            base = self.load_base()
            if base is None or not base.training:
                raise ValueError("Calibrate all screens once before redoing one")
            redo = [screens[only_screen]]
            kept = [
                (tuple(f), (p[0], p[1]), w) for f, p, w in base.training
                if display_index((p[0], p[1]), redo) is None
            ]
        chosen = range(len(screens)) if only_screen is None else [only_screen]
        with self._lock:
            self._screens = screens
            self._only_screen = only_screen
            self._add_posture = add_posture
            self._kept = kept
            self._targets = []
            if add_posture:
                for screen_index, (left, top, width, height) in enumerate(screens):
                    for fx, fy in ADD_POSTURE_FRACTIONS:
                        self._targets.append(
                            Target(len(self._targets), screen_index,
                                   (left + fx * width, top + fy * height), "calibration")
                        )
            for screen_index in ([] if add_posture else chosen):
                left, top, width, height = screens[screen_index]
                for fx, fy in CALIBRATION_FRACTIONS:
                    self._targets.append(
                        Target(len(self._targets), screen_index,
                               (left + fx * width, top + fy * height), "calibration")
                    )
            for prompt, fractions in ([] if add_posture else POSTURE_ROUNDS):
                for screen_index in chosen:
                    left, top, width, height = screens[screen_index]
                    for fx, fy in fractions:
                        self._targets.append(
                            Target(len(self._targets), screen_index,
                                   (left + fx * width, top + fy * height), "calibration",
                                   prompt=prompt)
                        )
            for screen_index in ([] if add_posture else chosen):
                left, top, width, height = screens[screen_index]
                for fx, fy in VALIDATION_FRACTIONS:
                    self._targets.append(
                        Target(len(self._targets), screen_index,
                               (left + fx * width, top + fy * height), "validation")
                    )
            self._current = None
            self._model = None
            self._state = "RUNNING"
            self._message = "Look at each dot until it turns green"
            self._last_status = self.clock()
        self._ensure_thread()
        return self.status()

    def begin_target(self, index: int) -> dict[str, Any]:
        with self._lock:
            if self._state not in {"RUNNING", "VALIDATING"}:
                raise ValueError("Calibration is not running")
            if not 0 <= index < len(self._targets):
                raise ValueError("Unknown target")
            target = self._targets[index]
            if target.kind == "validation" and self._model is None:
                raise ValueError("Finish the calibration targets first")
            self._current = index
            target.status = "settling"
            target.features = None
            self._started_at = self.clock()
            self._collected = []
        return self.status()

    def cancel(self) -> None:
        with self._lock:
            self._state = "IDLE"
            self._message = "Calibration cancelled"
            self._current = None
        self._stop.set()

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="gaze-calibration", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(1 / 60):
            self.poll()
            if self.clock() - self._last_status > 15:  # Nobody is watching the page.
                if self._state in {"RUNNING", "VALIDATING"}:
                    self.cancel()  # Closed mid-calibration.
                return  # Finished: just stop sampling; status() restarts it for "Try it".

    # Sampling ------------------------------------------------------------------------------

    def poll(self) -> None:
        sample = self.read_sample()
        with self._lock:
            if sample is not None and sample.captured_at != self._last_capture:
                self._last_capture = sample.captured_at
                self._last_sample = sample
                self._add(sample)
            self._check_timeout()

    def _add(self, sample: GazeSample) -> None:
        if self._current is None:
            return
        target = self._targets[self._current]
        if target.status not in {"settling", "collecting"}:
            return
        now = self.clock()
        settle = self.posture_settle_s if target.prompt else self.settle_s
        if now - self._started_at < settle:
            return
        if sample.openness is not None and sample.openness < BLINK_OPENNESS:
            return  # Blink.
        target.status = "collecting"
        self._collected.append(sample)
        self._collected = [s for s in self._collected if now - s.captured_at <= self.window_s] or [
            sample
        ]
        if len(self._collected) < self.min_samples:
            return
        yaws = [s.yaw for s in self._collected]
        pitches = [s.pitch for s in self._collected]
        if max(yaws) - min(yaws) > self.max_head_spread or max(pitches) - min(pitches) > (
            self.max_head_spread
        ):
            return
        eyes = [s for s in self._collected if s.eye_x is not None and s.eye_y is not None]
        eye_x = eye_y = None
        if len(eyes) >= self.min_samples * 0.75:
            xs, ys = [s.eye_x for s in eyes], [s.eye_y for s in eyes]
            if max(xs) - min(xs) > self.max_eye_spread or max(ys) - min(ys) > self.max_eye_spread:
                return
            eye_x, eye_y = statistics.median(xs), statistics.median(ys)
        lids = None
        opened = [s.openness for s in eyes if s.openness is not None]
        if eye_x is not None and len(opened) * 2 >= len(eyes):
            lids = statistics.median(opened)
        position: list[float | None] = [None, None, None]
        located = [s for s in self._collected if s.head_x is not None]
        if len(located) == len(self._collected):
            position = [
                statistics.median(getattr(s, name) for s in located)
                for name in ("head_x", "head_y", "head_z")
            ]
        target.features = (
            statistics.median(yaws), statistics.median(pitches), eye_x, eye_y, *position, lids
        )
        target.status = "captured"
        self._after_target(target)

    def _check_timeout(self) -> None:
        if self._current is None:
            return
        target = self._targets[self._current]
        if target.status in {"settling", "collecting"} and (
            self.clock() - self._started_at > self.timeout_s
        ):
            target.status = "skipped"
            self._after_target(target)

    def _after_target(self, target: Target) -> None:
        self._current = None
        if target.kind == "validation" and target.status == "captured" and self._model:
            target.error = round(math.dist(self._model.apply(target.features), target.point), 1)
        calibration = [t for t in self._targets if t.kind == "calibration"]
        validation = [t for t in self._targets if t.kind == "validation"]
        if self._state == "RUNNING" and all(t.status in {"captured", "skipped"} for t in calibration):
            self._fit(calibration)
        elif self._state == "VALIDATING" and all(
            t.status in {"captured", "skipped"} for t in validation
        ):
            self._finish(validation)

    def _fit(self, calibration: list[Target]) -> None:
        captured = [t for t in calibration if t.status == "captured"]
    
        try:
            samples = [(t.features, t.point) for t in captured] + [(f, p) for f, p, _ in self._kept]
            weights = [1.0] * len(captured) + [w for _, _, w in self._kept]
            self._model = fit_best(samples, self._screens, weights)
        except (ValueError, np.linalg.LinAlgError) as error:
            self._state = "FAILED"
            self._message = f"Calibration failed: {error}. Start again."
            return
        self._state = "VALIDATING"
        self._message = "Now look at the check dots to measure accuracy"
        if not any(t.kind == "validation" for t in self._targets):
            self._finish([])  # Adding a posture has no check dots.

    def _finish(self, validation: list[Target]) -> None:
        model = self._model
        assert model is not None
        measured = [t for t in validation if t.error is not None]
        if self._add_posture:  # No check dots: keep the calibration's check results.
            base = self.load_base()
            if base is not None:
                model.per_display_error = dict(base.per_display_error)
                model.validation_error = base.validation_error
        if self._only_screen is not None:  # Keep the other screens' check results.
            base = self.load_base()
            if base is not None:
                model.per_display_error = {
                    key: value for key, value in base.per_display_error.items()
                    if key != str(self._only_screen)
                }
        if measured:
            model.validation_error = round(
                math.sqrt(sum(t.error**2 for t in measured) / len(measured)), 1
            )
            for screen in {t.screen for t in measured}:
                errors = [t.error for t in measured if t.screen == screen]
                model.per_display_error[str(screen)] = round(
                    math.sqrt(sum(e * e for e in errors) / len(errors)), 1
                )
            if model.per_display_error:
                values = list(model.per_display_error.values())
                model.validation_error = round(math.sqrt(sum(v * v for v in values) / len(values)), 1)
        self._state = "DONE"
        error = model.validation_error or model.training_error
        skipped = sum(t.status == "skipped" for t in self._targets if t.kind == "calibration")
        self._message = (
            (f"Added this posture ({sum(t.status == 'captured' for t in self._targets)} dots)"
             if self._add_posture else
             f"Recalibrated screen {self._only_screen + 1}, kept the others"
             if self._only_screen is not None else
             f"Calibrated {model.calibrated_displays} display(s)")
            + (" · 3D gaze model" if model.kind == "geometric" else "")
            + (f" · accuracy about ±{round(error)} points" if error else "")
            + (" · eyes used" if model.uses_eyes else " · head only (eyes not detected)")
            + (" · head position used" if model.uses_position else "")
            + (" · eyelids used" if model.uses_lids else "")
            + (f" · {skipped} dot(s) skipped, calibrate again for better accuracy" if skipped else "")
        )
        try:
            self.on_model(model, self._screens)
        except Exception as error:  # noqa: BLE001 - report any save failure to the page.
            self._state = "FAILED"
            self._message = f"Calibration finished but could not be saved: {error}"

    # Reporting -----------------------------------------------------------------------------

    def predict_now(self) -> Point | None:
        with self._lock:
            sample, model = self._last_sample, self._model
        if sample is None or model is None or self.clock() - sample.captured_at > 0.5:
            return None
        return model.apply(sample.features())

    def _posture(self, sample: GazeSample | None, live: bool) -> dict[str, Any]:
        """Live head distance compared with the upright dots, to coach the lean-back part."""
        upright = [
            t.features[6] for t in self._targets
            if t.kind == "calibration" and not t.prompt and t.status == "captured"
            and t.features is not None and len(t.features) >= 7 and t.features[6] is not None
        ]
        distance = sample.head_z if live and sample is not None else None
        reference = statistics.median(upright) if upright else None
        farther = None if distance is None or reference is None else round(distance - reference, 1)
        return {
            "distance": distance,
            "upright": reference,
            "farther": farther,
            "leaning": None if farther is None else farther >= self.lean_cm,
            "lean_cm": self.lean_cm,
        }

    def status(self) -> dict[str, Any]:
        if self._state == "DONE":
            self._ensure_thread()  # Keep the live gaze fresh while the result page is open.
        with self._lock:
            self._last_status = self.clock()
            current = self._targets[self._current] if self._current is not None else None
            progress = 0.0
            if current is not None and current.status == "collecting":
                progress = min(1.0, len(self._collected) / self.min_samples)
            sample = self._last_sample
            live = sample is not None and self.clock() - sample.captured_at < 0.5
            model = self._model
            return {
                "state": self._state,
                "message": self._message,
                "screens": [list(screen) for screen in self._screens],
                "current": self._current,
                "progress": round(progress, 2),
                "face": live,
                "eyes": bool(live and sample.eye_x is not None),
                "posture": self._posture(sample, live),
                "only_screen": self._only_screen,
                "add_posture": self._add_posture,
                "targets": [
                    {
                        "index": t.index,
                        "screen": t.screen,
                        "point": [round(t.point[0], 1), round(t.point[1], 1)],
                        "kind": t.kind,
                        "status": t.status,
                        "error": t.error,
                        "prompt": t.prompt,
                    }
                    for t in self._targets
                ],
                "result": None
                if model is None
                else {
                    "uses_eyes": model.uses_eyes,
                    "uses_position": model.uses_position,
                    "uses_lids": model.uses_lids,
                    "kind": model.kind,
                    "displays": model.calibrated_displays,
                    "training_error": model.training_error,
                    "validation_error": model.validation_error,
                    "per_display_error": model.per_display_error,
                },
            }
