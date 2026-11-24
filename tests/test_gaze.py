import json
import math
from types import SimpleNamespace

import pytest

from gesture_game.gaze import GazeCalibration, GazeModel, GazeSample
from gesture_game.head_pose import estimate_eye_gaze

MAIN = (0.0, 0.0, 1512.0, 982.0)
TOP = (152.0, -1080.0, 1920.0, 1080.0)


def landmarks_with_iris(shift_x=0.0, shift_y=0.0, closed=False):
    points = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    lid = 0.001 if closed else 0.012

    def eye(left, right, upper, lower, iris, x0):
        points[left] = SimpleNamespace(x=x0, y=0.4)
        points[right] = SimpleNamespace(x=x0 + 0.06, y=0.4)
        points[upper] = SimpleNamespace(x=x0 + 0.03, y=0.4 - lid)
        points[lower] = SimpleNamespace(x=x0 + 0.03, y=0.4 + lid)
        points[iris] = SimpleNamespace(x=x0 + 0.03 + shift_x * 0.06, y=0.4 + shift_y * 0.06)

    eye(33, 133, 159, 145, 468, 0.40)
    eye(362, 263, 386, 374, 473, 0.54)
    return points


def test_eye_gaze_features_follow_the_iris_and_detect_blinks():
    centre = estimate_eye_gaze(landmarks_with_iris(), 1000, 1000)
    assert centre["x"] == pytest.approx(0.0) and centre["y"] == pytest.approx(0.0)
    right_down = estimate_eye_gaze(landmarks_with_iris(0.1, 0.05), 1000, 1000)
    assert right_down["x"] == pytest.approx(0.1, abs=1e-3)
    assert right_down["y"] == pytest.approx(0.05, abs=1e-3)
    assert estimate_eye_gaze(landmarks_with_iris(closed=True), 1000, 1000)["open"] < 0.1
    assert estimate_eye_gaze(landmarks_with_iris()[:468], 1000, 1000)["x"] is None


def synthetic_point(yaw, pitch, ex, ey):
    return (756 + 40 * yaw + 3000 * ex, 491 + 50 * pitch + 3000 * ey)


# Head and eye offsets vary independently, as they do across a real calibration.
POSES = [
    (0, 0, 0, 0), (-20, -12, 0.02, -0.03), (15, -14, -0.03, 0.02), (-6, 9, 0.04, 0.03),
    (9, 6, -0.05, -0.01), (-28, -18, -0.01, 0.04), (22, -20, 0.05, -0.04), (3, -4, -0.04, 0.01),
    (-12, 3, 0.03, -0.02), (6, -9, 0.0, -0.03),
]


def test_gaze_model_learns_eyes_and_head_and_falls_back_to_head_only(tmp_path):
    samples = [(pose, synthetic_point(*pose)) for pose in POSES]
    model = GazeModel.fit(samples, displays=2)
    assert model.uses_eyes
    # Eyes moved, head still: only the eye-aware model can follow.
    assert model.apply((0, 0, 0.05, 0.0)) == pytest.approx(synthetic_point(0, 0, 0.05, 0.0), abs=40)
    assert model.training_error is not None and model.training_error < 60
    head_only = model.apply((10, 0, None, None))
    assert math.isfinite(head_only[0]) and math.isfinite(head_only[1])

    moved = model.recentered((2, 1, 0.0, 0.0), (756, 491))
    assert moved.apply((2, 1, 0.0, 0.0)) == pytest.approx((756, 491))

    path = tmp_path / "gaze.json"
    model.save(path, [MAIN, TOP])
    loaded = GazeModel.load(path, [TOP, MAIN])
    assert loaded.apply((5, -5, 0.01, 0.0)) == pytest.approx(model.apply((5, -5, 0.01, 0.0)))
    assert GazeModel.load(path, [MAIN]) is None


def leaning_point(yaw, pitch, ex, ey, hx, hy, hz):
    # Leaning 1 cm sideways moves the gazed point about 40 points; sitting back stretches angles.
    stretch = hz / 60
    return (756 + 40 * yaw * stretch + 3000 * ex + 40 * hx, 491 + 50 * pitch * stretch + 3000 * ey + 40 * hy)


