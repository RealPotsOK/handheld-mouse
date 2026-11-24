import math
from typing import ClassVar

from test_gaze import MAIN, POSES, TOP, synthetic_point
from test_mouse_control import Rig

from gesture_game.gaze import GazeModel
from gesture_game.gaze_learning import GazeLearner, LearningSettings
from gesture_game.mouse_control import GAZE, LEFT, MOVE, SCROLL, MouseSettings


def shifted_truth(pose, shift=(80.0, -40.0)):
    """Where the user really looks after moving their seat: the calibration is off by ``shift``."""
    x, y = synthetic_point(*pose)
    return x + shift[0], y + shift[1]


def closer_truth(pose):
    """Sitting closer: every head/eye movement now reaches 30 % farther from the centre."""
    x, y = synthetic_point(*pose)
    return 756 + (x - 756) * 1.3, 491 + (y - 491) * 1.3


def calibrated():
    return GazeModel.fit([(pose, synthetic_point(*pose)) for pose in POSES], displays=1)


def use(learner, model, pose, now, point=None, truth=shifted_truth):
    """One thumb press (aim at ``pose``) followed by a click at ``point`` (default: the truth)."""
    learner.begin_aim()
    for _ in range(6):
        learner.aim_sample(pose)
    placed = learner.correct(model.apply(pose), pose)
    learner.end_aim(now, placed)
    return learner.click(point or truth(pose), now + 0.8, model)


def test_corrections_absorb_a_posture_change_and_the_error_falls(tmp_path):
    model = calibrated()
    learner = GazeLearner(tmp_path / "refined.json", LearningSettings(refit_every=1000))
    learner.start(model, [MAIN])
    for index, pose in enumerate(POSES * 2):
        use(learner, model, pose, now=index * 5.0)
    first, last = learner.errors[0], learner.errors[-1]
    assert first > 80 and last < 15
    assert learner.snapshot()["clicks_learned"] == len(POSES) * 2
    assert learner.snapshot()["counts"]["thumb"] == len(POSES) * 2


def test_each_display_gets_its_own_correction():
    model = GazeModel.fit([(pose, synthetic_point(*pose)) for pose in POSES], displays=2)
    learner = GazeLearner(None, LearningSettings(refit_every=1000))
    learner.start(model, [MAIN, TOP])
    on_main = [p for p in POSES if 0 <= model.apply(p)[1] < 982]
    on_top = [p for p in POSES if model.apply(p)[1] < 0]
    for index in range(8):  # Only the top display is off, by 150 pt to the right.
        for pose in on_top:
            use(learner, model, pose, now=index * 10.0, truth=lambda q: shifted_truth(q, (150.0, 0.0)))
        for pose in on_main:
            use(learner, model, pose, now=index * 10.0 + 5, truth=lambda q: synthetic_point(*q))
    top_pose, main_pose = on_top[0], on_main[0]
    assert math.dist(learner.correct(model.apply(top_pose), top_pose), shifted_truth(top_pose, (150.0, 0.0))) < 20
    assert math.dist(learner.correct(model.apply(main_pose), main_pose), synthetic_point(*main_pose)) < 20


def test_refit_is_kept_only_when_it_predicts_new_clicks_better_and_survives_restart(tmp_path):
    path = tmp_path / "refined.json"
    model = calibrated()
    learner = GazeLearner(path, LearningSettings(refit_every=5, min_refit_samples=10))
    learner.start(model, [MAIN])
    current = model
    for index, pose in enumerate(POSES * 3):
        better = use(learner, current, pose, now=index * 5.0, truth=closer_truth)
        current = better or current
    assert learner.refits >= 1 and learner.refined
    pose = (4, -6, 0.01, 0.02)  # Not one of the clicked poses.
    before = math.dist(model.apply(pose), closer_truth(pose))
    after = math.dist(learner.correct(current.apply(pose), pose), closer_truth(pose))
    assert after < before / 2

    restarted = GazeLearner(path)
    loaded = restarted.start(model, [MAIN])
    assert loaded is not None and loaded.apply(pose) == current.apply(pose)
    assert len(restarted.clicks) == len(learner.clicks)
    restarted.reset()
    assert not path.exists()


