import math
import random

import numpy as np
import pytest

from gesture_game.gaze import GazeModel, fit_best
from gesture_game.gaze_geometry import GLOBAL, PER_DISPLAY, GeometricGaze
from gesture_game.gaze_learning import GazeLearner, LearningSettings

MAIN = (0.0, 0.0, 1512.0, 982.0)
TOP = (152.0, -1080.0, 1920.0, 1080.0)
RECTS = [MAIN, TOP]


def true_world():
    params = dict.fromkeys(GLOBAL, 0.0)
    params.update(a_yaw=-0.5, a_eye=-60.0, b_pitch=0.6, b_eye=90.0, cu=756.0, cv=200.0,
                  log_s=math.log(40.0), z=0.0)
    flat = [params[name] for name in GLOBAL] + [0.0] * (len(PER_DISPLAY) * len(RECTS))
    flat[len(GLOBAL) + len(PER_DISPLAY) + 3] = -8.0  # The upper monitor sits 8 cm behind.
    return GeometricGaze(flat, RECTS, eyes=True)


def samples(world, count, depth, height=2.0, seed=0):
    rng = random.Random(seed)
    out = []
    while len(out) < count:
        features = (rng.uniform(-30, 30), rng.uniform(-30, 10), rng.uniform(-0.12, 0.12),
                    rng.uniform(-0.1, 0.1), rng.uniform(-4, 4), height + rng.uniform(-1, 1),
                    depth + rng.uniform(-2, 2))
        point = world.apply(features)
        if any(r[0] <= point[0] < r[0] + r[2] and r[1] <= point[1] < r[1] + r[3] for r in RECTS):
            noisy = (point[0] + rng.gauss(0, 15), point[1] + rng.gauss(0, 15))
            out.append((features, noisy))
    return out


def mean_error(model, data):
    return sum(math.dist(model.apply(f), p) for f, p in data) / len(data)


def test_3d_model_extrapolates_to_leaning_back_better_than_the_linear_model():
    world = true_world()
    upright = samples(world, 24, depth=60)
    brief_lean = samples(world, 4, depth=75, height=6, seed=1)
    leaning = samples(world, 30, depth=82, height=8, seed=2)  # Farther than any training sample.
    train = upright + brief_lean
    geometric = GeometricGaze.fit(train, RECTS, loo=False)
    linear = GazeModel._fit(train, 2)
    assert mean_error(geometric, upright) < 60
    assert mean_error(geometric, leaning) < 0.6 * mean_error(linear, leaning)


def test_3d_model_round_trips_recenters_and_falls_back_without_eyes(tmp_path):
    world = true_world()
    data = samples(world, 20, depth=60) + samples(world, 6, depth=75, height=6, seed=3)
    model = GeometricGaze.fit(data, RECTS, loo=False)
    assert model.uses_eyes and model.head_only is not None
    sample = data[0][0]
    head_only = model.apply((*sample[:2], None, None, *sample[4:]))
    assert all(math.isfinite(v) for v in head_only)
    moved = model.recentered(sample, (700.0, 400.0))
    assert moved.apply(sample) == pytest.approx((700.0, 400.0), abs=1)

    path = tmp_path / "gaze.json"
    model.save(path, RECTS)  # The calibration page saves through this.
    from_file = GazeModel.load(path, RECTS)
    assert isinstance(from_file, GeometricGaze)
    assert from_file.apply(sample) == pytest.approx(model.apply(sample))
    data_dict = model.to_dict(RECTS)
    loaded = GazeModel.from_dict(data_dict, RECTS)
    assert isinstance(loaded, GeometricGaze)
    assert loaded.apply(sample) == pytest.approx(model.apply(sample))
    assert GazeModel.from_dict(data_dict, [MAIN]) is None


def test_fit_best_prefers_3d_when_position_is_known_and_linear_otherwise():
    world = true_world()
    data = samples(world, 16, depth=60) + samples(world, 6, depth=75, height=6, seed=4)
    assert fit_best(data, RECTS).kind == "geometric"
    assert fit_best([(f[:4], p) for f, p in data], RECTS).kind == "linear"


