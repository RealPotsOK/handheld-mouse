import math
from dataclasses import replace

import pytest

from gesture_game.controller import ControllerFrame, ControllerState
from gesture_game.mouse_control import (
    GAZE,
    LEFT,
    MOVE,
    RIGHT,
    SCROLL,
    MouseControlError,
    MouseController,
    MouseSettings,
    parse_axis,
)


class FakeSink:
    name = "fake"
    unavailable_reason = None

    def __init__(self):
        self.available = True
        self.x, self.y = 500.0, 400.0
        self.travel = [0.0, 0.0]  # Sum of the relative deltas (what a game sees), past screen edges too.
        self.events = []

    def position(self):
        return self.x, self.y

    def displays(self):
        return [(0.0, 0.0, 1000.0, 800.0)]

    def main_display(self):
        return (0.0, 0.0, 1000.0, 800.0)

    def move(self, x, y, dx, dy, drag):
        self.x, self.y = x, y
        self.travel[0] += dx
        self.travel[1] += dy
        self.events.append(("move", round(x), round(y), drag))

    def button(self, button, down, x, y, clicks):
        self.events.append(("down" if down else "up", button, clicks))

    def scroll(self, vertical, horizontal):
        self.events.append(("scroll", vertical, horizontal))


class FakeKeys:
    def __init__(self):
        self.taps = []

    def tap(self, key, command=False):
        self.taps.append(("cmd+" if command else "") + key)


class FakeDesktop:
    def __init__(self):
        self.menu = None  # None: unknown, as when Accessibility is not allowed.
        self.app = "Google Chrome"

    def menu_near(self, x, y):
        return self.menu

    def front_app(self):
        return self.app


def rotate(vector, rotation):
    """Rodrigues rotation of vector by the rotation vector (radians)."""
    angle = math.sqrt(sum(value * value for value in rotation))
    if angle == 0:
        return list(vector)
    k = [value / angle for value in rotation]
    cos, sin = math.cos(angle), math.sin(angle)
    cross = [k[1] * vector[2] - k[2] * vector[1], k[2] * vector[0] - k[0] * vector[2],
             k[0] * vector[1] - k[1] * vector[0]]
    dot = sum(a * b for a, b in zip(k, vector, strict=True))
    return [vector[i] * cos + cross[i] * sin + k[i] * dot * (1 - cos) for i in range(3)]


class Rig:
    """Feeds 200 Hz controller frames through ControllerState into MouseController."""

    def __init__(self, settings=None):
        self.now = 10.0
        self.sink = FakeSink()
        self.keys = FakeKeys()
        self.desktop = FakeDesktop()
        self.state = ControllerState(enabled=True, activation_frames=1, clock=lambda: self.now)
        self.mouse = MouseController(
            self.sink,
            self.state,
            settings=settings or MouseSettings(follow_gravity=False),
            clock=lambda: self.now,
            keys=self.keys,
            desktop=self.desktop,
        )
        self.sequence = 0
        self.angle = [0.0, 0.0, 0.0]
        self.gravity = [0.0, 0.0, 1.0]  # Sensor frame, in g; turns as the handle rotates.

    def frame(self, buttons=0, rate=(0, 0, 0), imu_ready=True, linear_g=(0, 0, 0), pins=None):
        self.now += 0.005
        self.sequence += 1
        for axis in range(3):
            self.angle[axis] += rate[axis] * 0.005 * 1000
        self.gravity = rotate(self.gravity, [-math.radians(r) * 0.005 for r in rate])
        accel = [g + a for g, a in zip(self.gravity, linear_g, strict=True)]
        self.state.receive(
            ControllerFrame(
                buttons=buttons,
                still=False,
                imu_ready=imu_ready,
                sequence=self.sequence,
                device_us=self.sequence * 5000,
                angle_mdeg=tuple(round(value) for value in self.angle),
                accel_mg=tuple(round(value * 1000) for value in accel),
                pins=pins,
            )
        )

    def run(self, count, **kwargs):
        for _ in range(count):
            self.frame(**kwargs)

    def armed(self):
        self.run(3)
        self.mouse.arm()
        return self


def test_parse_axis():
    assert parse_axis("-z") == (2, -1.0)
    assert parse_axis("y") == (1, 1.0)
    with pytest.raises(ValueError):
        parse_axis("w")


def test_arm_requires_live_calibrated_controller_and_released_buttons():
    rig = Rig()
    with pytest.raises(MouseControlError, match="Connect"):
        rig.mouse.arm()
    rig.run(3, imu_ready=False)
    with pytest.raises(MouseControlError, match="calibrated"):
        rig.mouse.arm()
    rig.run(3, buttons=LEFT)
    with pytest.raises(MouseControlError, match="Release"):
        rig.mouse.arm()
    rig.sink.available = False
    rig.run(3)
    with pytest.raises(MouseControlError):
        rig.mouse.arm()


def test_disarmed_controller_sends_nothing():
    rig = Rig()
    rig.run(50, buttons=LEFT, rate=(60, 0, 0))
    assert rig.sink.events == []


def test_a_still_tilted_handle_does_not_drift():
    rig = Rig().armed()
    rig.run(40, buttons=MOVE, rate=(0, 60, 0))  # Pitch down 12 degrees, then hold still.
    y = rig.sink.y
    rig.run(400, buttons=MOVE)
    assert (rig.sink.x, rig.sink.y) == (500, y)


def test_yaw_left_moves_the_pointer_left():
    rig = Rig().armed()
    rig.run(40, buttons=MOVE, rate=(0, 0, 60))  # Positive Z rate turns the handle left.
    assert rig.sink.x < 480 and abs(rig.sink.y - 400) <= 3


def test_fast_motion_accelerates():
    slow = Rig().armed()
    slow.run(40, buttons=MOVE, rate=(40, 0, 0))
    fast = Rig().armed()
    fast.run(10, buttons=MOVE, rate=(160, 0, 0))  # Same total rotation in a quarter of the time.
    assert fast.sink.x - 500 > (slow.sink.x - 500) * 1.5


def test_pointer_is_clamped_to_the_displays():
    rig = Rig().armed()
    rig.run(200, buttons=MOVE, rate=(400, 0, 0))
    assert rig.sink.x == 999


def test_buttons_click_drag_and_double_click():
    rig = Rig().armed()
    rig.frame(buttons=LEFT)
    rig.run(20, buttons=LEFT | MOVE, rate=(60, 0, 0))
    rig.frame()
    assert rig.sink.events[0] == ("down", "left", 1)
    assert any(event[0] == "move" and event[3] == "left" for event in rig.sink.events)
    assert rig.sink.events[-1] == ("up", "left", 1)

    rig.sink.events.clear()
    rig.run(2, buttons=LEFT)
    rig.run(2)
    rig.run(2, buttons=LEFT)
    rig.run(2)
    assert [event for event in rig.sink.events if event[0] == "down"] == [
        ("down", "left", 1),
        ("down", "left", 2),
    ]

    rig.frame(buttons=RIGHT)
    assert rig.sink.events[-1] == ("down", "right", 1)  # Right button goes down at once.
    rig.run(10, buttons=RIGHT, rate=(60, 0, 0))  # Movement is still toggled on.
    assert rig.sink.events[-1][0] == "move" and rig.sink.events[-1][3] == "right"  # Right-drag.
    rig.frame()
    assert rig.sink.events[-1] == ("up", "right", 1)


