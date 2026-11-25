import math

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
        self.events = []

    def position(self):
        return self.x, self.y

    def displays(self):
        return [(0.0, 0.0, 1000.0, 800.0)]

    def main_display(self):
        return (0.0, 0.0, 1000.0, 800.0)

    def move(self, x, y, dx, dy, drag):
        self.x, self.y = x, y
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
            settings=settings or MouseSettings(),
            clock=lambda: self.now,
            keys=self.keys,
            desktop=self.desktop,
        )
        self.sequence = 0
        self.angle = [0.0, 0.0, 0.0]
        self.gravity = [0.0, 0.0, 1.0]  # Sensor frame, in g; turns as the handle rotates.

    def frame(self, buttons=0, rate=(0, 0, 0), imu_ready=True, linear_g=(0, 0, 0)):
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


def test_each_tilt_scrolls_one_step_of_a_set_amount():
    rig = Rig().armed()
    rig.run(20, buttons=SCROLL, rate=(0, -50, 0))  # Tilt nose up 5 degrees: one step up ...
    rig.run(20, buttons=SCROLL)  # ... held still (not long enough to repeat): still one step.
    scrolls = kinds(rig, "scroll")
    assert scroll_total(rig) == 120 and all(event[2] == 0 for event in scrolls)
    assert len(scrolls) > 1  # Sent in slices so it looks smooth.
    rig.run(20, buttons=SCROLL, rate=(0, 50, 0))  # Level back ...
    assert scroll_total(rig) == 120
    rig.run(20, buttons=SCROLL, rate=(0, 50, 0))  # ... and tilt nose down: one step down.
    rig.run(20, buttons=SCROLL)
    assert scroll_total(rig) == 0
    rig.run(4)
    assert not kinds(rig, "move") and not kinds(rig, "down")  # No pointer motion, no click.


def test_holding_the_tilt_repeats_the_step_and_the_dominant_axis_wins():
    rig = Rig().armed()
    rig.run(40, buttons=SCROLL, rate=(20, 60, 0))  # 12 degrees nose down, 4 degrees roll.
    rig.run(200, buttons=SCROLL)  # Held for 1 s: repeats after 0.45 s, then every 0.15 s.
    assert all(event[2] == 0 for event in kinds(rig, "scroll"))
    assert 4 <= -scroll_total(rig) / 120 <= 6.5


def test_the_scroll_tilt_sets_how_far_to_tilt_for_a_step():
    rig = Rig().armed()
    rig.run(20, buttons=SCROLL, rate=(0, 25, 0))  # 2.5 degrees: under the default 3.
    rig.run(200, buttons=SCROLL)
    rig.run(4)
    assert not kinds(rig, "scroll") and not kinds(rig, "down")
    rig.run(20, buttons=SCROLL, rate=(0, 35, 0))  # 3.5 degrees: one step down.
    rig.run(40, buttons=SCROLL)
    assert scroll_total(rig) == -120

    stiff = Rig(MouseSettings(scroll_step_deg=10.0)).armed()
    stiff.run(40, buttons=SCROLL, rate=(0, 35, 0))  # 7 degrees: not enough at 10.
    stiff.run(40, buttons=SCROLL)
    assert not kinds(stiff, "scroll")
    stiff.run(20, buttons=SCROLL, rate=(0, 50, 0))  # 12 degrees.
    stiff.run(40, buttons=SCROLL)
    assert scroll_total(stiff) == -120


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

    def scrolled(amount):
        rig = Rig(MouseSettings(scroll_step_px=amount)).armed()
        rig.run(40, buttons=SCROLL, rate=(0, -50, 0))
        rig.run(40, buttons=SCROLL)
        return scroll_total(rig)

    assert scrolled(300) == 300 and scrolled(40) == 40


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
        rig = Rig(MouseSettings(**gains)).armed()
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


def test_the_scroll_axes_can_be_chosen_including_a_twist():
    rig = Rig(MouseSettings(scroll_axis_y="-z", scroll_axis_x="off")).armed()
    rig.run(20, buttons=SCROLL, rate=(0, 0, 50))  # Twist 5 degrees: reversed Z scrolls up.
    rig.run(20, buttons=SCROLL)
    assert scroll_total(rig) == 120
    rig.run(20, buttons=SCROLL, rate=(0, 0, -50))  # Back ...
    rig.run(20, buttons=SCROLL, rate=(0, 50, 0))  # ... then pitch: no longer scrolls.
    rig.run(20, buttons=SCROLL, rate=(50, 0, 0))  # Roll: left / right scroll is off.
    rig.run(20, buttons=SCROLL)
    assert scroll_total(rig) == 120 and scroll_total(rig, 2) == 0


def test_scroll_axes_are_separate_from_the_pointer_axes():
    rig = Rig(MouseSettings(axis_y="+z", scroll_axis_y="+y")).armed()
    toggle_on(rig)
    rig.run(20, rate=(0, 60, 0))  # Pitch does not move the pointer (pointer up/down is Z) ...
    assert rig.sink.y == 400
    rig.run(20, buttons=SCROLL, rate=(0, 50, 0))  # ... but still scrolls.
    rig.run(20, buttons=SCROLL)
    assert scroll_total(rig) == -120