def test_gaze_model_uses_head_position_when_the_training_data_varies_in_position(tmp_path):
    samples = []
    for index, pose in enumerate(POSES * 2):
        position = ((index % 3 - 1) * 6.0, (index % 2) * 2.0, 60.0 + (index % 4) * 4.0)
        features = (*pose, *position)
        samples.append((features, leaning_point(*features)))
    model = GazeModel.fit(samples, displays=1)
    assert model.uses_position and model.uses_eyes
    plain = GazeModel.fit([((*f[:4],), p) for f, p in samples], displays=1)
    assert not plain.uses_position
    # Lean 6 cm left without turning: only the position-aware model follows.
    leaning = (0, 0, 0.0, 0.0, -6.0, 0.0, 60.0)
    truth = leaning_point(*leaning)
    assert math.dist(model.apply(leaning), truth) < 40
    assert math.dist(plain.apply(leaning), truth) > 150
    # Samples without position fall back to a typical position instead of failing.
    assert math.isfinite(model.apply((0, 0, 0.0, 0.0))[0])

    path = tmp_path / "gaze.json"
    model.save(path, [MAIN])
    loaded = GazeModel.load(path, [MAIN])
    assert loaded.apply(leaning) == pytest.approx(model.apply(leaning))
    assert len(loaded.training) == len(samples)


def test_version_2_models_still_load(tmp_path):
    path = tmp_path / "gaze.json"
    path.write_text(json.dumps({
        "version": 2, "displays": [[0, 0, 1512, 982]],
        "head": {"mean": [0, 0], "scale": [1, 1], "weights": [[40, 0, 756], [0, 50, 491]]},
        "full": None,
    }))
    model = GazeModel.load(path, [MAIN])
    assert model.apply((1, 1, None, None, 5.0, 0.0, 60.0)) == pytest.approx((796, 541))


class FakeCamera:
    def __init__(self):
        self.now = 0.0
        self.pose = (0.0, 0.0, 0.0, 0.0)
        self.openness = 0.3
        self.jitter = 0.0
        self.position = (None, None, None)

    def clock(self):
        return self.now

    def read(self):
        yaw, pitch, ex, ey = self.pose
        wobble = self.jitter * (1 if int(self.now * 30) % 2 else -1)
        return GazeSample(self.now, yaw + wobble, pitch, ex, ey, self.openness, *self.position)

    def run(self, session, seconds):
        for _ in range(int(seconds * 30)):
            self.now += 1 / 30
            session.poll()


def test_calibration_session_captures_fits_validates_and_saves():
    camera = FakeCamera()
    saved = []
    session = GazeCalibration(camera.read, lambda model, screens: saved.append(model), camera.clock)
    status = session.start([MAIN, TOP])
    targets = status["targets"]
    assert [t["kind"] for t in targets].count("calibration") == 16  # 5 per screen + 3 leaning back per screen.
    assert [t["screen"] for t in targets if t["prompt"]] == [0, 0, 0, 1, 1, 1]
    assert [t["kind"] for t in targets].count("validation") == 4  # Two check dots per screen.

    def solve(point):
        # Invert the synthetic user with a fixed eye/head split: half the move from each.
        dx, dy = point[0] - 756, point[1] - 491
        return (dx / 2 / 40, dy / 2 / 50, dx / 2 / 3000, dy / 2 / 3000)

    for target in targets:
        if target["kind"] != "calibration":
            continue
        session.begin_target(target["index"])
        camera.pose = solve(target["point"])
        settle = 1.4 if target["prompt"] else 0.5  # Lean-back dots wait longer to settle.
        camera.run(session, settle)
        assert session.status()["targets"][target["index"]]["status"] == "settling"
        camera.run(session, 0.6)
        assert session.status()["targets"][target["index"]]["status"] == "captured"
    assert session.status()["state"] == "VALIDATING"

    for target in targets:
        if target["kind"] == "validation":
            session.begin_target(target["index"])
            camera.pose = solve(target["point"])
            camera.run(session, 1.5)
    status = session.status()
    assert status["state"] == "DONE"
    assert status["result"]["uses_eyes"] is True
    assert status["result"]["validation_error"] < 100
    assert saved and saved[0].calibrated_displays == 2


def test_calibration_reports_how_far_the_user_leans_back():
    camera = FakeCamera()
    camera.position = (0.0, 2.0, 60.0)
    session = GazeCalibration(camera.read, lambda *_: None, camera.clock)
    targets = session.start([MAIN])["targets"]
    for target in targets[:5]:  # The upright dots.
        session.begin_target(target["index"])
        camera.run(session, 1.2)
    posture = session.status()["posture"]
    assert posture["upright"] == 60.0 and posture["leaning"] is False
    camera.position = (0.0, 5.0, 67.0)
    camera.run(session, 0.1)
    posture = session.status()["posture"]
    assert posture["farther"] == 7.0 and posture["leaning"] is True