def kinds(rig, kind):
    return [event for event in rig.sink.events if event[0] == kind]


def scroll_total(rig, index=1):
    return sum(event[index] for event in kinds(rig, "scroll"))


def test_no_dead_zone_the_slowest_wrist_motion_moves_the_pointer():
    rig = Rig().armed()
    rig.run(4, buttons=MOVE)
    rig.run(4)
    rig.run(400, rate=(1, 0, 0))  # 1 degree per second for 2 s.
    assert 510 <= rig.sink.x <= 515


def test_roll_scrolls_sideways():
    rig = Rig().armed()
    rig.run(40, buttons=SCROLL, rate=(60, 0, 0))  # Roll right 12 degrees.
    rig.run(60, buttons=SCROLL)
    scrolls = kinds(rig, "scroll")
    assert scrolls and all(event[1] == 0 and event[2] < 0 for event in scrolls)


def test_a_quick_still_ring_tap_middle_clicks_once():
    rig = Rig().armed()
    rig.run(20, buttons=SCROLL)
    rig.run(4)
    assert rig.sink.events == [("down", "middle", 1), ("up", "middle", 1)]

    rig.sink.events.clear()
    rig.run(20, buttons=SCROLL, rate=(0, 100, 0))  # Tilted during the tap: not a click.
    rig.run(4)
    rig.run(120, buttons=SCROLL)  # A long still hold (a pause) is not a click either.
    rig.run(4)
    assert not kinds(rig, "down")


def test_top_tap_is_escape_and_a_held_top_goes_back_once():
    rig = Rig().armed()
    rig.run(20, buttons=GAZE)
    rig.run(4)
    assert rig.keys.taps == ["escape"]

    rig.run(160, buttons=GAZE)  # 0.8 s.
    rig.run(200, buttons=GAZE)  # Still held (1.8 s): nothing yet.
    assert not kinds(rig, "down")
    rig.run(4)
    assert rig.sink.events == [("down", "back", 1), ("up", "back", 1)]

    rig.desktop.app = "Safari"  # Safari ignores the mouse back button.
    rig.run(160, buttons=GAZE)
    rig.run(4)
    assert rig.keys.taps == ["escape", "cmd+["]

    rig.run(600, buttons=GAZE)  # 3 s: cancelled.
    rig.run(4)
    assert rig.keys.taps == ["escape", "cmd+["] and len(kinds(rig, "down")) == 1


def test_signal_loss_disarms_and_releases_held_buttons():
    rig = Rig().armed()
    rig.frame(buttons=LEFT)
    rig.now += 0.5  # No frames for longer than the controller timeout.
    rig.mouse.check_link()
    assert rig.sink.events[-1] == ("up", "left", 1)
    assert rig.mouse.snapshot()["state"] == "DISARMED"


def open_menu(rig):
    rig.run(4, buttons=RIGHT)
    rig.run(4)
    assert rig.sink.events[-1] == ("up", "right", 1)
    rig.desktop.menu = True


def test_ring_steps_a_context_menu_and_index_activates_it():
    rig = Rig().armed()
    open_menu(rig)
    rig.run(30, buttons=SCROLL, rate=(0, 70, 0))  # Tilt down past the step angle.
    rig.run(30, buttons=SCROLL, rate=(0, -70, 0))  # Back to neutral.
    rig.run(30, buttons=SCROLL, rate=(0, 70, 0))
    rig.run(30, buttons=SCROLL, rate=(0, -70, 0))
    rig.run(4)
    assert rig.keys.taps == ["down", "down"] and not kinds(rig, "scroll")
    assert rig.mouse.snapshot()["menu"]
    rig.sink.events.clear()
    rig.run(4, buttons=LEFT)
    rig.run(4)
    assert rig.keys.taps[-1] == "enter" and rig.sink.events == []  # Enter instead of a click.
    assert not rig.mouse.snapshot()["menu"]


def test_a_held_menu_tilt_repeats_after_a_delay():
    rig = Rig().armed()
    open_menu(rig)
    rig.run(30, buttons=SCROLL, rate=(0, 70, 0))  # Down once ...
    rig.run(200, buttons=SCROLL)  # ... then held 1 s: repeats after 0.45 s, every 0.15 s.
    assert rig.keys.taps.count("down") in (4, 5)
    rig.run(30, buttons=SCROLL, rate=(70, -70, 0))  # Roll right, pitch back: open a submenu.
    assert rig.keys.taps[-1] == "right"


def test_index_off_the_menu_is_a_normal_click_that_closes_it():
    rig = Rig().armed()
    open_menu(rig)
    rig.run(30, buttons=SCROLL, rate=(0, 70, 0))
    rig.run(30, buttons=SCROLL, rate=(0, -70, 0))
    rig.run(4)
    rig.desktop.menu = False  # The pointer is no longer on the menu.
    rig.sink.events.clear()
    rig.run(4, buttons=LEFT)
    rig.run(4)
    assert rig.sink.events == [("down", "left", 1), ("up", "left", 1)] and "enter" not in rig.keys.taps


def test_without_a_known_menu_the_ring_scrolls_and_index_clicks():
    rig = Rig().armed()
    rig.run(4, buttons=RIGHT)
    rig.run(4)
    rig.desktop.menu = None  # Accessibility cannot tell.
    rig.run(40, buttons=SCROLL, rate=(0, 70, 0))
    rig.run(60, buttons=SCROLL)
    rig.run(4)
    assert kinds(rig, "scroll") and rig.keys.taps == []


def test_a_top_tap_closes_the_menu():
    rig = Rig().armed()
    open_menu(rig)
    rig.run(30, buttons=SCROLL, rate=(0, 70, 0))
    rig.run(30, buttons=SCROLL, rate=(0, -70, 0))
    rig.run(4)
    rig.run(20, buttons=GAZE)
    rig.run(4)
    assert rig.keys.taps[-1] == "escape" and not rig.mouse.snapshot()["menu"]