def test_untrustworthy_clicks_are_ignored():
    model = calibrated()
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    pose = POSES[1]
    far = (shifted_truth(pose)[0] + 400, shifted_truth(pose)[1])
    use(learner, model, pose, now=0.0, point=far)  # Changed their mind: too large a correction.
    # A plain click with no recent gaze, then one far from where they were looking.
    learner.click(shifted_truth(pose), 21.0, model)
    for step in range(20):
        learner.recent_sample(30.0 + step * 0.03, pose)
    learner.click((model.apply(pose)[0] + 500, model.apply(pose)[1]), 30.6, model)
    assert learner.clicks == []


def test_any_click_near_the_gaze_is_learned_from_the_gaze_just_before_it():
    model = calibrated()
    learner = GazeLearner(None, LearningSettings(refit_every=1000))
    learner.start(model, [MAIN])
    pose = POSES[3]
    for step in range(20):
        learner.recent_sample(10.0 + step * 0.03, pose)
    learner.click(shifted_truth(pose), 10.6, model)
    assert learner.counts["click"] == 1 and learner.clicks[0].weight == learner.settings.click_weight


def test_teaching_refits_toward_the_taught_points():
    model = calibrated()
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    current = model
    for pose in POSES[:6]:
        current = learner.teach(pose, closer_truth(pose), current) or current
    assert learner.snapshot()["taught"] == 6 and learner.refits >= 1
    pose = POSES[7]
    assert math.dist(current.apply(pose), closer_truth(pose)) < math.dist(model.apply(pose), closer_truth(pose))


def test_new_head_positions_are_flagged():
    samples = [((*pose, 0.0, 2.0, 60.0), synthetic_point(*pose)) for pose in POSES]
    model = GazeModel.fit(samples, displays=1)
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    assert learner.novelty((0, 0, 0, 0, 1.0, 2.0, 61.0)) < 2
    assert learner.novelty((0, 0, 0, 0, 15.0, 2.0, 60.0)) > learner.settings.novel_cm
    assert learner.posture((0, 0, 0, 0, 0.0, 2.0, 60.0)) == "upright"
    assert learner.posture((0, 0, 0, 0, 0.0, 2.0, 75.0)) == "leaning back"


def test_holding_ring_and_double_tapping_top_teaches_the_pointer_position(tmp_path):
    rig = Rig(MouseSettings(head_mode="clutch"), head=(10.0, 0.0, None, None))
    rig.mouse = type(rig.mouse)(
        rig.sink, rig.state, head=lambda: rig.head_value, settings=MouseSettings(head_mode="clutch"),
        clock=lambda: rig.now, learning_path=tmp_path / "refined.json",
    )
    rig.armed()

    def frames(count, buttons=0):
        for step in range(count):
            rig.head_value = (10.0 + (step % 2) * 0.01, 0.0, None, None)
            rig.frame(buttons=buttons)

    frames(10, GAZE)  # The old top double-click alone no longer teaches.
    frames(10)
    frames(10, GAZE)
    frames(100)
    assert rig.mouse.snapshot()["teach"] is None

    frames(10, SCROLL)  # Ring first, then two top taps.
    frames(10, SCROLL | GAZE)
    frames(10, SCROLL)
    frames(10, SCROLL | GAZE)
    frames(4, SCROLL)
    assert rig.mouse.snapshot()["teach"]["state"] == "capturing"
    frames(20, SCROLL)
    frames(120)  # Ring released; 0.7 s of steady gaze in all.
    teach = rig.mouse.snapshot()["teach"]
    assert teach["state"] == "saved", teach
    assert rig.mouse.snapshot()["gaze_learning"]["taught"] == 1
    assert (rig.sink.x, rig.sink.y) == (500, 400)  # Teaching never moves the pointer.
    assert rig.sink.events == []  # The chord sends no click, key or scroll.


