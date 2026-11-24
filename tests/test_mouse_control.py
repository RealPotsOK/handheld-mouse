import math

import pytest
from fastapi.testclient import TestClient

from gesture_game.app import create_app
from gesture_game.config import Settings
from gesture_game.controller import ControllerFrame, ControllerState, SerialControllerReader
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

    def __init__(self, settings=None, head=None):
        self.now = 10.0
        self.head_value = head
        self.sink = FakeSink()
        self.keys = FakeKeys()
        self.desktop = FakeDesktop()
        self.consoles = []
        self.state = ControllerState(enabled=True, activation_frames=1, clock=lambda: self.now)
        self.mouse = MouseController(
            self.sink,
            self.state,
            head=lambda: self.head_value,
            settings=settings or MouseSettings(head_mode="off"),
            clock=lambda: self.now,
            keys=self.keys,
            desktop=self.desktop,
            open_console=lambda: self.consoles.append(self.now),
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


def test_wrist_moves_the_pointer_only_while_move_is_held():
    rig = Rig().armed()
    rig.run(40, rate=(60, 0, 0))  # Clutch released: wrist motion is ignored.
    assert rig.sink.events == []
    rig.run(20, buttons=MOVE, rate=(1, 0, 0))  # Below the deadzone.
    assert rig.sink.events == []
    rig.run(40, buttons=MOVE, rate=(60, 0, 0))  # Positive X rate is a roll to the right.
    assert rig.sink.x > 520 and rig.sink.y == 400
    x = rig.sink.x
    rig.run(40, buttons=MOVE, rate=(0, 60, 0))  # Positive Y rate is nose down.
    assert rig.sink.y > 420 and rig.sink.x == x
    y = rig.sink.y
    rig.run(40, rate=(0, 60, 0))  # Released again: the pointer stays put.
    assert (rig.sink.x, rig.sink.y) == (x, y)


def stroke(rig, linear_g, buttons=MOVE, push=30, brake=30, rest=60):
    """Push the handle, brake it to a stop, then hold it still."""
    rig.run(push, buttons=buttons, linear_g=linear_g)
    rig.run(brake, buttons=buttons, linear_g=tuple(-value for value in linear_g))
    rig.run(rest, buttons=buttons)


def test_moving_the_handle_left_or_up_moves_the_pointer_the_same_way():
    rig = Rig().armed()
    rig.run(10, buttons=MOVE)
    stroke(rig, (0, 0.4, 0))  # Sensor +Y points left.
    assert rig.sink.x < 470 and rig.sink.y == 400
    lowest = min(event[1] for event in rig.sink.events if event[0] == "move")
    assert rig.sink.x - lowest <= 3  # Braking does not throw the pointer back to the right.

    rig = Rig().armed()
    rig.run(10, buttons=MOVE)
    stroke(rig, (0, 0, 0.4))  # Sensor +Z points up.
    assert rig.sink.y < 370 and rig.sink.x == 500

    rig = Rig().armed()
    stroke(rig, (0, 0.4, 0), buttons=0)  # Without the thumb clutch nothing moves.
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
    rig.run(10, buttons=RIGHT | MOVE, rate=(60, 0, 0))
    assert rig.sink.events[-1][0] == "move" and rig.sink.events[-1][3] == "right"  # Right-drag.
    rig.frame()
    assert rig.sink.events[-1] == ("up", "right", 1)


def kinds(rig, kind):
    return [event for event in rig.sink.events if event[0] == kind]


def test_ring_tilt_sets_a_scroll_speed_that_lasts_while_held_still():
    rig = Rig().armed()
    rig.run(40, buttons=SCROLL | MOVE, rate=(0, -50, 0))  # Tilt nose up 10 degrees, even with MOVE.
    rig.run(100, buttons=SCROLL)  # Hold still: the tilt angle keeps scrolling.
    early = sum(event[1] for event in kinds(rig, "scroll"))
    assert early > 0 and all(event[1] > 0 and event[2] == 0 for event in kinds(rig, "scroll"))
    rig.run(100, buttons=SCROLL)
    assert sum(event[1] for event in kinds(rig, "scroll")) > early * 1.5
    assert not kinds(rig, "move") and not kinds(rig, "down")

    rig.run(40, buttons=SCROLL, rate=(0, 50, 0))  # Back to neutral: stops at once.
    count = len(kinds(rig, "scroll"))
    rig.run(100, buttons=SCROLL)
    assert len(kinds(rig, "scroll")) == count
    rig.run(4)
    assert not kinds(rig, "down")  # Release after scrolling is not a click.


def test_bigger_tilt_scrolls_faster_and_the_dominant_axis_wins():
    def total(pitch_rate, roll_rate=0):
        rig = Rig().armed()
        rig.run(40, buttons=SCROLL, rate=(roll_rate, pitch_rate, 0))
        rig.run(100, buttons=SCROLL)
        scrolls = kinds(rig, "scroll")
        assert all(event[2] == 0 for event in scrolls)  # Locked to vertical: no diagonal creep.
        return -sum(event[1] for event in scrolls)

    assert total(60) > total(30) * 2 > 0  # Nose down scrolls down.
    assert total(60, roll_rate=20) > 0


def test_ring_tilt_within_the_dead_zone_does_nothing():
    rig = Rig().armed()
    rig.run(40, buttons=SCROLL, rate=(0, 15, 0))  # 3 degrees.
    rig.run(200, buttons=SCROLL)
    assert not kinds(rig, "scroll")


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
    assert rig.mouse.snapshot()["cue"]["kind"] == "back"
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


def test_holding_ring_and_top_opens_the_console_and_stays_armed():
    for first in (SCROLL, GAZE):
        rig = Rig().armed()
        rig.run(10, buttons=first)
        rig.run(150, buttons=GAZE | SCROLL)  # 0.75 s: not yet, but the cue shows.
        assert rig.consoles == [] and rig.mouse.snapshot()["cue"]["kind"] == "console"
        rig.run(400, buttons=GAZE | SCROLL)
        rig.run(4, buttons=first)
        rig.run(200)
        assert len(rig.consoles) == 1
        assert rig.mouse.snapshot()["state"] == "ARMED" and rig.mouse.snapshot()["console_opens"] == 1
        assert rig.keys.taps == [] and rig.sink.events == []  # No Escape, Back, click or scroll.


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


def test_the_top_button_alone_never_moves_the_pointer():
    rig = Rig(MouseSettings(head_mode="clutch"), head=(0.0, 0.0)).armed()
    rig.run(20)
    for step in range(80):  # Hold the top button while looking at the right edge.
        rig.head_value = (22.0 + (step % 2) * 0.01, 0.0)
        rig.frame(buttons=GAZE)
    assert not any(event[0] == "move" for event in rig.sink.events)
    assert rig.mouse.snapshot()["gaze_jumps"] == 0


def test_thumb_jumps_to_gaze_first_then_only_the_wrist_moves():
    rig = Rig(MouseSettings(head_mode="clutch"), head=(0.0, 0.0)).armed()
    look(rig, (22.0, 0.0), frames=20, buttons=0)  # Looking right, nothing held: no motion.
    assert not any(event[0] == "move" for event in rig.sink.events)

    # Press the thumb and roll left at once: the first 0.2 s follows the gaze, not the wrist.
    for step in range(38):
        rig.head_value = (22.0 + (step % 2) * 0.01, 0.0)
        rig.frame(buttons=MOVE, rate=(-60, 0, 0))
        assert rig.mouse.snapshot()["aiming"]
    assert rig.sink.x > 900 and rig.mouse.snapshot()["gaze_jumps"] == 1

    # After 0.2 s: the gaze is ignored (look far left) and the wrist moves the pointer down.
    rig.run(4, buttons=MOVE)
    assert not rig.mouse.snapshot()["aiming"]
    x = rig.sink.x
    for step in range(40):
        rig.head_value = (-22.0 + (step % 2) * 0.01, 0.0)
        rig.frame(buttons=MOVE, rate=(0, 60, 0))
    assert rig.sink.x == x and rig.sink.y > 420

    # Release and press again: it jumps to the new gaze spot (far from the pointer).
    look(rig, (-22.0, 0.0), frames=2, buttons=0)
    look(rig, (-22.0, 0.0), frames=38, buttons=MOVE)
    assert rig.sink.x < 100 and rig.mouse.snapshot()["gaze_jumps"] == 2


def test_api_arm_requires_local_request_and_reports_disabled_sink():
    reader = SerialControllerReader(ControllerState(enabled=False), discover=list)
    app = create_app(Settings(), start_pipeline=False, controller_reader=reader)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        snapshot = client.get("/api/mouse").json()
        assert snapshot["available"] is False
        assert client.post("/api/mouse/arm").status_code == 409
        assert client.post("/api/mouse/disarm").json()["state"] == "DISARMED"
    with TestClient(app, base_url="http://example.com") as client:
        assert client.post("/api/mouse/arm").status_code == 403


# The user's layout: MacBook main display with two external monitors above it.
MAIN = (0.0, 0.0, 1512.0, 982.0)
UPPER_LEFT = (-1768.0, -1080.0, 1920.0, 1080.0)
UPPER_RIGHT = (152.0, -1080.0, 1920.0, 1080.0)


class MultiDisplaySink(FakeSink):
    def __init__(self):
        super().__init__()
        self.x, self.y = 756.0, 491.0

    def displays(self):
        return [MAIN, UPPER_LEFT, UPPER_RIGHT]

    def main_display(self):
        return MAIN


def look(rig, pose, frames=80, buttons=MOVE):
    """Look at ``pose``; with the thumb, release it first so the press aims afresh."""
    if buttons & MOVE:
        rig.head_value = pose
        rig.frame()
    for step in range(frames):
        rig.head_value = (pose[0] + (step % 2) * 0.01, *pose[1:])
        rig.frame(buttons=buttons)


def multi_rig(tmp_path):
    rig = Rig(MouseSettings(head_mode="clutch"), head=(0.0, 0.0))
    rig.sink = MultiDisplaySink()
    rig.mouse = MouseController(
        rig.sink,
        rig.state,
        head=lambda: rig.head_value,
        settings=MouseSettings(head_mode="clutch"),
        clock=lambda: rig.now,
        gaze_path=tmp_path / "gaze-calibration.json",
    )
    return rig.armed()


def test_uncalibrated_head_reaches_external_displays_by_extending_the_main_map(tmp_path):
    rig = multi_rig(tmp_path)
    look(rig, (0.0, 0.0), buttons=0)
    look(rig, (0.0, -35.0))  # Look well above the MacBook.
    assert rig.mouse.snapshot()["gaze_jumps"] == 1
    assert rig.sink.y < 0  # The pointer is on an external display now.


def test_saved_gaze_model_is_used_after_arming(tmp_path):
    from gesture_game.gaze import GazeModel

    # Synthetic user: screen point = 40 pt/deg of head turn + 3000 pt per unit of eye offset.
    def point(yaw, pitch, ex, ey):
        return (756 + 40 * yaw + 3000 * ex, 491 + 50 * pitch + 3000 * ey)

    samples = []
    for yaw, pitch, ex, ey in [
        (0, 0, 0, 0), (-25, -15, 0.02, -0.03), (15, -15, -0.03, 0.02), (-5, 8, 0.04, 0.03),
        (8, 5, -0.05, -0.01), (-30, -20, -0.01, 0.04), (20, -22, 0.05, -0.04), (3, -3, -0.04, 0.01),
    ]:
        samples.append(((yaw, pitch, ex, ey), point(yaw, pitch, ex, ey)))
    GazeModel.fit(samples, displays=3).save(
        tmp_path / "gaze-calibration.json", [MAIN, UPPER_LEFT, UPPER_RIGHT]
    )

    rig = Rig(MouseSettings(head_mode="clutch"), head=(0.0, 0.0, 0.0, 0.0))
    rig.sink = MultiDisplaySink()
    rig.mouse = MouseController(
        rig.sink, rig.state, head=lambda: rig.head_value, settings=MouseSettings(head_mode="clutch"),
        clock=lambda: rig.now, gaze_path=tmp_path / "gaze-calibration.json",
    )
    rig.armed()
    assert rig.mouse.snapshot()["gaze_uses_eyes"] is True
    look(rig, (0.0, 0.0, 0.0, 0.0), buttons=0)
    look(rig, (-25.0, -15.0, -0.05, -0.03))  # Gaze up and to the left, on an external monitor.
    expected = point(-25.0, -15.0, -0.05, -0.03)
    assert rig.mouse.snapshot()["gaze_jumps"] == 1
    assert rig.sink.x == pytest.approx(expected[0], abs=40)
    assert rig.sink.y == pytest.approx(expected[1], abs=40)
    assert rig.sink.y < 0



def test_a_thumb_press_while_looking_near_the_pointer_only_nudges():
    rig = Rig(MouseSettings(head_mode="clutch"), head=(0.0, 0.0)).armed()
    look(rig, (22.0, 0.0), frames=40, buttons=MOVE)  # Jump to the right edge, then park.
    look(rig, (22.0, 0.0), frames=4, buttons=0)
    x = rig.sink.x
    assert x > 900 and rig.mouse.snapshot()["gaze_jumps"] == 1
    for step in range(40):  # Look at the parked pointer, press, and roll left at once.
        rig.head_value = (22.0 + (step % 2) * 0.01, 0.0)
        rig.frame(buttons=MOVE, rate=(-30, 0, 0))
    assert rig.mouse.snapshot()["gaze_jumps"] == 1 and rig.sink.x < x  # The wrist moved it.


def test_dragging_never_jumps_to_gaze():
    rig = Rig(MouseSettings(head_mode="clutch"), head=(0.0, 0.0)).armed()
    rig.run(4, buttons=LEFT)
    for step in range(40):  # Looking far left while dragging.
        rig.head_value = (-22.0 + (step % 2) * 0.01, 0.0)
        rig.frame(buttons=LEFT | MOVE)
    assert rig.mouse.snapshot()["gaze_jumps"] == 0 and rig.sink.x > 400