def test_thumb_press_toggles_wrist_movement_on_and_off():
    rig = Rig().armed()
    rig.run(40, rate=(60, 0, 0))  # Movement starts off: wrist motion is ignored.
    assert rig.sink.events == [] and not rig.mouse.snapshot()["moving"]

    rig.run(4, buttons=MOVE)  # Press and release the thumb: movement on.
    rig.run(4)
    assert rig.mouse.snapshot()["moving"]
    rig.run(40, rate=(60, 0, 0))  # Positive X rate is a roll to the right; thumb not held.
    assert rig.sink.x > 520 and rig.sink.y == 400
    x = rig.sink.x
    rig.run(40, rate=(0, 60, 0))  # Positive Y rate is nose down.
    assert rig.sink.y > 420 and rig.sink.x == x
    y = rig.sink.y

    rig.run(4, buttons=MOVE)  # Press again: movement off.
    rig.run(4)
    assert not rig.mouse.snapshot()["moving"]
    rig.run(40, rate=(0, 60, 0))
    assert (rig.sink.x, rig.sink.y) == (x, y)

    rig.run(200, buttons=MOVE, rate=(0, 0, 0))  # Holding the thumb is a single toggle.
    rig.run(4)
    assert rig.mouse.snapshot()["moving"]


def test_moving_the_whole_handle_does_not_move_the_pointer():
    rig = Rig().armed()
    rig.run(4, buttons=MOVE)
    rig.run(4)
    for linear_g in ((0, 0.4, 0), (0, 0, 0.4), (0.4, 0, 0)):
        rig.run(30, linear_g=linear_g)  # Push the handle without rotating it ...
        rig.run(30, linear_g=tuple(-value for value in linear_g))  # ... and brake.
        rig.run(60)
    assert rig.mouse.snapshot()["moving"]
    assert not any(event[0] == "move" for event in rig.sink.events)


def test_disarming_turns_movement_off():
    rig = Rig().armed()
    rig.run(4, buttons=MOVE)
    rig.run(4)
    rig.mouse.disarm()
    rig.mouse.arm()
    assert not rig.mouse.snapshot()["moving"]
    rig.run(40, rate=(60, 0, 0))
    assert rig.sink.events == []


def test_ring_and_top_chord_does_nothing():
    for first in (SCROLL, GAZE):
        rig = Rig().armed()
        rig.run(10, buttons=first)
        rig.run(400, buttons=GAZE | SCROLL)
        rig.run(4, buttons=first)
        rig.run(200)
        assert rig.mouse.snapshot()["state"] == "ARMED"
        assert rig.keys.taps == [] and rig.sink.events == []


def toggle_on(rig, button=MOVE):
    rig.run(4, buttons=button)
    rig.run(4)


def test_buttons_can_be_given_other_actions():
    buttons = {"GAZE": "toggle_move", "MOVE": "left_click", "LEFT": "middle_click",
               "RIGHT": "escape", "SCROLL": "none"}
    rig = Rig()
    rig.mouse.configure(MouseSettings(), buttons, auto_arm=False)
    rig.armed()
    toggle_on(rig, GAZE)  # The top button now toggles movement.
    assert rig.mouse.snapshot()["moving"] and rig.keys.taps == []
    rig.run(40, rate=(60, 0, 0))
    assert rig.sink.x > 520

    rig.sink.events.clear()
    rig.run(4, buttons=MOVE)  # Thumb is now the left button ...
    rig.run(4)
    assert rig.sink.events == [("down", "left", 1), ("up", "left", 1)]
    assert rig.mouse.snapshot()["moving"]  # ... and no longer toggles movement.

    rig.sink.events.clear()
    rig.run(4, buttons=LEFT)  # Index is a held middle button: it drags too.
    rig.run(10, buttons=LEFT, rate=(60, 0, 0))
    rig.run(4)
    assert rig.sink.events[0] == ("down", "middle", 1) and rig.sink.events[-1] == ("up", "middle", 1)
    assert any(event[0] == "move" and event[3] == "middle" for event in rig.sink.events)

    rig.run(4, buttons=RIGHT)  # Middle finger: Escape on press.
    rig.run(4)
    assert rig.keys.taps == ["escape"]

    rig.sink.events.clear()
    rig.run(40, buttons=SCROLL, rate=(0, 60, 0))  # Ring does nothing: the pointer keeps moving.
    rig.run(4)
    assert kinds(rig, "move") and not kinds(rig, "scroll") and not kinds(rig, "down")


def test_back_action_and_arming_still_needs_released_physical_buttons():
    rig = Rig()
    rig.mouse.configure(MouseSettings(), {"SCROLL": "back", "GAZE": "none"}, auto_arm=False)
    rig.run(3, buttons=GAZE)  # A button set to Nothing still blocks arming while held.
    with pytest.raises(MouseControlError, match="Release"):
        rig.mouse.arm()
    rig.armed()
    rig.run(4, buttons=SCROLL)
    rig.run(4)
    assert rig.sink.events == [("down", "back", 1), ("up", "back", 1)]
    rig.run(200, buttons=GAZE)
    rig.run(4)
    assert rig.keys.taps == []  # Top set to Nothing: no Escape, no Back.


def test_pointer_and_scroll_speed():
    def travel(speed):
        rig = Rig(MouseSettings(gain_slow=6.0 * speed, gain_fast=22.0 * speed)).armed()
        toggle_on(rig)
        rig.run(40, rate=(40, 0, 0))
        return rig.sink.x - 500

    assert travel(2.0) > travel(1.0) * 1.8

    def scrolled(scale):
        rig = Rig(MouseSettings(scroll_scale=scale)).armed()
        rig.run(40, buttons=SCROLL, rate=(0, -40, 0))
        return scroll_total(rig)

    assert scrolled(2.0) == pytest.approx(scrolled(1.0) * 2, abs=2)


def test_acceleration_can_be_turned_off():
    def fast_over_slow(acceleration):
        def travel(rate, frames):
            rig = Rig(MouseSettings(acceleration=acceleration)).armed()
            toggle_on(rig)
            rig.run(frames, rate=(rate, 0, 0))
            return rig.sink.x - 500

        return travel(160, 10) / travel(20, 80)  # The same 8 degrees, fast and slow.

    assert fast_over_slow(1.0) > 2.5
    assert fast_over_slow(0.0) == pytest.approx(1.0, abs=0.05)


def test_changing_axes_while_armed_applies_at_once():
    rig = Rig().armed()
    toggle_on(rig)
    rig.mouse.configure(MouseSettings(axis_x="-x", axis_y="+z", axis_yaw="off"), {}, auto_arm=False)
    assert rig.mouse.snapshot()["moving"]
    rig.run(40, rate=(60, 0, 0))  # Roll right now moves left.
    assert rig.sink.x < 480 and rig.sink.y == 400
    rig.run(40, rate=(0, 0, 60))  # Twist now moves vertically.
    assert rig.sink.y > 420