def test_click_learning_refits_the_3d_model_in_the_background():
    world = true_world()
    base = GeometricGaze.fit(samples(world, 20, depth=60), RECTS, loo=False)
    shifted = true_world()
    shifted.params[GLOBAL.index("log_s")] += 0.3  # The display is farther than calibrated: it stretches.
    learner = GazeLearner(None, LearningSettings(refit_every=5, min_refit_samples=10), background=True)
    learner.start(base, RECTS)
    current = base
    for index, (features, point) in enumerate(samples(shifted, 30, depth=62, seed=5)):
        learner.begin_aim()
        learner.aim_sample(features)
        learner.end_aim(index * 5.0, learner.correct(current.apply(features)))
        learner.click(point, index * 5.0 + 0.5, current)
        for _ in range(200):  # Wait for a background refit, as the mouse loop would.
            if not learner._refitting:
                break
            threading_sleep()
        current = learner.take_refined() or current
    assert learner.refits >= 1 and isinstance(current, GeometricGaze)
    test = samples(shifted, 20, depth=62, seed=6)
    assert mean_error(current, test) < 0.7 * mean_error(base, test)


def threading_sleep():
    import time

    time.sleep(0.01)


def test_levenberg_marquardt_handles_degenerate_starts():
    world = true_world()
    data = samples(world, 8, depth=60)
    model = GeometricGaze.fit(data, RECTS, loo=False)
    assert np.isfinite(model.params).all()



def test_eyelid_opening_recovers_vertical_gaze_that_pitch_and_iris_barely_show():
    world = true_world()
    world.params[GLOBAL.index("b_pitch")] = 0.05  # The head hardly tilts between top and bottom.
    world.params[GLOBAL.index("b_eye")] = 20.0    # The iris barely moves vertically either.
    world.params[GLOBAL.index("b_open")] = -400.0  # The lids open wider looking up.
    world.open_ref = 0.3
    rng = random.Random(11)

    def with_lids(data):
        return [((*f, 0.3 + rng.uniform(-0.04, 0.04)), None) for f, _ in data]

    raw = with_lids(samples(world, 60, depth=60, seed=12) + samples(world, 12, depth=74, height=6, seed=13))
    data = [(f, world.apply(f)) for f, _ in raw]
    data = [(f, p) for f, p in data if any(r[1] <= p[1] < r[1] + r[3] and r[0] <= p[0] < r[0] + r[2] for r in RECTS)]
    train, test = data[: len(data) * 2 // 3], data[len(data) * 2 // 3:]
    with_open = GeometricGaze.fit(train, RECTS, loo=False)
    without = GeometricGaze.fit([(f[:7], p) for f, p in train], RECTS, loo=False)
    vertical = lambda model, rows: sum(abs(model.apply(f)[1] - p[1]) for f, p in rows) / len(rows)
    assert with_open.uses_lids and not without.uses_lids
    assert vertical(with_open, test) < 0.5 * vertical(without, [(f[:7], p) for f, p in test])

    linear = GazeModel._fit(train, 2)
    assert linear.uses_lids and "eye_open" in linear.full.names


def test_a_restricted_refit_moves_only_the_named_parameters():
    world = true_world()
    calibrated = GeometricGaze.fit(samples(world, 24, depth=60), RECTS, loo=False)
    moved = true_world()
    moved.params[GLOBAL.index("z")] = 12.0  # The screens moved 12 cm: only geometry changed.
    new = samples(moved, 12, depth=60, seed=3)
    only = ("cu", "cv", "log_s", "z", "px", "py", "dz")
    refit = GeometricGaze._fit(new, RECTS, init=calibrated, only=only)
    for name in GLOBAL:
        if name not in only:
            index = GLOBAL.index(name)
            assert refit.params[index] == calibrated.params[index], name
    check = samples(moved, 20, depth=60, seed=4)
    assert mean_error(refit, check) < 0.6 * mean_error(calibrated, check)