def test_moving_the_pointer_during_a_teach_capture_cancels_it(tmp_path):
    rig = Rig(MouseSettings(head_mode="clutch"), head=(10.0, 0.0, None, None))
    rig.mouse = type(rig.mouse)(
        rig.sink, rig.state, head=lambda: rig.head_value, settings=MouseSettings(head_mode="clutch"),
        clock=lambda: rig.now, learning_path=tmp_path / "refined.json",
    )
    rig.armed()
    for buttons in [SCROLL] * 10 + [SCROLL | GAZE] * 10 + [SCROLL] * 10 + [SCROLL | GAZE] * 10 + [SCROLL] * 4:
        rig.frame(buttons=buttons)
    assert rig.mouse.snapshot()["teach"]["state"] == "capturing"
    rig.sink.x += 40  # Something else moved the pointer.
    rig.frame()
    assert rig.mouse.snapshot()["teach"]["state"] == "failed"
    assert rig.mouse.snapshot()["gaze_learning"]["taught"] == 0


def test_thumb_correct_click_feeds_the_learner(tmp_path):
    rig = Rig(MouseSettings(head_mode="clutch"), head=(10.0, 0.0, None, None))
    rig.mouse = type(rig.mouse)(
        rig.sink, rig.state, head=lambda: rig.head_value, settings=MouseSettings(head_mode="clutch"),
        clock=lambda: rig.now, learning_path=tmp_path / "refined.json",
    )
    rig.armed()
    for step in range(60):  # Thumb: gaze aim for 0.2 s, then the wrist nudges down.
        rig.head_value = (10.0 + (step % 2) * 0.01, 0.0, None, None)
        rig.frame(buttons=MOVE, rate=(0, 60, 0) if step > 45 else (0, 0, 0))
    rig.frame(buttons=MOVE | LEFT)
    rig.frame()
    learning = rig.mouse.snapshot()["gaze_learning"]
    assert learning["clicks_learned"] == 1 and learning["recent_error"] > 0


def positioned_model():
    samples = [((*pose, 0.0, 2.0, 60.0), synthetic_point(*pose)) for pose in POSES]
    return GazeModel.fit(samples, displays=1)


def test_a_taught_point_fixes_its_head_position_but_not_a_distant_one():
    model = positioned_model()
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    pose = (5, -3, 0.01, 0.0)
    here, far = (*pose, 12.0, 2.0, 60.0), (*pose, -12.0, 2.0, 60.0)  # Leaning right vs left.
    truth = (model.apply(here)[0] + 120, model.apply(here)[1])
    current = learner.teach(here, truth, model) or model
    assert math.dist(learner.correct(current.apply(here), here), truth) < 20
    corrected_far = learner.correct(current.apply(far), far)
    assert math.dist(corrected_far, current.apply(far)) < 5  # 24 cm away: no local correction.


def test_click_samples_from_other_postures_are_not_pushed_out():
    model = positioned_model()
    learner = GazeLearner(None, LearningSettings(refit_every=10_000))
    learner.start(model, [MAIN])
    pose = POSES[0]
    leaning = (*pose[:4], 0.0, 2.0, 80.0)
    for step in range(5):
        learner._add(leaning, model.apply(leaning), 0.5, "thumb", model)
    upright = (*pose[:4], 0.0, 2.0, 60.0)
    for step in range(300):  # A long time sitting upright at the same spot.
        learner._add(upright, model.apply(upright), 0.5, "thumb", model)
    kept = [s for s in learner.clicks if s.features[6] == 80.0]
    assert len(kept) == 5
    assert len([s for s in learner.clicks if s.features[6] == 60.0]) == learner.settings.per_cell