def test_auto_arm_arms_once_per_connection():
    rig = Rig()
    rig.mouse.configure(MouseSettings(), {}, auto_arm=True)
    rig.mouse.check_auto_arm()
    assert not rig.mouse.snapshot()["armed"]  # No controller yet.
    rig.run(3, imu_ready=False)
    rig.mouse.check_auto_arm()
    assert not rig.mouse.snapshot()["armed"]  # Still calibrating.
    rig.run(3, buttons=LEFT)
    rig.mouse.check_auto_arm()
    assert not rig.mouse.snapshot()["armed"]  # A button is held.
    rig.run(3)
    rig.mouse.check_auto_arm()
    snapshot = rig.mouse.snapshot()
    assert snapshot["armed"] and not snapshot["moving"] and "automatically" in snapshot["reason"]

    rig.mouse.disarm("Disarmed from the page")
    rig.run(3)
    rig.mouse.check_auto_arm()
    assert not rig.mouse.snapshot()["armed"]  # A manual disarm sticks while connected.

    rig.now += 0.5  # Unplugged ...
    rig.mouse.check_link()
    rig.mouse.check_auto_arm()
    rig.run(3)  # ... and plugged back in.
    rig.mouse.check_auto_arm()
    assert rig.mouse.snapshot()["armed"]


def test_auto_arm_off_never_arms():
    rig = Rig()
    rig.run(3)
    rig.mouse.check_auto_arm()
    assert not rig.mouse.snapshot()["armed"]
    rig.mouse.configure(MouseSettings(), {}, auto_arm=True)  # Turning it on arms when ready.
    rig.mouse.check_auto_arm()
    assert rig.mouse.snapshot()["armed"]


def test_each_axis_has_its_own_speed():
    def travel(**gains):
        rig = Rig(MouseSettings(follow_gravity=False, **gains)).armed()
        toggle_on(rig)
        rig.run(40, rate=(40, 40, 0))  # Roll right and pitch down together.
        return rig.sink.x - 500, rig.sink.y - 400

    even = travel()
    fast_x = travel(axis_gain_x=2.0)
    assert even[0] == pytest.approx(even[1], abs=2)
    assert fast_x[0] > fast_x[1] * 1.8  # Same rotation, X twice as fast as Y.
    twist = Rig(MouseSettings(axis_gain_z=3.0)).armed()
    toggle_on(twist)
    twist.run(40, rate=(0, 0, 20))  # Twist only (Z): three times faster.
    plain = Rig().armed()
    toggle_on(plain)
    plain.run(40, rate=(0, 0, 20))
    assert 500 - twist.sink.x > (500 - plain.sink.x) * 2.5


def pointer_travel(rate, frames=40, settings=None):
    rig = Rig(settings).armed()
    toggle_on(rig)
    rig.run(frames, rate=rate)
    return rig.sink.x - 500, rig.sink.y - 400


RAW = MouseSettings(scroll_smoothing_s=0)  # No scroll smoothing: exact per-frame comparisons.


def test_ring_scrolls_exactly_as_the_pointer_would_move():
    up = pointer_travel((0, -40, 0))[1]  # Turning up moves the pointer up this far ...
    rig = Rig(RAW).armed()  # (movement can be off: the ring scrolls either way)
    rig.run(40, buttons=SCROLL, rate=(0, -40, 0))  # ... and scrolls up the same distance.
    assert up < -20 and scroll_total(rig) == pytest.approx(-up, abs=1)
    assert not kinds(rig, "move")  # The pointer stays still.
    total = scroll_total(rig)
    rig.run(100, buttons=SCROLL)  # Holding still: no more scrolling (no speed, no steps).
    assert scroll_total(rig) == total
    rig.run(80, buttons=SCROLL, rate=(0, 40, 0))  # Turning down scrolls down, twice as far.
    assert scroll_total(rig) == pytest.approx(total - 2 * total, abs=2)
    rig.run(4)
    assert not kinds(rig, "down")  # Releasing after scrolling is not a middle-click.


def test_fast_turns_scroll_further_like_the_pointer():
    def scrolled(rate, frames):
        rig = Rig(RAW).armed()
        rig.run(frames, buttons=SCROLL, rate=(0, rate, 0))
        return -scroll_total(rig)

    assert scrolled(160, 10) > scrolled(20, 80) * 2.5  # The same 8 degrees, with acceleration.
    flat = MouseSettings(acceleration=0.0)
    assert pointer_travel((0, 160, 0), 10, flat)[1] == pytest.approx(pointer_travel((0, 20, 0), 80, flat)[1], abs=2)


def test_roll_scrolls_sideways_in_the_pointer_direction_and_both_axes_work_together():
    right = pointer_travel((40, 0, 0))[0]
    rig = Rig(RAW).armed()
    rig.run(40, buttons=SCROLL, rate=(40, 0, 0))  # Roll right: scrolls right (negative wheel).
    assert right > 20 and scroll_total(rig, 2) == pytest.approx(-right, abs=1) and scroll_total(rig) == 0
    both = Rig().armed()
    both.run(40, buttons=SCROLL, rate=(40, -40, 0))
    assert scroll_total(both, 2) < 0 and scroll_total(both) > 0  # Diagonal, like the pointer.


def test_the_scroll_axes_can_be_chosen_including_a_twist():
    rig = Rig(MouseSettings(scroll_axis_y="-z", scroll_axis_x="off", scroll_smoothing_s=0, follow_gravity=False)).armed()
    rig.run(40, buttons=SCROLL, rate=(0, 0, 40))  # Reversed twist: turning +Z scrolls up.
    up = scroll_total(rig)
    assert up > 20
    rig.run(40, buttons=SCROLL, rate=(40, 40, 0))  # Pitch and roll no longer scroll.
    assert scroll_total(rig) == up and scroll_total(rig, 2) == 0


def test_scroll_axes_are_separate_from_the_pointer_axes():
    rig = Rig(MouseSettings(axis_y="+z", scroll_axis_y="+y")).armed()
    toggle_on(rig)
    rig.run(20, rate=(0, 60, 0))  # Pitch does not move the pointer (pointer up/down is Z) ...
    assert rig.sink.y == 400
    rig.run(20, buttons=SCROLL, rate=(0, 60, 0))  # ... but scrolls down.
    assert scroll_total(rig) < -20


def test_scroll_smoothing_spreads_the_motion_but_keeps_the_distance():
    raw = Rig(RAW).armed()
    smooth = Rig().armed()  # Default smoothing (80 ms).
    for rig in (raw, smooth):
        for step in range(40):  # Jittery turn: alternating fast and slow frames.
            rig.frame(buttons=SCROLL, rate=(0, -80 if step % 2 else 0, 0))
    biggest = {id(rig): max(event[1] for event in kinds(rig, "scroll")) for rig in (raw, smooth)}
    assert biggest[id(smooth)] < biggest[id(raw)]  # Smaller, more even events ...
    smooth.run(100, buttons=SCROLL)  # ... and once it settles, the same total distance.
    assert scroll_total(smooth) == pytest.approx(scroll_total(raw), abs=2)