def test_calibration_waits_for_steady_gaze_skips_blinks_and_times_out():
    camera = FakeCamera()
    session = GazeCalibration(camera.read, lambda *_: None, camera.clock)
    session.start([MAIN])
    session.begin_target(0)
    camera.jitter = 4.0  # Head wobbling more than the 3 degree limit.
    camera.run(session, 2.0)
    assert session.status()["targets"][0]["status"] == "collecting"
    camera.jitter = 0.0
    camera.openness = 0.05  # Eyes closed: samples are ignored.
    camera.run(session, 1.0)
    assert session.status()["targets"][0]["status"] == "collecting"
    camera.run(session, 6.5)  # Past the 9 s timeout.
    assert session.status()["targets"][0]["status"] == "skipped"
    with pytest.raises(ValueError, match="calibration targets first"):
        session.begin_target(8)  # First validation dot (5 regular + 3 leaning-back dots before it).


def run_session(session, camera, targets, solve):
    for target in targets:
        session.begin_target(target["index"])
        camera.pose = solve(target["point"])
        camera.run(session, 2.6)


def three_d_camera():
    camera = FakeCamera()
    camera.position = (0.0, 2.0, 60.0)
    return camera


def solve_3d(point):
    dx, dy = point[0] - 756, point[1] - 491
    return (dx / 2 / 40, dy / 2 / 50, dx / 2 / 3000, dy / 2 / 3000)


def test_a_3d_calibration_is_saved_and_one_screen_can_be_redone(tmp_path):
    path = tmp_path / "gaze.json"
    screens = [MAIN, TOP]
    saved = []

    def store(model, _screens):
        model.save(path, screens)
        saved.append(model)

    session = GazeCalibration(three_d_camera().read, store, load_base=lambda: GazeModel.load(path, screens))
    camera = three_d_camera()
    session.read_sample, session.clock = camera.read, camera.clock
    run_session(session, camera, session.start(screens)["targets"], solve_3d)
    assert session.status()["state"] == "DONE" and path.exists()
    first = GazeModel.load(path, screens)
    assert first is not None and len(first.training) == 16

    # Redo only the second screen: its dots are replaced, the first screen's are kept.
    status = session.start(screens, only_screen=1)
    assert {t["screen"] for t in status["targets"]} == {1}
    assert len(status["targets"]) == 5 + 3 + 2
    run_session(session, camera, status["targets"], solve_3d)
    status = session.status()
    assert status["state"] == "DONE" and "Recalibrated screen 2" in status["message"]
    redone = GazeModel.load(path, screens)
    assert len(redone.training) == 16
    assert set(status["result"]["per_display_error"]) == {"0", "1"}


def test_redoing_a_screen_needs_a_saved_calibration_and_save_failures_are_reported():
    camera = three_d_camera()

    def broken(_model, _screens):
        raise OSError("disk full")

    session = GazeCalibration(camera.read, broken, camera.clock, load_base=lambda: None)
    with pytest.raises(ValueError, match="Calibrate all screens once"):
        session.start([MAIN, TOP], only_screen=1)
    run_session(session, camera, session.start([MAIN])["targets"], solve_3d)
    status = session.status()
    assert status["state"] == "FAILED" and "could not be saved" in status["message"]


def test_try_it_still_shows_live_gaze_after_the_result_page_sat_idle():
    camera = three_d_camera()
    session = GazeCalibration(camera.read, lambda *_: None, camera.clock)
    run_session(session, camera, session.start([MAIN])["targets"], solve_3d)
    assert session.status()["state"] == "DONE"
    camera.now += 20  # The result card was open for 20 s without any status requests.
    session._run()  # The sampling loop notices and stops, without cancelling.
    assert session.status()["state"] == "DONE"  # Asking again ("Try it") restarts sampling.
    assert session._thread is not None and session._thread.is_alive()
    camera.now += 0.1
    session.poll()
    assert session.predict_now() is not None
    session.cancel()


def test_adding_a_posture_appends_dots_without_check_dots(tmp_path):
    path = tmp_path / "gaze.json"
    screens = [MAIN, TOP]
    camera = three_d_camera()
    session = GazeCalibration(camera.read, lambda model, _s: model.save(path, screens), camera.clock,
                              load_base=lambda: GazeModel.load(path, screens))
    run_session(session, camera, session.start(screens)["targets"], solve_3d)
    before = GazeModel.load(path, screens)
    camera.position = (8.0, 6.0, 70.0)  # Sitting somewhere new.
    status = session.start(screens, add_posture=True)
    assert len(status["targets"]) == 4 and all(t["kind"] == "calibration" for t in status["targets"])
    run_session(session, camera, status["targets"], solve_3d)
    status = session.status()
    assert status["state"] == "DONE" and "Added this posture" in status["message"]
    after = GazeModel.load(path, screens)
    assert len(after.training) == len(before.training) + 4
    assert after.per_display_error == before.per_display_error