def test_taught_points_from_new_head_positions_count_more():
    model = positioned_model()
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    from gesture_game.gaze_learning import Sample

    heads = [(0.0, 2.0, 60.0)] * 5
    lonely = Sample((0, 0, 0, 0, 20.0, 2.0, 60.0), (0, 0), 1.0, "taught", 0)
    crowded = Sample((0, 0, 0, 0, 0.0, 2.0, 60.0), (0, 0), 1.0, "taught", 1)
    assert learner._boost(lonely, heads + [(20.0, 2.0, 60.0)]) == 2.0
    assert learner._boost(crowded, heads) < 1.3


class Constant:
    """A model that predicts the same point for every gaze (the worst case: it confuses them all)."""

    def apply(self, sample):
        return (700.0, 400.0)


def test_a_taught_gaze_lands_on_its_point_right_after_teaching():
    model = positioned_model()
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    current = model
    for pose in POSES[:8]:
        here = (*pose, 0.0, 2.0, 60.0)
        truth = closer_truth(pose)
        current = learner.teach(here, truth, current) or current
        assert math.dist(learner.correct(current.apply(here), here), truth) < 25
        assert learner.last_teach["after"] < 25
    for pose in POSES[:8]:  # Still true after all the refits.
        here = (*pose, 0.0, 2.0, 60.0)
        assert math.dist(learner.correct(current.apply(here), here), closer_truth(pose)) < 25


def test_gazes_the_model_confuses_keep_their_own_taught_points():
    learner = GazeLearner(None, LearningSettings(refit_every=10_000))
    learner.start(None, [MAIN])
    model = Constant()
    left, right = (-20.0, -5.0, 0.05, 0.0, 0.0, 2.0, 60.0), (20.0, -5.0, -0.05, 0.0, 0.0, 2.0, 60.0)
    learner.teach(left, (100.0, 400.0), model)
    learner.teach(right, (1400.0, 400.0), model)
    assert math.dist(learner.correct(model.apply(left), left), (100.0, 400.0)) < 25
    assert math.dist(learner.correct(model.apply(right), right), (1400.0, 400.0)) < 25
    far = (-20.0, -5.0, 0.05, 0.0, 0.0, 2.0, 90.0)  # The same gaze 30 cm back: nothing taught there.
    assert math.dist(learner.correct(model.apply(far), far), (700.0, 400.0)) < 5


def test_teaching_again_at_the_same_gaze_replaces_the_older_point():
    learner = GazeLearner(None, LearningSettings(refit_every=10_000))
    learner.start(None, [MAIN])
    model = Constant()
    gaze = (10.0, -5.0, 0.0, 0.0)
    learner.teach(gaze, (900.0, 300.0), model)
    learner.teach((10.5, -5.2, 0.0, 0.0), (1000.0, 200.0), model)  # The first was a mistake.
    assert len(learner.taught) == 1
    assert math.dist(learner.correct(model.apply(gaze), gaze), (1000.0, 200.0)) < 25


def test_one_taught_point_improves_the_whole_display_at_that_seat():
    model = positioned_model()
    learner = GazeLearner(None, LearningSettings(refit_every=10_000))
    learner.start(model, [MAIN])
    seat = (0.0, 2.0, 70.0)  # Closer than calibrated: every point is off by the same shift.
    def truth(pose):
        x, y = model.apply((*pose, *seat))
        return x + 150.0, y - 100.0
    taught = POSES[0]
    current = learner.teach((*taught, *seat), truth(taught), model) or model
    others = [p for p in POSES if math.dist(p[:2], taught[:2]) > 10]
    assert others
    ratios = []
    for pose in others:
        here = (*pose, *seat)
        before = math.dist(model.apply(here), truth(pose))
        after = math.dist(learner.correct(current.apply(here), here), truth(pose))
        assert after < before * 0.8, (pose, before, after)  # Every spot on the display improves,
        ratios.append(after / before)
    assert sum(ratios) / len(ratios) < 0.67  # ... by at least a third on average.