def test_a_pause_button_freezes_the_pointer_only_while_held():
    rig = Rig()
    rig.mouse.configure(MouseSettings(), {"SCROLL": "pause_move", "GAZE": "scroll"}, auto_arm=False)
    rig.armed()
    toggle_on(rig)
    rig.run(20, rate=(60, 0, 0))
    x = rig.sink.x
    assert x > 500
    rig.run(40, buttons=SCROLL, rate=(60, 60, 0))  # Ring held: the wrist moves nothing.
    assert rig.sink.x == x and rig.sink.y == 400
    assert rig.mouse.snapshot()["paused"] and rig.mouse.snapshot()["moving"]
    rig.run(20, rate=(60, 0, 0))  # Released: moving again, still toggled on.
    assert rig.sink.x > x and not rig.mouse.snapshot()["paused"]
    rig.run(4, buttons=SCROLL)
    rig.run(4)
    assert not kinds(rig, "down") and not kinds(rig, "scroll")  # No click, no scroll.



# Constant gain (motion proportional to rotation), up / down only, following gravity.
FLAT = MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=True)


def rolled(degrees, settings=FLAT):
    """Armed held normally, then rolled right (movement off, so the roll moves nothing)."""
    rig = Rig(settings).armed()
    rig.run(100, rate=(degrees / 0.5, 0, 0))  # Over 0.5 s.
    rig.run(600)  # Held there: follow gravity takes up how it's held.
    toggle_on(rig)
    return rig


def test_rolled_90_degrees_twist_moves_up_and_down_and_pitch_does_not():
    upright = pointer_travel((0, -40, 0), settings=FLAT)[1]  # Held normally: pitch up moves up.
    rig = rolled(90)
    assert rig.mouse.snapshot()["roll_deg"] == pytest.approx(90, abs=2)
    rig.run(40, rate=(0, -40, 0))  # Pitch is now sideways in the world: no up / down.
    assert abs(rig.sink.y - 400) <= 1 and rig.sink.x == 500
    rig.run(40, rate=(0, 0, 40))  # Twist is now the up / down rotation: 100 %.
    assert rig.sink.y - 400 == pytest.approx(upright, abs=2) and rig.sink.x == 500


def test_rolled_45_degrees_pitch_and_twist_each_count_about_70_percent():
    upright = pointer_travel((0, 40, 0), settings=FLAT)[1]
    pitch = rolled(45)
    pitch.run(40, rate=(0, 40, 0))
    twist = rolled(45)
    twist.run(40, rate=(0, 0, -40))
    assert pitch.sink.y - 400 == pytest.approx(upright * 0.707, abs=2)
    assert twist.sink.y - 400 == pytest.approx(upright * 0.707, abs=2)


def test_follow_gravity_can_be_turned_off():
    rig = rolled(90, MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False))
    rig.run(40, rate=(0, 0, 40))  # Twist: up / down is plain pitch, so nothing.
    assert rig.sink.y == 400
    rig.run(40, rate=(0, 40, 0))  # Pitch still moves up / down, whatever the roll.
    assert rig.sink.y > 420


def test_scrolling_follows_gravity_too():
    rig = rolled(90, MouseSettings(acceleration=0.0, scroll_smoothing_s=0, follow_gravity=True))
    rig.run(40, buttons=SCROLL, rate=(0, 0, 40))  # Rolled: twist scrolls up / down.
    assert abs(scroll_total(rig)) > 20 and scroll_total(rig, 2) == 0


def test_rolled_the_extra_twist_input_takes_pitch_the_opposite_way():
    # Twist also moving left / right (axis_yaw): rolled 90 degrees, pitch is the world turn.
    upright = pointer_travel((0, 0, 40), settings=MouseSettings(acceleration=0.0))[0]  # Twist, held normally.
    rig = rolled(90, MouseSettings(acceleration=0.0, axis_yaw="-z", follow_gravity=True))
    rig.run(40, rate=(0, 40, 0))
    assert abs(rig.sink.x - 500) == pytest.approx(abs(upright), abs=2) and abs(rig.sink.y - 400) <= 1


def test_a_small_roll_while_moving_right_blends_a_little_twist_into_up_and_down():
    rig = Rig(FLAT).armed()
    toggle_on(rig)
    rig.run(50, rate=(120, 0, 0))  # Roll 30 degrees right: moves the pointer right ...
    rig.run(300)  # ... and held there,
    y = rig.sink.y
    rig.run(40, rate=(0, 0, -40))  # ... now twist moves it up / down about half as much.
    upright = pointer_travel((0, 40, 0), settings=FLAT)[1]
    assert rig.sink.y - y == pytest.approx(upright * 0.5, abs=3)


def test_arming_while_lying_on_its_side_does_not_reverse_up_and_down():
    upright = pointer_travel((0, 40, 0), settings=FLAT)[1]
    rig = Rig(FLAT)
    rig.gravity = [0.0, -0.98, -0.05]  # On its side on the desk, Z reading slightly negative.
    rig.armed()
    rig.run(100, rate=(180, 0, 0))  # Picked up: rolled back to upright (Z up).
    rig.run(600)  # Held there: follow gravity takes up how it's held.
    assert rig.mouse.snapshot()["roll_deg"] == pytest.approx(0, abs=3)
    toggle_on(rig)
    rig.run(40, rate=(0, 40, 0))  # Pitch down moves the pointer down, as held normally.
    assert rig.sink.y - 400 == pytest.approx(upright, abs=3)


D = {name: 1 << int(name[1:]) for name in ("D0", "D1", "D2", "D3", "D6", "D7", "D8", "D9", "D10")}


def test_buttons_follow_the_pins_they_are_wired_to():
    # A new grip: thumb toggle on D2, index (left click) on D3, middle on D1, top and ring unwired.
    pins = {"MOVE": "D2", "LEFT": "D3", "RIGHT": "D1", "GAZE": "none", "SCROLL": "none"}
    rig = Rig(MouseSettings(follow_gravity=False, pins=pins))
    rig.run(3, pins=D["D6"])  # An unwired pin held (e.g. a wheel encoder at rest): still arms.
    rig.mouse.arm()
    rig.run(4, pins=D["D6"] | D["D2"])  # Thumb on D2 toggles movement.
    rig.run(4, pins=D["D6"])
    assert rig.mouse.snapshot()["moving"]
    rig.run(4, pins=D["D3"])
    rig.run(4, pins=0)
    rig.run(4, pins=D["D1"])
    rig.run(4, pins=0)
    assert [event for event in rig.sink.events if event[0] in ("down", "up")] == [
        ("down", "left", 1), ("up", "left", 1), ("down", "right", 1), ("up", "right", 1)]
    rig.run(4, pins=D["D10"] | D["D0"] | D["D7"])  # The old grip's pins do nothing now.
    rig.run(4, pins=0)
    assert len([event for event in rig.sink.events if event[0] == "down"]) == 2 and rig.keys.taps == []


