"""3D gaze-ray model: a ray from the head along the gaze direction, intersected with each display.

Camera frame, in the approximate centimetres of ``head_pose``: x to the camera's right (the user's
left), y down, z away from the camera toward the user. For one camera sample:

* the gaze direction is ``θx = a_yaw·yaw + a_eye·eye_x`` and
  ``θy = b_pitch·pitch + b_eye·eye_y + b_open·(eye_open − open_ref)`` (degrees), so the ray is
  ``H + t·(tan θx, tan θy, −1)``. ``eye_open`` is the eyelid gap; the lids open wider looking up.
  ``open_ref`` is its median in the training data;
* the ray starts at the head position ``H``, corrected for where the head really pivots:
  ``Hx + px·sin(yaw)``, ``Hy + py·sin(pitch)``;
* it meets the plane of display k at depth ``z + dz_k``, giving ``X = Hx + (Hz − z_k)·tan θx``,
  and likewise ``Y``;
* the display point is ``u = cu − s·X`` and ``v = cv + s·Y`` (points; the user's right is the
  camera's −x). Each display may differ a little from that shared plane: its own offset
  ``du_k, dv_k``, scale ``s·exp(ρ_k)`` about its centre, and depth ``dz_k``.

Per-display angles (monitors turned toward the user) and larger offsets were tried on real
two-posture data (24 dots) and made the leave-one-out error worse (377 and 338 pt vs 329 pt):
there are too few dots to learn them, and the weak vertical eye signal dominates the error.

Leaning back moves ``H`` farther and lower, so the same head and eye angles land somewhere else.
That is geometry here rather than an extrapolation of a linear fit, which is why this model holds
up in postures the calibration only sampled briefly. Per-display terms have priors toward the
shared plane, so a display with few dots still gets a sensible map.

Fitting is a small Levenberg–Marquardt least squares with numerical derivatives (numpy only).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .head_map import display_index, layout_key
from .mouse_output import Rect

Point = tuple[float, float]

GLOBAL = ("a_yaw", "a_eye", "b_pitch", "b_eye", "cu", "cv", "log_s", "z", "px", "py", "b_open",
          "log_kp")
EYE_TERMS = ("a_eye", "b_eye", "b_open")  # Fixed at 0 in the head-only variant.
PER_DISPLAY = ("du", "dv", "rho", "dz")
P = 150.0  # Prior residuals in points: one prior "sigma" costs as much as one sample 150 pt off.
PRIOR_SIGMA = {"du": 200.0, "dv": 200.0, "rho": 0.25, "dz": 15.0, "z": 15.0,
               "px": 6.0, "py": 6.0, "a_eye": 600.0, "b_eye": 600.0, "b_open": 1000.0,
               "log_kp": 0.4}
ANGLE_GAIN_SIGMA = 0.6  # Head-pose angles from a generic face model run large; let the gain move.
# Display points per head-pose centimetre. A MacBook is about 50 pt/cm and a 27" monitor about 36;
# head-pose centimetres are themselves approximate, so this is only a soft anchor.
LOG_SCALE_PRIOR = (math.log(40.0), 0.4)


def _features(samples: Sequence[Sequence[float | None]], open_ref: float = 0.0) -> np.ndarray:
    """(n, 8) array; missing eye values become 0 and a missing lid gap becomes ``open_ref``."""
    rows = []
    for s in samples:
        values = [s[i] if i < len(s) and s[i] is not None else 0.0 for i in range(7)]
        lids = s[7] if len(s) > 7 and s[7] is not None else open_ref
        rows.append([float(v) for v in values] + [float(lids)])
    return np.array(rows, dtype=float).reshape(-1, 8)


def _open_ref(samples: Sequence[Sequence[float | None]]) -> float:
    values = [s[7] for s in samples if len(s) > 7 and s[7] is not None]
    return float(np.median(values)) if values else 0.0


def _nearest_display(point: Point, rects: Sequence[Rect]) -> int:
    best, best_distance = 0, math.inf
    for index, (left, top, width, height) in enumerate(rects):
        dx = max(left - point[0], 0.0, point[0] - (left + width))
        dy = max(top - point[1], 0.0, point[1] - (top + height))
        if math.hypot(dx, dy) < best_distance:
            best, best_distance = index, math.hypot(dx, dy)
    return best


@dataclass
class GeometricGaze:
    params: list[float]
    rects: list[Rect]
    eyes: bool                      # False: the head-only variant (eye terms fixed at 0).
    calibrated_displays: int = 0
    samples: int = 0
    training_error: float | None = None
    validation_error: float | None = None
    per_display_error: dict[str, float] = field(default_factory=dict)
    training: list[tuple[list[float | None], list[float], float]] = field(default_factory=list)
    head_only: GeometricGaze | None = None  # Used for samples without eyes.
    open_ref: float = 0.0  # Typical eyelid gap; b_open acts on the difference from it.

    kind = "geometric"
    uses_position = True

    @property
    def uses_eyes(self) -> bool:
        return self.eyes

    @property
    def uses_lids(self) -> bool:
        return self.eyes and self.open_ref > 0

    # Prediction ------------------------------------------------------------------------------

    def _project(self, F: np.ndarray, screens: np.ndarray, params: np.ndarray | None = None) -> np.ndarray:
        p = np.asarray(self.params if params is None else params, dtype=float)
        a_yaw, a_eye, b_pitch, b_eye, cu, cv, log_s, z, px, py, b_open, log_kp = p[: len(GLOBAL)]
        local = p[len(GLOBAL):].reshape(len(self.rects), len(PER_DISPLAY))
        du, dv, rho, dz = (local[screens, i] for i in range(len(PER_DISPLAY)))
        yaw, pitch, ex, ey, hx, hy, hz, lids = F.T
        # The camera's head position comes from a guessed focal length and face size, so all of
        # it may be off by one common scale.
        kp = math.exp(min(max(log_kp, -1.5), 1.5))
        hx, hy, hz = hx * kp, hy * kp, hz * kp
        tx = np.tan(np.radians(np.clip(a_yaw * yaw + a_eye * ex, -80, 80)))
        vertical = b_pitch * pitch + b_eye * ey + b_open * (lids - self.open_ref)
        ty = np.tan(np.radians(np.clip(vertical, -80, 80)))
        hx = hx + px * np.sin(np.radians(yaw))
        hy = hy + py * np.sin(np.radians(pitch))
        s = math.exp(min(max(log_s, -5.0), 10.0))
        sk = s * np.exp(rho)
        rects = np.asarray(self.rects, dtype=float)[screens]
        uc, vc = rects[:, 0] + rects[:, 2] / 2, rects[:, 1] + rects[:, 3] / 2
        depth = hz - (z + dz)
        X, Y = hx + depth * tx, hy + depth * ty
        xc, yc = (cu - uc) / s, (vc - cv) / s  # Where the shared plane puts the display centre.
        return np.stack([uc + du - sk * (X - xc), vc + dv + sk * (Y - yc)], axis=1)

    def apply(self, sample: Sequence[float | None]) -> Point:
        has_eyes = len(sample) >= 4 and sample[2] is not None and sample[3] is not None
        if not has_eyes and self.eyes and self.head_only is not None:
            return self.head_only.apply(sample)
        if not (len(sample) >= 7 and all(v is not None for v in sample[4:7])):
            sample = (*sample[:4], *self._typical_position(), *sample[7:8])
        F = _features([sample], self.open_ref)
        candidates = self._project(np.repeat(F, len(self.rects), 0), np.arange(len(self.rects)))
        best, best_key = 0, (math.inf, math.inf)
        for index, ((u, v), (left, top, width, height)) in enumerate(zip(candidates, self.rects)):
            outside = math.hypot(max(left - u, 0.0, u - left - width), max(top - v, 0.0, v - top - height))
            centred = abs(u - left - width / 2) / width + abs(v - top - height / 2) / height
            if (outside, centred) < best_key:
                best, best_key = index, (outside, centred)
        return float(candidates[best][0]), float(candidates[best][1])

    def _typical_position(self) -> list[float]:
        located = [f[4:7] for f, _, _ in self.training if len(f) >= 7 and None not in f[4:7]]
        return [float(np.median([row[i] for row in located])) for i in range(3)] if located else [0, 0, 60]

    def recentered(self, sample: Sequence[float | None], point: Point) -> GeometricGaze:
        moved = GeometricGaze(list(self.params), self.rects, self.eyes, self.calibrated_displays,
                              self.samples, self.training_error, self.validation_error,
                              dict(self.per_display_error), list(self.training),
                              open_ref=self.open_ref)
        for _ in range(4):  # Each display scales a little differently, so converge in a few steps.
            now = moved.apply(sample)
            moved.params[GLOBAL.index("cu")] += point[0] - now[0]
            moved.params[GLOBAL.index("cv")] += point[1] - now[1]
        if self.head_only is not None:
            moved.head_only = self.head_only.recentered(sample, point)
        return moved

    # Fitting ---------------------------------------------------------------------------------

    @classmethod
    def fit(
        cls,
        samples: list[tuple[Sequence[float | None], Point]],
        rects: Sequence[Rect],
        weights: Sequence[float] | None = None,
        init: GeometricGaze | None = None,
        loo: bool = True,
    ) -> GeometricGaze:
        model = cls._fit(samples, rects, weights, init)
        if loo:
            model.training_error = model._leave_one_out(samples, weights)
        return model

    @classmethod
    def _fit(cls, samples, rects, weights=None, init=None, only=None) -> GeometricGaze:
        """``only``: names of the parameters to fit (GLOBAL and PER_DISPLAY names, the latter for
        every display); the rest stay at ``init``. None fits them all."""
        rects = [tuple(float(v) for v in r) for r in rects]
        if len(samples) < 6:
            raise ValueError("At least 6 targets are needed for the 3D gaze model")
        if not all(len(f) >= 7 and None not in f[4:7] for f, _ in samples):
            raise ValueError("The 3D gaze model needs the head position for every sample")
        w = np.ones(len(samples)) if weights is None else np.asarray(weights, dtype=float)
        eye_rows = [i for i, (f, _) in enumerate(samples) if f[2] is not None and f[3] is not None]
        use_eyes = len(eye_rows) >= 6 and len(eye_rows) >= 0.6 * len(samples)
        head = cls._solve(samples, rects, w, eyes=False, init=init.head_only if init else None, only=only)
        if use_eyes:
            model = cls._solve([samples[i] for i in eye_rows], rects, w[eye_rows], eyes=True,
                               init=init if init and init.eyes else None, only=only)
            model.head_only = head
        else:
            model = head
        model.samples = len(samples)
        model.calibrated_displays = len({_nearest_display(p, rects) for _, p in samples})
        model.training = [(list(f), [float(p[0]), float(p[1])], float(x))
                          for (f, p), x in zip(samples, w, strict=True)]
        return model

    @classmethod
    def _solve(cls, samples, rects, w, eyes: bool, init: GeometricGaze | None, only=None) -> GeometricGaze:
        open_ref = _open_ref([f for f, _ in samples]) if eyes else 0.0
        F = _features([f for f, _ in samples], open_ref)
        targets = np.array([p for _, p in samples], dtype=float)
        screens = np.array([_nearest_display(p, rects) for p in targets])
        sqrt_w = np.sqrt(w)
        shell = cls([0.0] * (len(GLOBAL) + len(PER_DISPLAY) * len(rects)), rects, eyes,
                    open_ref=open_ref)
        free = np.ones(len(shell.params), dtype=bool)
        if not eyes:
            free[[GLOBAL.index(name) for name in EYE_TERMS]] = False
        if only is not None and init is not None and len(init.params) == len(shell.params):
            names = list(GLOBAL) + [name for _ in rects for name in PER_DISPLAY]
            free &= np.array([name in only for name in names])
        priors = []  # (index, centre, sigma)
        for name in ("z", "px", "py", "log_kp", *EYE_TERMS):
            priors.append((GLOBAL.index(name), 0.0, PRIOR_SIGMA[name]))
        for k in range(len(rects)):
            for j, name in enumerate(PER_DISPLAY):
                priors.append((len(GLOBAL) + k * len(PER_DISPLAY) + j, 0.0, PRIOR_SIGMA[name]))
        prior_index = np.array([i for i, _, _ in priors])
        prior_centre = np.array([c for _, c, _ in priors])
        prior_sigma = np.array([s for _, _, s in priors])

        def residuals(p: np.ndarray) -> np.ndarray:
            fit = (shell._project(F, screens, p) - targets) * sqrt_w[:, None]
            scale = [(abs(p[GLOBAL.index(name)]) - 1) / ANGLE_GAIN_SIGMA for name in ("a_yaw", "b_pitch")]
            scale.append((p[GLOBAL.index("log_s")] - LOG_SCALE_PRIOR[0]) / LOG_SCALE_PRIOR[1])
            return np.concatenate([fit.ravel(), P * (p[prior_index] - prior_centre) / prior_sigma,
                                   P * np.array(scale)])

        starts = []
        if init is not None and len(init.params) == len(shell.params):
            start = np.array(init.params, dtype=float)
            if not eyes:
                start[[GLOBAL.index(name) for name in EYE_TERMS]] = 0.0
            starts.append(start)
        else:
            # u falls as tan(a_yaw·yaw) grows and v rises with tan(b_pitch·pitch), so the signs
            # follow from how the targets move with the head angles. Try the other signs only if
            # the data cannot tell (no spread).
            sx = -np.sign(np.corrcoef(F[:, 0], targets[:, 0])[0, 1]) if np.ptp(F[:, 0]) > 0 else 0
            sy = np.sign(np.corrcoef(F[:, 1], targets[:, 1])[0, 1]) if np.ptp(F[:, 1]) > 0 else 0
            for x_sign in ((sx,) if sx else (1.0, -1.0)):
                for y_sign in ((sy,) if sy else (1.0, -1.0)):
                    starts.append(cls._initial(shell, F, targets, float(x_sign), float(y_sign)))
        best, best_cost = None, math.inf
        for start in starts:
            solution, cost = _levenberg_marquardt(residuals, start, free)
            if cost < best_cost:
                best, best_cost = solution, cost
        shell.params = [float(v) for v in best]
        return shell

    @staticmethod
    def _initial(shell: GeometricGaze, F: np.ndarray, targets: np.ndarray, sx: float, sy: float):
        p = np.zeros(len(shell.params))
        p[GLOBAL.index("a_yaw")], p[GLOBAL.index("b_pitch")] = sx, sy
        yaw, pitch, _, _, hx, hy, hz, _ = F.T
        X = hx + hz * np.tan(np.radians(sx * yaw))
        Y = hy + hz * np.tan(np.radians(sy * pitch))
        # u = cu − s·X, v = cv + s·Y: linear in (cu, cv, s).
        A = np.zeros((2 * len(F), 3))
        A[0::2, 0], A[0::2, 2] = 1, -X
        A[1::2, 1], A[1::2, 2] = 1, Y
        (cu, cv, s), *_ = np.linalg.lstsq(A, targets.ravel(), rcond=None)
        p[GLOBAL.index("cu")], p[GLOBAL.index("cv")] = cu, cv
        p[GLOBAL.index("log_s")] = math.log(max(abs(s), 1.0))
        return p

    def _leave_one_out(self, samples, weights) -> float | None:
        if len(samples) < 8:
            return None
        w = list(weights) if weights is not None else [1.0] * len(samples)
        errors = []
        for index in range(len(samples)):
            rest = samples[:index] + samples[index + 1:]
            try:
                model = GeometricGaze._fit(rest, self.rects, w[:index] + w[index + 1:], init=self)
            except (ValueError, np.linalg.LinAlgError):
                continue
            sample, point = samples[index]
            errors.append(math.dist(model.apply(sample), point))
        return round(math.sqrt(sum(e * e for e in errors) / len(errors)), 1) if errors else None

    # Persistence ---------------------------------------------------------------------------

    def save(self, path, displays: list[Rect]) -> None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(displays), indent=2), encoding="utf-8")

    def to_dict(self, displays: list[Rect]) -> dict[str, Any]:
        return {
            "version": 3,
            "kind": "geometric",
            "displays": layout_key(displays),
            "params": self.params,
            "rects": [list(r) for r in self.rects],
            "eyes": self.eyes,
            "head_only": self.head_only.params if self.head_only else None,
            "open_ref": self.open_ref,
            "calibrated_displays": self.calibrated_displays,
            "samples": self.samples,
            "training_error": self.training_error,
            "validation_error": self.validation_error,
            "per_display_error": self.per_display_error,
            "training": self.training,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], displays: list[Rect]) -> GeometricGaze | None:
        if data.get("displays") != layout_key(displays):
            return None
        rects = [tuple(float(v) for v in r) for r in data["rects"]]
        training = [(list(f), list(p), float(w)) for f, p, w in data.get("training") or []]

        def upgrade(params: list[float]) -> list[float]:
            """Older saves lack the newest global terms (b_open); they start at 0 (no effect)."""
            params = [float(v) for v in params]
            stored = len(params) - len(PER_DISPLAY) * len(rects)
            if stored >= len(GLOBAL):
                return params
            return params[:stored] + [0.0] * (len(GLOBAL) - stored) + params[stored:]

        model = cls(upgrade(data["params"]), rects, bool(data["eyes"]),
                    int(data.get("calibrated_displays", 0)), int(data.get("samples", 0)),
                    data.get("training_error"), data.get("validation_error"),
                    dict(data.get("per_display_error") or {}), training,
                    open_ref=float(data.get("open_ref") or 0.0))
        if data.get("head_only"):
            model.head_only = cls(upgrade(data["head_only"]), rects, False, training=training)
        return model

    def display_of(self, point: Point) -> int | None:
        return display_index(point, self.rects)


def _levenberg_marquardt(residuals, start: np.ndarray, free: np.ndarray, iterations: int = 200):
    p = start.astype(float).copy()
    r = residuals(p)
    cost = float(r @ r)
    damping = 1e-3
    columns = np.flatnonzero(free)
    for _ in range(iterations):
        J = np.zeros((len(r), len(columns)))
        for j, column in enumerate(columns):
            step = 1e-5 * (1.0 + abs(p[column]))
            shifted = p.copy()
            shifted[column] += step
            J[:, j] = (residuals(shifted) - r) / step
        A = J.T @ J
        g = J.T @ r
        improved = False
        while damping < 1e10:
            try:
                delta = np.linalg.solve(A + damping * (np.diag(np.diag(A)) + 1e-9 * np.eye(len(A))), -g)
            except np.linalg.LinAlgError:
                damping *= 10
                continue
            trial = p.copy()
            trial[columns] += delta
            r_trial = residuals(trial)
            trial_cost = float(r_trial @ r_trial)
            if np.isfinite(trial_cost) and trial_cost < cost:
                relative = (cost - trial_cost) / max(cost, 1e-12)
                p, r, cost = trial, r_trial, trial_cost
                damping = max(damping / 3, 1e-9)
                improved = True
                break
            damping *= 4
        if not improved or relative < 1e-5:
            break
    return p, cost