def test_held_out_measurement_and_the_refit_choice():
    model = calibrated()
    learner = GazeLearner(None)
    learner.start(model, [MAIN])
    current = model
    for pose in POSES[:8]:  # Sitting closer: a scale error a refit can learn.
        current = learner.teach(pose, closer_truth(pose), current) or current
    result = learner.generalization
    assert result is not None and result["spot"]["points"] >= 2
    assert result["spot"]["error"] < result["spot"]["calibration"]
    assert result["refit"] is True  # A refit predicts unseen spots better here.


def test_a_refit_that_does_not_predict_unseen_points_is_not_used():
    model = positioned_model()

    class Measured(GazeLearner):
        held_out: ClassVar[dict[bool, float]] = {True: 300.0, False: 200.0}  # Refit vs not.

        def measure(self, samples=None, refit=True):
            error = self.held_out[refit]
            row = {"error": error, "mean": error, "calibration": 250.0, "points": 3, "wrong": 0}
            return {"spot": row, "seat": row}

    learner = Measured(None)
    learner.start(model, [MAIN])
    here = (*POSES[0], 0.0, 2.0, 60.0)
    assert learner.teach(here, model.apply(here), model) is None  # Keeps the calibration.
    assert learner.generalization["refit"] is False
    refitted = learner._fit(learner.samples, model)
    assert learner.teach(here, model.apply(here), refitted) is model  # Goes back to it.
    learner.held_out = {True: 150.0, False: 200.0}
    assert learner.teach(here, model.apply(here), model) not in (None, model)
    assert learner.generalization["refit"] is True


def test_large_thumb_corrections_are_learned_and_implausible_ones_are_not():
    model = calibrated()
    learner = GazeLearner(None, LearningSettings(refit_every=10_000))
    learner.start(model, [MAIN])
    pose = POSES[2]
    placed = model.apply(pose)
    use(learner, model, pose, now=0.0, point=(placed[0] + 400, placed[1]))  # Gaze was far off.
    assert learner.counts["thumb"] == 1
    use(learner, model, POSES[4], now=10.0, point=(model.apply(POSES[4])[0] + 900, 0.0))
    assert learner.counts["thumb"] == 1 and learner.rejected_clicks["too_far"] == 1


def test_a_click_that_contradicts_its_neighbours_fades_out():
    model = positioned_model()
    learner = GazeLearner(None, LearningSettings(refit_every=10_000))
    learner.start(model, [MAIN])
    seat = (0.0, 2.0, 60.0)
    shift = (120.0, -60.0)
    for index, pose in enumerate(POSES):  # Consistent: everything is off by the same shift.
        here = (*pose, *seat)
        x, y = model.apply(here)
        learner._add(here, (x + shift[0], y + shift[1]), 0.5, "thumb", model)
    odd = (*POSES[3][:2], POSES[3][2] + 0.005, POSES[3][3], *seat)  # Looked elsewhere.
    x, y = model.apply(odd)
    learner._add(odd, (x - 350.0, y + 300.0), 0.5, "thumb", model)
    learner._solve()
    weights = learner._consistency
    assert weights[learner.samples[-1].order] < 0.3
    assert min(w for order, w in weights.items() if order != learner.samples[-1].order) > 0.7
    corrected = learner.correct(model.apply(odd), odd)
    assert math.dist(corrected, (x + shift[0], y + shift[1])) < 120  # Follows the majority.
    assert learner.snapshot()["faded"] == 1


def _rig_with_learning(tmp_path):
    rig = Rig(MouseSettings(head_mode="clutch"), head=(10.0, 0.0, None, None))
    rig.mouse = type(rig.mouse)(
        rig.sink, rig.state, head=lambda: rig.head_value, settings=MouseSettings(head_mode="clutch"),
        clock=lambda: rig.now, learning_path=tmp_path / "refined.json",
    )
    rig.armed()
    return rig


def _steer(rig, rest_frames):
    for step in range(60 + rest_frames):  # Gaze aim, a wrist nudge, then the pointer rests.
        rig.head_value = (10.0 + (step % 2) * 0.01, 0.0, None, None)
        rig.frame(buttons=MOVE, rate=(0, 60, 0) if 45 < step <= 60 else (0, 0, 0))