def test_buttons_down_shows_the_mapped_buttons():
    rig = Rig(MouseSettings(follow_gravity=False, pins={"LEFT": "D3"})).armed()
    rig.run(4, pins=D["D3"])
    assert rig.mouse.snapshot()["buttons_down"] == ["LEFT"]


def mounted(forward, up, sensor_up, settings=None):
    """A rig whose sensor is mounted rotated: sensor_up is what the accelerometer reads held normally."""
    settings = settings or MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False)
    settings.orient_forward, settings.orient_up = forward, up
    rig = Rig(settings)
    rig.gravity = list(sensor_up)
    rig.mouse.configure(settings, {}, auto_arm=False)
    return rig.armed()


def test_axis_settings_are_raw_sensor_axes_whatever_the_orientation():
    plain = pointer_travel((0, 40, 0), settings=MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False))
    # Sensor turned so its +Y points forward and its -X points up: the axes stay the sensor's own.
    rig = mounted("+y", "-x", (-1, 0, 0))
    toggle_on(rig)
    rig.run(40, rate=(0, 40, 0))  # Turning about the sensor's +Y is still axis_y (+y): down.
    assert rig.sink.y - 400 == pytest.approx(plain[1], abs=2) and rig.sink.x == 500
    assert rig.mouse.snapshot()["rates"] == [0.0, 40.0, 0.0]  # Raw sensor rates for the bars.


def test_follow_gravity_works_with_a_rotated_sensor():
    # Sensor +Y forward (roll), -X up (twist), so left (pitch) = up x forward = -Z.
    settings = MouseSettings(acceleration=0.0, axis_x="+y", axis_y="-z", axis_yaw="off", follow_gravity=True)
    rig = mounted("+y", "-x", (-1, 0, 0), settings)
    assert rig.mouse.roll_deg() == pytest.approx(0, abs=2)  # Held normally: not rolled.
    rig.run(100, rate=(0, 180, 0))  # Roll right 90 degrees (about the sensor's Y).
    rig.run(600)  # Held there: follow gravity takes up how it's held.
    assert rig.mouse.roll_deg() == pytest.approx(90, abs=3)
    toggle_on(rig)
    rig.run(40, rate=(0, 0, -40))  # Pitch (sensor -Z) is sideways in the world now: no up / down.
    assert abs(rig.sink.y - 400) <= 1
    rig.run(40, rate=(-40, 0, 0))  # Twist (sensor -X) is the up / down turn now.
    assert abs(rig.sink.y - 400) > 20


def test_forward_and_up_must_be_different_axes():
    with pytest.raises(ValueError):
        Rig(MouseSettings(orient_forward="+x", orient_up="-x"))


def pitched_up(degrees, settings):
    """Armed held normally, then nose up (movement off, so the pitch moves nothing)."""
    rig = Rig(settings).armed()
    rig.run(100, rate=(0, -degrees / 0.5, 0))  # +Y is nose down; over 0.5 s.
    rig.run(600)  # Held there: follow gravity takes up how it's held.
    toggle_on(rig)
    return rig


def follow(x, y, z):
    return MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity_axes=(x, y, z))


def test_x_follows_gravity_only_when_chosen():
    level = pointer_travel((40, 0, 0), settings=follow(True, True, True))[0]  # Held normally.
    rig = pitched_up(60, follow(False, True, True))  # The default: X is the controller's own roll.
    rig.run(40, rate=(40, 0, 0))
    assert rig.sink.x - 500 == pytest.approx(level, abs=2)
    rig = pitched_up(60, follow(True, True, True))  # Nose up 60°: half the roll is level roll ...
    rig.run(40, rate=(40, 0, 0))
    assert rig.sink.x - 500 == pytest.approx(level * 0.5, abs=2)
    rig = pitched_up(60, follow(True, True, True))  # ... and twist turns about level forward too.
    rig.run(40, rate=(0, 0, -40))
    assert rig.sink.x - 500 == pytest.approx(level * 0.866, abs=2)


def test_each_axis_follows_gravity_on_its_own():
    upright = pointer_travel((0, 0, 40), settings=follow(False, True, True))[1]
    assert upright == 0  # Held normally, twist does not move up / down.
    only_z = rolled(90, follow(False, False, True))  # Y unchecked: up / down is plain pitch,
    only_z.run(40, rate=(0, 0, 40))                   # so a rolled twist does not move it.
    assert only_z.sink.y == 400
    only_y = rolled(90, follow(False, True, False))
    only_y.run(40, rate=(0, 0, 40))  # Y checked: rolled 90°, twist is the up / down turn.
    assert abs(only_y.sink.y - 400) > 20
    off = rolled(90, MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False))
    off.run(40, rate=(0, 0, 40))  # The master switch off: no axis follows gravity.
    assert off.sink.y == 400


SPEED = MouseSettings(scroll_mode="speed", scroll_rate=30.0, scroll_deadzone_deg=2.0, scroll_smoothing_s=0,
                      follow_gravity=False)


def test_speed_mode_keeps_scrolling_at_a_speed_set_by_the_tilt():
    rig = Rig(SPEED).armed()
    rig.run(1, buttons=SCROLL)  # Pressed (where it was pressed is zero tilt).
    rig.run(40, buttons=SCROLL, rate=(0, -50, 0))  # Tilt up 10° over 0.2 s, then hold it there.
    start = scroll_total(rig)
    rig.run(200, buttons=SCROLL)  # 1 s held still: 8° past the dead zone x 30 = 240 px/s, up.
    assert scroll_total(rig) - start == pytest.approx(240, abs=3)
    assert not kinds(rig, "move")  # The pointer stays still.
    rig.run(40, buttons=SCROLL, rate=(0, 50, 0))  # Back to where it was pressed: stops.
    stopped = scroll_total(rig)
    rig.run(100, buttons=SCROLL)
    assert scroll_total(rig) == stopped
    rig.run(40, buttons=SCROLL, rate=(0, 100, 0))  # Down 20°: scrolls down, faster.
    rig.run(200, buttons=SCROLL)
    assert scroll_total(rig) - stopped < -500
    rig.run(4)  # Let go: stops.
    released = scroll_total(rig)
    rig.run(100)
    assert scroll_total(rig) == released


def test_speed_mode_ignores_a_tilt_inside_the_dead_zone():
    rig = Rig(SPEED).armed()
    rig.run(10, buttons=SCROLL, rate=(0, -30, 0))  # 1.5°: inside the 2° dead zone.
    rig.run(200, buttons=SCROLL)
    assert scroll_total(rig) == 0
    rig.run(40, buttons=SCROLL, rate=(0, 0, 0))
    rig.run(4)
    rig.run(4, buttons=SCROLL)  # A new press starts from zero again.
    rig.run(200, buttons=SCROLL)
    assert scroll_total(rig) == 0


