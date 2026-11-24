import pytest

from gesture_game.button_gestures import RING, TOP, ButtonGestures


class Clock:
    """Drives ButtonGestures with 5 ms frames, like the controller."""

    def __init__(self):
        self.gestures = ButtonGestures()
        self.now = 0.0
        self.events = []

    def hold(self, buttons, seconds):
        for _ in range(max(1, round(seconds / 0.005))):
            self.now += 0.005
            self.events += self.gestures.update(buttons, self.now)
        return self


def press(seconds, buttons=TOP, after=0.1):
    return Clock().hold(0, 0.05).hold(buttons, seconds).hold(0, after).events


@pytest.mark.parametrize(
    ("held", "expected"),
    [(0.2, ["escape"]), (0.69, ["escape"]), (0.71, ["back"]), (2.49, ["back"]), (2.51, [])],
)
def test_top_alone_is_escape_then_back_then_nothing(held, expected):
    assert press(held) == expected


@pytest.mark.parametrize(("held", "expected"), [(0.1, ["middle_click"]), (0.29, ["middle_click"]), (0.31, [])])
def test_a_quick_ring_tap_is_a_middle_click(held, expected):
    assert press(held, RING) == expected


def test_a_tilted_ring_tap_is_not_a_click():
    clock = Clock().hold(RING, 0.1)
    clock.gestures.mark_ring_active()
    assert clock.hold(0, 0.1).events == []


def teach(tap1=0.1, gap=0.15, tap2=0.1, ring_after=0.2):
    clock = Clock().hold(RING, 0.1)
    clock.hold(RING | TOP, tap1).hold(RING, gap).hold(RING | TOP, tap2).hold(RING, ring_after).hold(0, 0.1)
    return clock.events


def test_ring_then_double_tap_top_teaches_once_and_nothing_else():
    assert teach() == ["teach"]


@pytest.mark.parametrize(
    "kwargs",
    [{"tap1": 0.36}, {"tap2": 0.36}, {"gap": 0.36}],  # A tap over 0.35 s; a release gap over 0.45 s.
)
def test_teach_limits(kwargs):
    assert teach(**kwargs) == []


def test_teach_boundaries_just_inside():
    assert teach(tap1=0.34, tap2=0.1, gap=0.0) == ["teach"]
    assert teach(tap1=0.1, gap=0.34, tap2=0.1) == ["teach"]  # Release gap 0.44 s.


def test_top_first_is_never_teach_and_never_escape():
    clock = Clock().hold(TOP, 0.05).hold(RING | TOP, 0.1).hold(RING, 0.1)
    clock.hold(RING | TOP, 0.1).hold(RING, 0.1).hold(0, 0.6)
    assert clock.events == []


def test_releasing_ring_between_taps_ends_quietly():
    clock = Clock().hold(RING, 0.1).hold(RING | TOP, 0.1).hold(RING, 0.05).hold(0, 0.1)
    clock.hold(TOP, 0.1).hold(0, 0.6)  # The second tap, now without ring.
    assert clock.events == []


@pytest.mark.parametrize(("first", "expected"), [(RING, ["console"]), (TOP, ["console"])])
def test_holding_ring_and_top_opens_the_console_once_in_either_order(first, expected):
    clock = Clock().hold(first, 0.1).hold(RING | TOP, 2.5).hold(0, 0.6)
    assert clock.events == expected


@pytest.mark.parametrize(("held", "expected"), [(0.99, []), (1.01, ["console"])])
def test_console_threshold(held, expected):
    assert Clock().hold(RING, 0.1).hold(RING | TOP, held).hold(0, 0.6).events == expected


def test_console_cue_shows_progress_from_half_a_second():
    clock = Clock().hold(RING | TOP, 0.4)
    assert clock.gestures.cue(clock.now) is None
    clock.hold(RING | TOP, 0.2)
    assert clock.gestures.cue(clock.now)["kind"] == "console"


def test_top_released_between_taps_restarts_the_console_timer():
    clock = Clock().hold(RING, 0.1)
    for _ in range(4):  # Four 0.3 s overlaps add up past 1 s, but none lasts 1 s.
        clock.hold(RING | TOP, 0.3).hold(RING, 0.1)
    assert "console" not in clock.events


def test_a_too_long_teach_tap_does_not_teach_and_opens_the_console_only_at_one_second():
    assert teach(tap1=0.6) == []
    assert teach(tap1=1.1) == ["console"]


def test_back_cue_appears_while_the_hold_qualifies():
    clock = Clock().hold(TOP, 0.75)
    assert clock.gestures.cue(clock.now)["kind"] == "back"
    clock.hold(TOP, 2.0)
    assert clock.gestures.cue(clock.now) is None


def test_reset_swallows_buttons_still_held():
    clock = Clock().hold(TOP, 0.1)
    clock.gestures.reset(TOP)
    assert clock.hold(0, 0.1).events == []