def test_steering_and_resting_without_a_click_is_a_weak_sample(tmp_path):
    rig = _rig_with_learning(tmp_path)
    _steer(rig, rest_frames=120)  # 0.6 s at rest.
    rig.frame()  # Thumb released, no click.
    counts = rig.mouse.snapshot()["gaze_learning"]["counts"]
    assert counts["pause"] == 1 and counts["thumb"] == 0


def test_a_click_after_resting_counts_as_a_thumb_click_only(tmp_path):
    rig = _rig_with_learning(tmp_path)
    _steer(rig, rest_frames=120)
    rig.frame(buttons=MOVE | LEFT)
    rig.frame(buttons=MOVE)
    rig.frame()
    counts = rig.mouse.snapshot()["gaze_learning"]["counts"]
    assert counts["thumb"] == 1 and counts["pause"] == 0


def test_a_short_rest_is_not_a_sample(tmp_path):
    rig = _rig_with_learning(tmp_path)
    _steer(rig, rest_frames=40)  # 0.2 s: still steering.
    rig.frame()
    assert rig.mouse.snapshot()["gaze_learning"]["counts"]["pause"] == 0


def test_held_out_choice_counts_wrong_screens_before_distance():
    model = positioned_model()

    class Measured(GazeLearner):
        def measure(self, samples=None, refit=True):
            if refit:  # Lands on the right screen every time, but further off on average.
                row = {"error": 300.0, "mean": 320.0, "calibration": 250.0, "points": 6, "wrong": 0}
            else:
                row = {"error": 150.0, "mean": 260.0, "calibration": 250.0, "points": 6, "wrong": 3}
            return {"spot": row, "seat": row}

    learner = Measured(None)
    learner.start(model, [MAIN])
    here = (*POSES[0], 0.0, 2.0, 60.0)
    assert learner.teach(here, model.apply(here), model) not in (None, model)
    assert learner.generalization["refit"] is True and learner.decided_by == "held-out"


def _events(learner, rows):
    for calibration, refit in rows:
        learner.shadow.append({"kind": "thumb", "new": False, "calibration": calibration, "refit": refit})


def test_real_use_switches_only_when_the_other_predictor_is_clearly_ahead():
    learner = GazeLearner(None)
    learner.start(calibrated(), [MAIN])
    _events(learner, [([1, 120.0], [1, 118.0])] * 9)
    assert learner._shadow_verdict(using_refit=False) is None  # Too few events yet.
    _events(learner, [([0, 600.0], [1, 130.0])])  # One wrong screen: not enough to switch.
    assert learner._shadow_verdict(using_refit=False) is False
    _events(learner, [([0, 650.0], [1, 140.0])])  # Two fewer wrong screens: switch.
    assert learner._shadow_verdict(using_refit=False) is True
    assert learner._shadow_verdict(using_refit=True) is True  # And stay.
    _events(learner, [([1, 80.0], [1, 200.0])] * 50)  # Later: same screens, clearly shorter distance.
    assert learner._shadow_verdict(using_refit=True) is False


def test_teaches_are_scored_for_both_predictors_before_learning_and_saved(tmp_path):
    path = tmp_path / "refined.json"
    model = calibrated()
    learner = GazeLearner(path)
    learner.start(model, [MAIN])
    current = model
    for pose in POSES[:6]:
        current = learner.teach(pose, closer_truth(pose), current) or current
    scored = [e for e in learner.shadow if "refit" in e]
    assert len(learner.shadow) == 6 and scored  # The first teaches have no refit to score yet.
    first = learner.shadow[0]["calibration"]
    assert first[1] == round(math.dist(model.apply(POSES[0]), closer_truth(POSES[0])), 1)  # Before learning.
    summary = learner.snapshot()["shadow"]
    assert summary["calibration"]["all"]["events"] == 6 and summary["decided_by"] in {"held-out", "calibration"}
    restarted = GazeLearner(path)
    restarted.start(model, [MAIN])
    assert len(restarted.shadow) == 6