def test_speed_mode_acceleration_is_slower_for_small_tilts_and_faster_for_big_ones():
    def speed(tilt, accel):
        rig = Rig(replace(SPEED, scroll_deadzone_deg=0.0, scroll_acceleration=0.5 if accel else 0.0)).armed()
        rig.run(1, buttons=SCROLL)
        rig.run(20, buttons=SCROLL, rate=(0, -tilt / 0.1, 0))  # Tilt up over 0.1 s, then hold.
        start = scroll_total(rig)
        rig.run(200, buttons=SCROLL)  # 1 s.
        return scroll_total(rig) - start
    assert speed(2, True) == pytest.approx(speed(2, False) * 2 / 5, abs=2)    # 2° past: 40 %.
    assert speed(5, True) == pytest.approx(speed(5, False), abs=2)            # 5° past: the same.
    assert speed(10, True) == pytest.approx(speed(10, False) * 2, abs=3)      # 10° past: twice.


def test_speed_mode_has_no_smoothing_lag():
    rig = Rig(replace(SPEED, scroll_smoothing_s=0.3, scroll_deadzone_deg=0.0)).armed()
    rig.run(1, buttons=SCROLL)
    rig.run(20, buttons=SCROLL, rate=(0, -100, 0))  # 10° up.
    start = scroll_total(rig)
    rig.run(40, buttons=SCROLL)  # The very next 0.2 s already runs at full speed: 10 x 30 x 0.2.
    assert scroll_total(rig) - start == pytest.approx(60, abs=2)


def test_speed_mode_tilt_comes_back_to_zero_even_across_a_late_frame(tmp_path):
    rig = Rig(replace(SPEED, scroll_deadzone_deg=0.0)).armed()
    rig.mouse.scroll_log_path = tmp_path / "scroll-log.csv"
    rig.run(1, buttons=SCROLL)
    rig.run(20, buttons=SCROLL, rate=(0, -50, 0))  # 5° up.
    rig.sequence += 15  # The way back arrives in one frame 80 ms late (too late to add up as rate x time).
    rig.angle[1] += 5000
    rig.gravity = rotate(rig.gravity, [0, -math.radians(5), 0])
    rig.frame(buttons=SCROLL)
    rig.run(400, buttons=SCROLL)  # The gravity estimate missed that frame; it settles back.
    stopped = scroll_total(rig)
    rig.run(200, buttons=SCROLL)  # Back where it was pressed: no scrolling either way.
    assert abs(scroll_total(rig) - stopped) <= 1
    rig.run(4)  # Released: the hold is written out for checking.
    lines = (tmp_path / "scroll-log.csv").read_text().splitlines()
    assert lines[0].startswith("hold,t_s,") and len(lines) > 200
    rig.run(1, buttons=SCROLL)
    rig.run(20, buttons=SCROLL, rate=(0, 50, 0))
    rig.run(4)  # A second hold is added after the first.
    lines = (tmp_path / "scroll-log.csv").read_text().splitlines()
    assert lines[1].startswith("1,") and lines[-1].startswith("2,")


def test_speed_mode_tilt_does_not_creep_with_gyro_bias():
    # The gyro reports a leftover 0.3°/s "up" that isn't happening; the accelerometer knows better.
    rig = Rig(replace(SPEED, scroll_deadzone_deg=0.0)).armed()
    rig.run(1, buttons=SCROLL)
    rig.run(20, buttons=SCROLL, rate=(0, -25, 0))  # 2.5° up, really.
    rig.run(200, buttons=SCROLL)  # Settle.
    first = scroll_total(rig)
    rig.run(200, buttons=SCROLL)
    steady = scroll_total(rig) - first  # Px per second at 2.5°.
    for _ in range(2000):  # 10 s of bias: 3° the gyro alone would add.
        rig.angle[1] -= 0.3 * 0.005 * 1000
        rig.frame(buttons=SCROLL)
    before = scroll_total(rig)
    rig.run(200, buttons=SCROLL)
    assert scroll_total(rig) - before == pytest.approx(steady, abs=3)  # Still the same speed.
    rig.run(20, buttons=SCROLL, rate=(0, 25, 0))  # Really back where it was pressed ...
    rig.run(200, buttons=SCROLL)
    stopped = scroll_total(rig)
    rig.run(200, buttons=SCROLL)
    assert abs(scroll_total(rig) - stopped) <= 2  # ... stops.


def test_speed_mode_acceleration_amount_bends_the_curve_more():
    def speed(tilt, amount):
        rig = Rig(replace(SPEED, scroll_deadzone_deg=0.0, scroll_acceleration=amount)).armed()
        rig.run(1, buttons=SCROLL)
        rig.run(20, buttons=SCROLL, rate=(0, -tilt / 0.1, 0))
        start = scroll_total(rig)
        rig.run(200, buttons=SCROLL)
        return scroll_total(rig) - start
    linear = speed(10, 0.0)
    assert speed(10, 1.0) == pytest.approx(linear * 4, abs=4)  # Cubed: (10 / 5)^3 x 5 = 4x linear.
    assert speed(10, 0.25) < speed(10, 0.5) < speed(10, 1.0)
    assert speed(2.5, 1.0) < speed(2.5, 0.5) < speed(2.5, 0.0)


EDGE = MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False, edge_turn=True,
                     edge_angle_x=20.0, edge_rate=40.0)


def test_edge_turning_keeps_moving_past_the_edge_like_a_joystick():
    rig = Rig(EDGE).armed()
    toggle_on(rig)  # The centre is here.
    rig.run(40, rate=(100, 0, 0))  # Roll right 20°: aims as usual, right up to the edge.
    aimed = rig.sink.travel[0]
    rig.run(200)  # Held at the edge: nothing more.
    assert rig.sink.travel[0] == aimed
    rig.run(20, rate=(100, 0, 0))  # 10° past the edge ...
    past = rig.sink.travel[0]
    rig.run(200)  # ... held for 1 s keeps moving right at 10 x 40 = 400 points/s.
    assert rig.sink.travel[0] - past == pytest.approx(400, abs=3)
    assert rig.mouse.snapshot()["edge_deg"][0] == pytest.approx(30, abs=0.5)
    rig.run(40, rate=(-150, 0, 0))  # Back inside: stops.
    inside = rig.sink.travel[0]
    rig.run(200)
    assert rig.sink.travel[0] == inside


def test_edge_turning_works_both_ways_and_recentres_on_pause():
    rig = Rig(replace(EDGE, follow_gravity=False)).armed()
    rig.mouse.configure(rig.mouse.settings, {"SCROLL": "pause_move"}, auto_arm=False)
    toggle_on(rig)
    rig.run(60, rate=(-100, 0, 0))  # 30° left: 10° past.
    start = rig.sink.travel[0]
    rig.run(100)
    assert rig.sink.travel[0] - start == pytest.approx(-200, abs=3)  # 0.5 s left.
    rig.run(4, buttons=SCROLL)  # Pause: frozen, and the centre is set again when let go ...
    held = rig.sink.travel[0]
    rig.run(4)
    rig.run(200)
    assert rig.sink.travel[0] == held  # ... so where it is now (30° left) is the new centre: no turning.


def test_edge_turning_is_off_by_default_and_ignores_up_down_unless_set():
    rig = Rig(MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False)).armed()
    toggle_on(rig)
    rig.run(120, rate=(100, 0, 0))  # 60° right.
    moved = rig.sink.travel[0]
    rig.run(200)
    assert rig.sink.travel[0] == moved
    rig = Rig(EDGE).armed()
    toggle_on(rig)
    rig.run(120, rate=(0, 100, 0))  # 60° down: no up / down edge set.
    moved = rig.sink.travel[1]
    rig.run(200)
    assert rig.sink.travel[1] == moved
    rig = Rig(replace(EDGE, edge_angle_y=20.0)).armed()
    toggle_on(rig)
    rig.run(120, rate=(0, 100, 0))
    moved = rig.sink.travel[1]
    rig.run(200)
    assert rig.sink.travel[1] - moved == pytest.approx(1600, abs=5)  # 40° past x 40 for 1 s.


def test_recording_writes_every_frame_and_what_the_pointer_did(tmp_path):
    rig = Rig(MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False)).armed()
    toggle_on(rig)
    path = tmp_path / "recording.csv"
    rig.mouse.start_recording(path, 0.5)
    assert rig.mouse.snapshot()["recording"] == 0.5
    start = rig.sink.travel[0]
    rig.run(60, rate=(40, 0, 0))
    rig.run(60)
    lines = path.read_text().splitlines()
    assert lines[0].startswith("t_s,device_us,gyro_x") and len(lines) == 101  # 0.5 s of frames.
    assert sum(int(line.split(",")[-2]) for line in lines[1:]) == rig.sink.travel[0] - start
    assert float(lines[1].split(",")[2]) == pytest.approx(40, abs=0.5)
    assert rig.mouse.snapshot()["recorded"] == str(path) and rig.mouse.snapshot()["recording"] is None


def test_a_quick_flick_keeps_the_mapping_it_started_with():
    # A fast flick that rolls right and pitches down together: its own roll must not turn its pitch
    # sideways half way (that bent bottom-right flicks up), so the pitch moves it down all the way.
    down = pointer_travel((0, 300, 0), frames=20, settings=FLAT)[1]  # The pitch alone, upright.
    rig = Rig(FLAT).armed()
    toggle_on(rig)
    rig.run(20, rate=(600, 300, 0))  # 60 degrees of roll and 30 of pitch in 0.1 s.
    assert rig.sink.y - 400 == pytest.approx(down, rel=0.05)
    instant = Rig(replace(FLAT, posture_settle_s=0.0)).armed()
    toggle_on(instant)
    instant.run(20, rate=(600, 300, 0))  # Following the roll at once: much of the pitch goes sideways.
    assert instant.sink.y - 400 < down * 0.8


def test_a_flick_back_after_a_short_pause_undoes_the_flick_out():
    # Down-right with a big roll, a short pause (still moving a little), then the same way back.
    flick = (600, 300, -200)
    for settings, undone in ((FLAT, True), (replace(FLAT, posture_settle_s=0.0), True)):
        rig = Rig(settings).armed()
        toggle_on(rig)
        start = list(rig.sink.travel)
        rig.run(20, rate=flick)
        rig.run(40, rate=(10, -10, 5))  # 0.2 s at the bottom, not quite still.
        rig.run(40, rate=(-10, 10, -5))
        rig.run(20, rate=tuple(-r for r in flick))
        back = [rig.sink.travel[i] - start[i] for i in range(2)]
        assert max(abs(v) for v in back) <= 3, back
    # Following how it's held over a short time instead would have changed the mapping in the pause.


def test_holding_it_a_new_way_is_taken_up_after_settling():
    rig = Rig(FLAT).armed()
    toggle_on(rig)
    rig.run(100, rate=(180, 0, 0))  # Rolled 90 degrees while pointing ...
    rig.run(60)  # ... 0.3 s later: not yet (the mapping it started with).
    y = rig.sink.y
    rig.run(40, rate=(0, 40, 0))
    assert abs(rig.sink.y - y) > 20  # Pitch still moves up / down.
    rig.run(200)  # Held steady for 1 s: taken up.
    y = rig.sink.y
    rig.run(40, rate=(0, 40, 0))
    assert abs(rig.sink.y - y) <= 2  # Pitch is sideways in the world now.


def test_turning_movement_on_starts_from_how_it_is_held():
    rig = Rig(FLAT).armed()  # Movement off.
    rig.run(100, rate=(180, 0, 0))  # Picked up on its side (rolled 90 degrees) ...
    toggle_on(rig)  # ... and movement turned on straight away (no waiting to settle).
    y = rig.sink.y
    rig.run(40, rate=(0, 40, 0))
    assert abs(rig.sink.y - y) <= 2  # Pitch is already sideways in the world.
    rig.run(40, rate=(0, 0, 40))  # Twist moves up / down.
    assert abs(rig.sink.y - y) > 20



def test_straighten_corrects_moving_up_drifting_right():
    import math as m
    drift = (0.12, -1.0, 0)  # Up with a little roll right, like the wrist does: drifts about 7 deg right.
    def up(settings):
        rig = Rig(settings).armed()
        toggle_on(rig)
        start = list(rig.sink.travel)
        rig.run(40, rate=tuple(40 * v for v in drift))
        dx, dy = rig.sink.travel[0] - start[0], rig.sink.travel[1] - start[1]
        return m.degrees(m.atan2(dx, -dy))
    plain = MouseSettings(acceleration=0.0, axis_yaw="off", follow_gravity=False)
    assert up(plain) == pytest.approx(6.8, abs=0.5)
    rig = Rig(plain).armed()
    toggle_on(rig)
    rig.mouse.start_straighten()
    for _ in range(3):  # Measure: up and down a few times.
        rig.run(60, rate=tuple(40 * v for v in drift))  # 12 degrees up ...
        rig.run(60, rate=tuple(-40 * v for v in drift))  # ... and down.
    degrees = rig.mouse.finish_straighten()
    assert degrees == pytest.approx(6.8, abs=0.3)
    assert up(replace(plain, up_skew=m.tan(m.radians(degrees)))) == pytest.approx(0, abs=0.5)
    right = Rig(replace(plain, up_skew=m.tan(m.radians(degrees)))).armed()  # Left / right unchanged.
    toggle_on(right)
    right.run(40, rate=(40, 0, 0))
    assert right.sink.travel[1] == 0 and right.sink.travel[0] == pointer_travel((40, 0, 0), settings=plain)[0]
    with pytest.raises(ValueError, match="Not measuring"):
        rig.mouse.finish_straighten()
