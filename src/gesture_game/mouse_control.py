"""Handheld controller mouse for the operating system pointer (wrist rotation only).

  MOVE   (side thumb)     press to turn pointer movement on, press again to turn it off.
                          While it is on, rolling / pitching (and twisting) the wrist moves the
                          pointer. Moving the whole handle (linear acceleration) is ignored.
  GAZE   (top thumb)      tap: Escape. Hold 0.7–2.5 s and release: Back (one step).
  LEFT   (index finger)   left button (hold to drag, press twice quickly to double-click). In a
                          context menu stepped through with the ring, a press on the menu is Enter;
                          a press off the menu is a normal click, which closes it.
  RIGHT  (middle finger)  right button (hold to right-drag)
  SCROLL (ring finger)    quick still tap: middle-click. Hold and rotate: the page scrolls exactly
                          as the pointer would move (turn up, it scrolls up; stop, it stops), or
                          steps through an open context menu; the pointer stays still meanwhile.

Arm it from the local web page (app.py), or let it arm itself each time the controller connects.
Movement is always off right after arming, so the pointer never moves until you press MOVE.

The table above is the default. Each physical button can be given another action (see ROLES), which
is done by translating physical buttons into these logical ones before anything else runs.
"""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from .accessibility import DesktopProbe, NoDesktopProbe
from .button_gestures import ButtonGestures, GestureTiming
from .controller import LEGACY_PINS, PIN_NAMES, ControllerFrame, ControllerState, pin_bit
from .keys import KeyboardControlError
from .mouse_output import MouseButton, MouseOutputError, MouseSink, Rect

GAZE, MOVE, LEFT, RIGHT, SCROLL = 0x01, 0x02, 0x04, 0x08, 0x10
_AXES = {"x": 0, "y": 1, "z": 2}
# Physical buttons, by the name of their bit in the controller frame.
BUTTON_BITS = {"GAZE": GAZE, "MOVE": MOVE, "LEFT": LEFT, "RIGHT": RIGHT, "SCROLL": SCROLL}
# Actions that drive one of the logical buttons above (with all their timing rules).
ROLE_BITS = {
    "toggle_move": MOVE,
    "left_click": LEFT,
    "right_click": RIGHT,
    "scroll": SCROLL,
    "escape_back": GAZE,
}
# Every action a button can have: the logical ones plus simple one-shot actions.
ROLES = (*ROLE_BITS, "pause_move", "middle_click", "escape", "back", "none")
BUTTON_NAMES = {"GAZE": "top", "MOVE": "thumb", "LEFT": "index", "RIGHT": "middle", "SCROLL": "ring"}
# Which XIAO pin each button is wired to (the original five-button grip); "none" = not wired.
DEFAULT_PINS = dict(zip(("GAZE", "MOVE", "LEFT", "RIGHT", "SCROLL"), LEGACY_PINS, strict=True))
DEFAULT_BUTTONS = {
    "GAZE": "escape_back",
    "MOVE": "toggle_move",
    "LEFT": "left_click",
    "RIGHT": "right_click",
    "SCROLL": "scroll",
}


class MouseControlError(RuntimeError):
    """Mouse control cannot be armed or changed right now."""


def parse_axis(spec: str) -> tuple[int, float]:
    """'-z' -> (2, -1.0). Sensor axis with a sign for screen-positive motion."""
    text = spec.strip().lower()
    sign = -1.0 if text.startswith("-") else 1.0
    axis = text.lstrip("+-")
    if axis not in _AXES:
        raise ValueError(f"axis must be one of x, y, z with an optional sign, not {spec!r}")
    return _AXES[axis], sign


@dataclass
class MouseSettings:
    axis_x: str = "+x"            # Wrist roll (right side down) moves the pointer right.
    axis_y: str = "+y"            # Wrist pitch (nose down) moves the pointer down.
    axis_yaw: str = "-z"          # Twisting the handle left (yaw) also moves the pointer left; "off" to ignore.
    deadzone_dps: float = 0.0     # No dead zone: every bit of wrist rotation moves the pointer.
    axis_gain_x: float = 1.0      # Per sensor axis speed: multiplies rotation about X, Y, Z ...
    axis_gain_y: float = 1.0      # ... before it is turned into pointer motion.
    axis_gain_z: float = 1.0
    gain_slow: float = 6.0        # Pointer points per degree for slow, careful motion ...
    gain_fast: float = 22.0       # ... and for fast flicks (mouse acceleration).
    fast_dps: float = 150.0       # Speed at which the gain reaches gain_fast.
    gain_flat: float = 12.0       # Points per degree at every speed when acceleration is 0.
    acceleration: float = 1.0     # 1: slow → gain_slow, fast → gain_fast. 0: always gain_flat.
    scroll_axis_y: str = "+y"     # Ring held: rotation that scrolls down (pitch nose-down) ...
    scroll_axis_x: str = "+x"     # ... and right (roll right). "off" disables that direction.
    scroll_scale: float = 1.0     # Ring held: scroll pixels per pointer point the rotation would move.
    scroll_smoothing_s: float = 0.08  # Scroll motion is averaged over about this long (0: off).
    scroll_mode: str = "move"     # "move": scroll as the pointer would move. "speed": the tilt since
                                  # the button went down sets a scroll speed, kept while it is held.
    scroll_rate: float = 30.0     # Speed mode: scroll px/s per degree of tilt past the dead zone ...
    scroll_deadzone_deg: float = 2.0  # ... which is this many degrees (no scrolling within it) ...
    scroll_max: float = 6000.0    # ... up to this many px/s.
    edge_turn: bool = False       # Past an edge angle from where movement was turned on (or the
    edge_angle_x: float = 35.0    # pause button let go), the pointer keeps moving, like a joystick:
    edge_angle_y: float = 0.0     # left / right and up / down edges in degrees (0: that one is off) ...
    edge_rate: float = 40.0       # ... at this many points/s per degree past the edge ...
    edge_acceleration: float = 0.0  # ... bent like scroll_acceleration (0-1) around edge_accel_ref_deg.
    edge_accel_ref_deg: float = 5.0
    scroll_acceleration: float = 0.0   # Speed mode, 0-1: speed grows with the tilt to the power
    scroll_accel_ref_deg: float = 5.0  # 1 + 2 x this (0.5: squared), matching the plain speed this
                                       # far past the dead zone: slower below it, faster above.
    tap_still_deg: float = 2.0    # A ring press that tilts more than this is not a middle-click.
    pins: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PINS))  # Button -> pin.
    orient_forward: str = "+x"    # Sensor axis pointing forward (the roll axis) ...
    orient_up: str = "+z"         # ... and up, when the controller is held normally. Only follow
                                  # gravity uses these: every axis setting is a raw sensor axis.
    follow_gravity: bool = True   # Master switch for follow_gravity_axes (see _world_rate).
    follow_gravity_axes: tuple[bool, bool, bool] = (False, True, True)  # Roll, pitch, twist.
    gravity_tau_s: float = 0.5    # How fast the gravity estimate follows the accelerometer.
    up_skew: float = 0.0          # Straighten up / down: this much of the up / down motion is added
                                  # to left / right (tan of the angle; + leans down to the right, so
                                  # it corrects moving up drifting right).
    posture_settle_s: float = 0.5   # Follow gravity follows how it is held, not the movement: a new
    posture_still_dps: float = 30.0  # way of holding it is taken up only after holding steady (turning
    posture_tau_s: float = 0.1      # slower than this) this long, then over about posture_tau_s.
                                    # posture_settle_s 0: follow every roll at once.
    menu_step_deg: float = 8.0    # In a context menu: tilt this far for one arrow step ...
    menu_rearm_deg: float = 5.0   # ... and come back within this for the next one.
    menu_repeat_delay_s: float = 0.45  # Holding the tilt repeats after this ...
    menu_repeat_s: float = 0.15   # ... every this long.
    menu_timeout_s: float = 5.0   # Menu mode ends after this long without ring input.
    back_s: float = 0.7           # Top held this long, then released: Back.
    back_cancel_s: float = 2.5    # Top held longer than this: nothing.
    ring_tap_s: float = 0.3       # Quick, still ring tap: middle-click.

    def gesture_timing(self) -> GestureTiming:
        return GestureTiming(back_s=self.back_s, back_cancel_s=self.back_cancel_s, ring_tap_s=self.ring_tap_s)


def _cross(a, b) -> list[float]:
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def orientation(forward: str, up: str) -> list[tuple[int, float]]:
    """Controller axes (X forward / roll, Y left / pitch, Z up / twist) as signed sensor axes.

    Left is up x forward, so the controller axes stay right-handed however the sensor is mounted.
    """
    f_index, f_sign = parse_axis(forward)
    u_index, u_sign = parse_axis(up)
    if f_index == u_index:
        raise ValueError("forward and up must be different sensor axes")
    f = [0.0, 0.0, 0.0]
    u = [0.0, 0.0, 0.0]
    f[f_index], u[u_index] = f_sign, u_sign
    left = [u[1] * f[2] - u[2] * f[1], u[2] * f[0] - u[0] * f[2], u[0] * f[1] - u[1] * f[0]]
    l_index = max(range(3), key=lambda axis: abs(left[axis]))
    return [(f_index, f_sign), (l_index, math.copysign(1.0, left[l_index])), (u_index, u_sign)]


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _wrapped_mdeg(after: int, before: int) -> int:
    """Difference of two cumulative i32 millidegree angles from the controller, across wraps."""
    return ((after - before + (1 << 31)) % (1 << 32)) - (1 << 31)


def _union(rects: list[Rect]) -> Rect:
    left = min(rect[0] for rect in rects)
    top = min(rect[1] for rect in rects)
    right = max(rect[0] + rect[2] for rect in rects)
    bottom = max(rect[1] + rect[3] for rect in rects)
    return left, top, right - left, bottom - top


class MouseController:
    def __init__(
        self,
        sink: MouseSink,
        controller: ControllerState,
        settings: MouseSettings | None = None,
        clock: Callable[[], float] = time.monotonic,
        keys: Any = None,
        desktop: DesktopProbe | None = None,
        buttons: dict[str, str] | None = None,
        auto_arm: bool = False,
    ) -> None:
        self.sink = sink
        self._keys = keys  # Anything with tap(key, command=False): Escape, Enter, arrows, Cmd+[.
        self._desktop = desktop or NoDesktopProbe()
        self.controller = controller
        self.settings = settings or MouseSettings()
        self.clock = clock
        self._apply_axes()
        self._apply_wiring()
        self._last_rates: tuple[float, float, float] | None = None
        self._buttons = {**DEFAULT_BUTTONS, **(buttons or {})}
        self.auto_arm = auto_arm
        self._auto_pending = False                    # Controller just connected: auto-arm once.
        self._was_live = False
        self._gestures = ButtonGestures(self.settings.gesture_timing())
        self._ring_angles: tuple[int, int, int] | None = None  # Gyro angles when the ring went down.
        self._gravity: list[float] | None = None      # Up direction in sensor axes (unit vector).
        # Held normally, Z points up (the accelerometer reads +1 g on Z). This is fixed on purpose:
        # taking it from how the controller lay when it armed (often on its side on a desk) could
        # call it upside down and reverse up / down.
        self._upright = 1.0
        self._ring_menu = False                       # This ring hold steps a menu.
        self._menu: dict[str, Any] | None = None      # Context menu navigated with the ring.
        self._menu_candidate: tuple[float, float, float] | None = None  # Last right-click.
        self._swallow_left = False                    # Index press became Enter: skip release.
        self._lock = threading.RLock()
        self._state = "DISARMED"
        self._reason = "Select Arm to control the pointer"
        self._error: str | None = None
        self._moving = False                          # MOVE toggle: wrist moves the pointer.
        self._held: dict[MouseButton, bool] = {"left": False, "right": False, "middle": False}
        self._previous_buttons = 0                    # Logical buttons (after remapping).
        self._previous_physical = 0                   # Physical buttons as the controller sent them.
        self._previous_device_us: int | None = None
        self._remainder = [0.0, 0.0]
        self._scroll_remainder = [0.0, 0.0]           # Fractional scroll pixels (vertical, horizontal).
        self._scroll_velocity = [0.0, 0.0]            # Smoothed scroll speed, px/s.
        self._scroll_tilt = [0.0, 0.0]                # Speed mode: (right, down) degrees since pressed.
        self.scroll_log_path: Path | None = None       # Each scroll hold is written here when released.
        self._scroll_log: list[tuple] = []
        self._scroll_holds = 0                         # Scroll holds logged since the app started.
        self._recording: dict | None = None            # Recording every frame: path, until, rows.
        self._recorded: str | None = None              # The last recording's file.
        self._frame_step = (0, 0)                      # Pointer points this frame moved (recording).
        self._scroll_up0: list[float] | None = None    # Speed mode: which way was up when pressed.
        self._steady_s = 0.0                           # How long it has been held steady (posture).
        self._straighten: list[float] | None = None    # Measuring straighten: sums of h*v, v*v, |v|.
        self._posture: list[float] | None = None       # How it is held (follow gravity); see _update_posture.
        self._edge_ref: tuple | None = None            # Edge turning: (angles, up) at the centre.
        self._edge_angles: tuple[float, float] | None = None  # Edge turning: (right, down) degrees from it.
        self._last_click: tuple[float, float, float, int] | None = None
        self._watchdog: threading.Thread | None = None
        self._stop = threading.Event()
        controller.add_listener(self.on_frame)

    # Lifecycle -----------------------------------------------------------------------------

    def start(self) -> None:
        if self._watchdog is None:
            self._stop.clear()
            self._watchdog = threading.Thread(target=self._watch, name="mouse-watchdog", daemon=True)
            self._watchdog.start()

    def stop(self) -> None:
        self._stop.set()
        if self._watchdog is not None:
            self._watchdog.join(timeout=1)
            self._watchdog = None
        self.disarm("Service stopped", state="STOPPED")

    def _watch(self) -> None:
        while not self._stop.wait(0.05):
            self.check_link()
            self.check_auto_arm()

    def check_link(self) -> None:
        with self._lock:
            if self._state == "ARMED" and self.controller.live_frame() is None:
                self.disarm("Controller signal lost; buttons released")

    def check_auto_arm(self) -> None:
        """Arm once each time the controller connects, as soon as it is calibrated and idle."""
        with self._lock:
            live = self.controller.live_frame() is not None
            if live and not self._was_live:
                self._auto_pending = True
            self._was_live = live
            if not (self.auto_arm and self._auto_pending and live) or self._state == "ARMED":
                return
            try:
                self.arm()
            except MouseControlError:
                return  # Still calibrating, a button is held, or no permission: try again shortly.
            self._auto_pending = False
            self._reason = f"Armed automatically · {self._move_hint()}"

    def configure(self, settings: MouseSettings, buttons: dict[str, str], auto_arm: bool) -> None:
        """Apply new axes, speeds, button actions and auto-arm. Works while armed."""
        with self._lock:
            self._release_all()
            self.settings = settings
            self._apply_axes()
            self._apply_wiring()
            self._buttons = {**DEFAULT_BUTTONS, **buttons}
            if auto_arm and not self.auto_arm:
                self._auto_pending = True  # Turning it on arms now if the controller is ready.
            self.auto_arm = auto_arm
            self._previous_buttons = self._logical(self._previous_physical)
            self._gestures = ButtonGestures(settings.gesture_timing())
            self._cancel_gestures()
            self._reset_motion()

    def _apply_wiring(self) -> None:
        """Pins to buttons, and which sensor axes are forward / left / up (for follow gravity)."""
        self._pin_bits = {
            name: pin_bit(pin) for name, pin in self.settings.pins.items() if pin in PIN_NAMES
        }
        self._orient = orientation(self.settings.orient_forward, self.settings.orient_up)

    def _wired(self, frame: ControllerFrame) -> ControllerFrame:
        """The frame with its buttons read from their pins. Angles and accel stay raw sensor axes."""
        mask = frame.pin_mask
        buttons = 0
        for name, bit in BUTTON_BITS.items():
            if mask & self._pin_bits.get(name, 0):
                buttons |= bit
        return replace(frame, buttons=buttons)

    def _to_controller(self, vector) -> list[float]:
        """Sensor axes -> forward / left / up."""
        return [sign * vector[index] for index, sign in self._orient]

    def _to_sensor(self, vector) -> list[float]:
        """Forward / left / up -> sensor axes."""
        out = [0.0, 0.0, 0.0]
        for value, (index, sign) in zip(vector, self._orient, strict=True):
            out[index] = sign * value
        return out

    def _apply_axes(self) -> None:
        self._axis_x = parse_axis(self.settings.axis_x)
        self._axis_y = parse_axis(self.settings.axis_y)
        self._axis_yaw = None if self.settings.axis_yaw == "off" else parse_axis(self.settings.axis_yaw)
        self._scroll_x = None if self.settings.scroll_axis_x == "off" else parse_axis(self.settings.scroll_axis_x)
        self._scroll_y = None if self.settings.scroll_axis_y == "off" else parse_axis(self.settings.scroll_axis_y)

    def _move_hint(self) -> str:
        names = [BUTTON_NAMES[name] for name, role in self._buttons.items() if role == "toggle_move"]
        if not names:
            return "no button is set to toggle pointer movement"
        return f"press the {' or '.join(names)} button to turn pointer movement on or off"

    def _paused(self, physical: int) -> bool:
        """A button set to "pause_move" is held: the wrist does not move the pointer."""
        return any(
            physical & bit for name, bit in BUTTON_BITS.items() if self._buttons.get(name) == "pause_move"
        )

    def _logical(self, physical: int) -> int:
        """Physical buttons -> the logical buttons their actions drive."""
        mask = 0
        for name, bit in BUTTON_BITS.items():
            if physical & bit:
                mask |= ROLE_BITS.get(self._buttons.get(name, "none"), 0)
        return mask

    # Commands ------------------------------------------------------------------------------

    def arm(self) -> None:
        with self._lock:
            if not self.sink.available:
                raise MouseControlError(self.sink.unavailable_reason or "Mouse output unavailable")
            frame = self.controller.live_frame()
            if frame is None:
                raise MouseControlError("Connect the controller first")
            frame = self._wired(frame)
            if not frame.imu_ready:
                raise MouseControlError("Hold the controller still until the gyro is calibrated")
            if frame.buttons:
                raise MouseControlError("Release all controller buttons before arming")
            self._reset_motion()
            self._moving = False
            self._previous_physical = frame.buttons
            self._previous_buttons = self._logical(frame.buttons)
            self._gestures.reset(self._previous_buttons)
            self._state = "ARMED"
            self._reason = f"Armed · {self._move_hint()}"
            self._error = None

    def disarm(self, reason: str = "Disarmed", state: str = "DISARMED") -> None:
        with self._lock:
            self._auto_pending = False  # Stay disarmed until the controller connects again.
            self._release_all()
            self._state = state
            self._reason = reason
            self._moving = False
            self._cancel_gestures()

    # Frame processing ------------------------------------------------------------------------

    def on_frame(
        self,
        frame: ControllerFrame,
        rates: tuple[float, float, float] | None,
        now: float,
    ) -> None:
        with self._lock:
            frame = self._wired(frame)
            self._last_rates = rates
            self._frame_step = (0, 0)
            previous_us = self._previous_device_us
            self._previous_device_us = frame.device_us
            dt = None
            if previous_us is not None:
                dt = ((frame.device_us - previous_us) % (1 << 32)) / 1e6
                dt = dt if 0 < dt <= 0.05 else None
            self._update_gravity(frame.accel_mg, rates, dt)
            self._update_posture(rates, dt, frame.buttons)
            if self._state != "ARMED":
                self._previous_physical = frame.buttons
                self._previous_buttons = self._logical(frame.buttons)
                self._record(frame, rates, now)
                return
            try:
                self._process(frame, rates, now, previous_us)
            except MouseOutputError as error:
                self._error = str(error)
                self.disarm(f"Mouse output failed: {error}", state="FAULT")
            finally:
                self._record(frame, rates, now)

    def start_straighten(self) -> None:
        """Start measuring how much left / right the wrist adds to moving straight up and down."""
        with self._lock:
            self._straighten = [0.0, 0.0, 0.0]

    def finish_straighten(self) -> float:
        """The straighten angle (degrees, + when moving up drifts right) from the up and down
        movement since start_straighten: the left / right that comes with it, least squares."""
        with self._lock:
            sums, self._straighten = self._straighten, None
        if sums is None:
            raise ValueError("Not measuring: select Measure first.")
        if sums[2] < 60:  # Degrees of up and down in all: a few moves.
            raise ValueError("Not enough up and down movement: with pointer movement on, move straight up and down a few times.")
        return math.degrees(math.atan(-sums[0] / sums[1]))

    def start_recording(self, path: Path, seconds: float) -> None:
        """Record every frame for `seconds` (gyro, accelerometer, gravity estimate, what the pointer
        did), then write it to `path` as CSV, for looking at how a movement comes out."""
        with self._lock:
            self._recording = {"path": path, "until": self.clock() + seconds, "rows": []}

    def _record(self, frame, rates, now: float) -> None:
        recording = self._recording
        if recording is None:
            return
        g = self._gravity or (0.0, 0.0, 0.0)
        r = rates or (0.0, 0.0, 0.0)
        recording["rows"].append(
            f"{now:.4f},{frame.device_us},{r[0]:.2f},{r[1]:.2f},{r[2]:.2f},"
            f"{frame.accel_mg[0]},{frame.accel_mg[1]},{frame.accel_mg[2]},{g[0]:.4f},{g[1]:.4f},{g[2]:.4f},"
            f"{int(self._moving)},{int(self._paused(frame.buttons))},{frame.buttons},{self._frame_step[0]},{self._frame_step[1]}"
        )
        if now < recording["until"]:
            return
        self._recording = None
        header = ("t_s,device_us,gyro_x,gyro_y,gyro_z,accel_x_mg,accel_y_mg,accel_z_mg,up_x,up_y,up_z,"
                  "moving,paused,buttons,points_x,points_y")
        try:
            recording["path"].parent.mkdir(parents=True, exist_ok=True)
            recording["path"].write_text(header + "\n" + "\n".join(recording["rows"]) + "\n", encoding="utf-8")
            self._recorded = str(recording["path"])
        except OSError as error:
            self._recorded = f"Could not write {recording['path']}: {error}"

    def _process(self, frame, rates, now, previous_us) -> None:
        settings = self.settings
        physical = frame.buttons
        buttons = self._logical(physical)
        changed = buttons ^ self._previous_buttons
        self._previous_buttons = buttons
        previous_physical, self._previous_physical = self._previous_physical, physical

        x, y = self.sink.position()
        if changed & SCROLL and buttons & SCROLL:
            self._ring_angles = frame.angle_mdeg
            self._scroll_remainder = [0.0, 0.0]
            self._scroll_velocity = [0.0, 0.0]
            self._scroll_tilt = [0.0, 0.0]
            self._scroll_up0 = None if self._gravity is None else list(self._gravity)
            self._scroll_log = []
            self._ring_menu = self._menu_ready(x, y, now)
        if changed & SCROLL and not buttons & SCROLL and self._scroll_log:
            self._write_scroll_log()
        for command in self._gestures.update(buttons, now):
            self._command(command, x, y)
        if self._menu is not None and now - self._menu["last"] > settings.menu_timeout_s:
            self._menu = None

        if changed & LEFT:
            self._index(bool(buttons & LEFT), x, y, now)
        if changed & RIGHT:
            self._set_button("right", bool(buttons & RIGHT), x, y, now)
            if not buttons & RIGHT:
                self._menu_candidate = (now, x, y)  # A context menu may be open now.
        self._simple_actions(physical, previous_physical, x, y, now)

        if changed & MOVE and buttons & MOVE:
            # Thumb pressed: toggle pointer movement. Releasing the thumb does nothing.
            self._moving = not self._moving
            self._remainder = [0.0, 0.0]
            self._menu = None
            self._menu_candidate = None

        dt = None
        if previous_us is not None:
            dt = ((frame.device_us - previous_us) % (1 << 32)) / 1e6
            dt = dt if 0 < dt <= 0.05 else None

        # SCROLL held: the pointer stays still; the tilt scrolls or steps a menu.
        if buttons & SCROLL:
            self._remainder = [0.0, 0.0]
            if self._gestures.ring_free():
                self._ring_tilt(frame.angle_mdeg, rates, dt, now)
            return

        paused = self._paused(physical)
        if not self._moving or paused:
            self._edge_ref = self._edge_angles = None  # The centre is set again when it resumes.
        if not self._moving or paused or rates is None or not frame.imu_ready or dt is None:
            if not self._moving or paused:
                self._remainder = [0.0, 0.0]
            return

        rates = self._scaled_rates(rates)
        horizontal = self._world_rate(self._axis_x, rates)
        if self._axis_yaw is not None:
            horizontal += self._world_rate(self._axis_yaw, rates)
        vertical = self._world_rate(self._axis_y, rates)
        if self._straighten is not None:  # Measuring: how much left / right comes with up / down.
            self._straighten[0] += horizontal * vertical * dt
            self._straighten[1] += vertical * vertical * dt
            self._straighten[2] += abs(vertical) * dt
        horizontal += self.settings.up_skew * vertical  # Straighten up / down (see up_skew).
        dx, dy = self._wrist_motion(horizontal, vertical, dt)
        edge_x, edge_y = self._edge_turn(frame.angle_mdeg)
        dx += edge_x * dt
        dy += edge_y * dt
        if not (dx or dy):
            return
        self._remainder[0] += dx
        self._remainder[1] += dy
        step_x, step_y = int(self._remainder[0]), int(self._remainder[1])
        if step_x or step_y:
            self._remainder[0] -= step_x
            self._remainder[1] -= step_y
            self._frame_step = (step_x, step_y)
            self._move_to(x + step_x, y + step_y, step_x, step_y)

    # Buttons ---------------------------------------------------------------------------------

    def _command(self, command: str, x: float, y: float) -> None:
        if command == "escape":
            self._menu = None
            self._menu_candidate = None
            self._tap_key("escape")
        elif command == "back":
            if self._desktop.front_app() in ("Safari", "Finder"):
                self._tap_key("[", command=True)  # These ignore the mouse back button.
            else:
                self.sink.button("back", True, x, y, 1)
                self.sink.button("back", False, x, y, 1)
        elif command == "middle_click":
            self.sink.button("middle", True, x, y, 1)
            self.sink.button("middle", False, x, y, 1)
        # "teach" and "console" (ring + top chords) belonged to gaze and the website: ignored.

    def _simple_actions(self, physical: int, previous: int, x: float, y: float, now: float) -> None:
        """Buttons set to middle click (held like a mouse button), Escape or Back (on press)."""
        middle = any(
            physical & bit for name, bit in BUTTON_BITS.items() if self._buttons.get(name) == "middle_click"
        )
        if middle != self._held["middle"]:
            self._set_button("middle", middle, x, y, now)
        pressed = physical & ~previous
        for name, bit in BUTTON_BITS.items():
            if pressed & bit and self._buttons.get(name) in ("escape", "back"):
                self._command(self._buttons[name], x, y)

    def _tap_key(self, key: str, command: bool = False) -> None:
        if self._keys is None:
            return
        try:
            self._keys.tap(key, command)
        except KeyboardControlError as error:
            self._error = str(error)

    def _index(self, down: bool, x: float, y: float, now: float) -> None:
        """Index finger: the left button, except Enter on a menu stepped through with the ring."""
        if not down:
            if self._swallow_left:
                self._swallow_left = False
                return
            self._set_button("left", False, x, y, now)
            return
        menu, self._menu, self._menu_candidate = self._menu, None, None
        if menu is not None and menu["steps"] and self._desktop.menu_near(x, y):
            self._swallow_left = True
            self._tap_key("enter")
            return
        # Off the menu (or no ring steps): a normal click, which closes a menu like a mouse.
        self._set_button("left", True, x, y, now)

    def _menu_ready(self, x: float, y: float, now: float) -> bool:
        """Ring pressed: step a context menu only if one surely is open at the pointer."""
        settings = self.settings
        if self._menu is not None:
            self._menu["last"] = now
            self._menu["held"] = None
            return True
        candidate = self._menu_candidate
        if candidate is None or now - candidate[0] > settings.menu_timeout_s:
            return False
        if math.dist((x, y), candidate[1:]) > 1 or not self._desktop.menu_near(x, y):
            return False
        self._menu = {"steps": 0, "last": now, "held": None, "next": 0.0}
        return True

    # Ring tilt: scroll and menu steps ---------------------------------------------------------

    def _tilt(self, angles: tuple[int, int, int]) -> tuple[float, float] | None:
        """(right, down) tilt in degrees since the ring went down, on the scroll axes.

        Measured by the gyro (the controller's bias-corrected rotation angles), so any axis works,
        including twisting about the one pointing at the floor.
        """
        if self._ring_angles is None:
            return None
        turned = [_wrapped_mdeg(a, b) / 1000 for a, b in zip(angles, self._ring_angles, strict=True)]
        horizontal = self._scroll_x[1] * turned[self._scroll_x[0]] if self._scroll_x else 0.0
        vertical = self._scroll_y[1] * turned[self._scroll_y[0]] if self._scroll_y else 0.0
        return horizontal, vertical

    def _ring_tilt(self, angles: tuple[int, int, int], rates, dt: float | None, now: float) -> None:
        settings = self.settings
        tilt = self._tilt(angles)
        if tilt is None:
            return
        horizontal, vertical = tilt
        if max(abs(horizontal), abs(vertical)) > settings.tap_still_deg:
            self._gestures.mark_ring_active()  # Rotated: the release is not a middle-click.
        if self._ring_menu:
            self._menu_step(horizontal, vertical, now)
            return
        if rates is None or dt is None:
            return
        # A positive wheel value scrolls up / left: turning up scrolls up, turning right scrolls right.
        if settings.scroll_mode == "speed":
            # Like a joystick: how far it has turned since the button went down (following gravity
            # like the pointer) sets a steady speed, which keeps going until it is turned back or let go.
            # The turn comes straight from the controller's own angle counters, not from adding up
            # rate x time here, so a late or dropped frame can't leave it off: back where it was
            # pressed is exactly zero.
            turned = [_wrapped_mdeg(a, b) / 1000 for a, b in zip(angles, self._ring_angles, strict=True)]
            turned = self._drift_free(turned)
            self._scroll_tilt = [
                self._world_rate(self._scroll_x, turned) if self._scroll_x else 0.0,
                self._world_rate(self._scroll_y, turned) if self._scroll_y else 0.0,
            ]
            speed_x, speed_y = (self._tilt_speed(tilt) for tilt in self._scroll_tilt)
            # Straight from the tilt, no smoothing: the tilt is an angle, so it is already smooth,
            # and averaging the speed only made it lag (felt like a dead zone).
            self._scroll_velocity = [-speed_y, -speed_x]  # px/s
        else:
            # Exactly the pointer's motion, on the scroll axes, sent as scrolling instead.
            rates = self._scaled_rates(rates)
            right = self._world_rate(self._scroll_x, rates) if self._scroll_x else 0.0
            down = self._world_rate(self._scroll_y, rates) if self._scroll_y else 0.0
            dx, dy = self._wrist_motion(right, down, dt)
            wanted = (-dy * settings.scroll_scale / dt, -dx * settings.scroll_scale / dt)  # px/s
            # Smooth it: jitter and uneven frames otherwise come out as uneven little jumps. The
            # average keeps the total distance; it only spreads it out over scroll_smoothing_s.
            tau = settings.scroll_smoothing_s
            blend = 1.0 if tau <= 0 else min(1.0, dt / tau)
            self._scroll_velocity = [v + (w - v) * blend for v, w in zip(self._scroll_velocity, wanted, strict=True)]
        self._scroll_remainder[0] += self._scroll_velocity[0] * dt
        self._scroll_remainder[1] += self._scroll_velocity[1] * dt
        steps = [int(value) for value in self._scroll_remainder]
        if any(steps):
            self._scroll_remainder = [r - step for r, step in zip(self._scroll_remainder, steps, strict=True)]
            self.sink.scroll(steps[0], steps[1])
        if self.scroll_log_path is not None and len(self._scroll_log) < 20000:
            self._scroll_log.append((now, dt, *self._scroll_tilt, *self._scroll_velocity, *steps))

    def _edge_turn(self, angles) -> tuple[float, float]:
        """Edge turning: points/s to keep moving while the controller is turned past an edge from
        the centre (where it was when movement went on or the pause button was let go)."""
        settings = self.settings
        if not settings.edge_turn:
            self._edge_ref = self._edge_angles = None
            return 0.0, 0.0
        if self._edge_ref is None:
            self._edge_ref = (tuple(angles), None if self._gravity is None else list(self._gravity))
        ref_angles, ref_up = self._edge_ref
        turned = [_wrapped_mdeg(a, b) / 1000 for a, b in zip(angles, ref_angles, strict=True)]
        turned = self._drift_free(turned, ref_up)
        right = self._world_rate(self._axis_x, turned)
        down = self._world_rate(self._axis_y, turned)
        self._edge_angles = (right, down)
        return (self._edge_speed(right, settings.edge_angle_x), self._edge_speed(down, settings.edge_angle_y))

    def _edge_speed(self, degrees: float, edge: float) -> float:
        settings = self.settings
        past = abs(degrees) - edge
        if edge <= 0 or past <= 0:
            return 0.0
        if settings.edge_acceleration > 0:
            ref = settings.edge_accel_ref_deg
            past = ref * (past / ref) ** (1 + 2 * settings.edge_acceleration)
        return math.copysign(past * settings.edge_rate, degrees)

    def _drift_free(self, turned: list[float], up0: list[float] | None = None) -> list[float]:
        """The turn since the scroll press (degrees, sensor axes) without gyro drift where possible.

        Added up over seconds, the gyro's small leftover bias (about 0.3°/s measured on this grip)
        creeps the tilt, so back where it was pressed still scrolls. Tilting (any turn except about
        straight up) moves which way is up, and the gravity estimate is pinned by the accelerometer,
        so that part of the turn is taken from how far up has moved since the press. Only the turn
        about straight up, which gravity can't see, still comes from the gyro."""
        up0 = self._scroll_up0 if up0 is None else up0
        up = self._gravity
        if up0 is None or up is None:
            return turned
        # Up seen from the controller turns by -turn x up, so now x then = the tilt's rotation vector.
        axis = _cross(up, up0)
        size = math.sqrt(sum(value * value for value in axis))
        angle = math.degrees(math.atan2(size, sum(a * b for a, b in zip(up, up0, strict=True))))
        tilt = [0.0, 0.0, 0.0] if size < 1e-9 else [value / size * angle for value in axis]
        about_up = sum(t * u for t, u in zip(turned, up, strict=True))
        return [t + about_up * u for t, u in zip(tilt, up, strict=True)]

    def _write_scroll_log(self) -> None:
        """Scroll holds, one row per frame, appended (newest last), for checking how scrolling behaves.
        Starts over once the file passes about 2 MB."""
        rows, self._scroll_log = self._scroll_log, []
        self._scroll_holds += 1
        start = rows[0][0]
        path = self.scroll_log_path
        header = "hold,t_s,dt_ms,tilt_right_deg,tilt_down_deg,speed_up_px_s,speed_left_px_s,sent_up_px,sent_left_px\n"
        lines = [
            f"{self._scroll_holds},{now - start:.4f},{(dt or 0) * 1000:.1f},{right:.2f},{down:.2f},"
            f"{up_v:.1f},{left_v:.1f},{up_px},{left_px}"
            for now, dt, right, down, up_v, left_v, up_px, left_px in rows
        ]
        try:
            fresh = self._scroll_holds == 1 or not path.is_file() or path.stat().st_size > 2_000_000
            with path.open("w" if fresh else "a", encoding="utf-8") as file:
                if fresh:
                    file.write(header)
                file.write("\n".join(lines) + "\n")
        except OSError:
            pass  # Only a diagnostic.

    def _tilt_speed(self, degrees: float) -> float:
        """Speed mode: scroll px/s for a tilt, signed; nothing within the dead zone."""
        settings = self.settings
        past = abs(degrees) - settings.scroll_deadzone_deg
        if past <= 0:
            return 0.0
        if settings.scroll_acceleration > 0:  # Slower for small tilts, faster for big ones.
            ref = settings.scroll_accel_ref_deg
            past = ref * (past / ref) ** (1 + 2 * settings.scroll_acceleration)
        return math.copysign(min(settings.scroll_max, past * settings.scroll_rate), degrees)

    def _update_gravity(self, accel_mg, rates, dt: float | None) -> None:
        """Track which way is up in sensor axes: the gyro turns the estimate every frame and the
        accelerometer slowly pulls it back, so moving the hand does not swing it around."""
        accel = [value / 1000 for value in accel_mg]
        norm = math.sqrt(sum(value * value for value in accel))
        if norm < 0.3:
            return
        accel = [value / norm for value in accel]
        if self._gravity is None or dt is None:
            self._gravity = self._gravity or accel
            return
        g = self._gravity
        if rates is not None:
            # A direction fixed in the world, seen from the turning controller, turns by -omega x g.
            wx, wy, wz = (math.radians(rate) for rate in rates)
            g = [g[0] - (wy * g[2] - wz * g[1]) * dt,
                 g[1] - (wz * g[0] - wx * g[2]) * dt,
                 g[2] - (wx * g[1] - wy * g[0]) * dt]
        blend = min(1.0, dt / self.settings.gravity_tau_s)
        g = [old + (new - old) * blend for old, new in zip(g, accel, strict=True)]
        norm = math.sqrt(sum(value * value for value in g)) or 1.0
        self._gravity = [value / norm for value in g]

    def _world_rate(self, axis: tuple[int, float], rates) -> float:
        """Rotation rate (raw sensor axes) for a signed axis setting, following gravity if chosen."""
        index, sign = axis
        settings = self.settings
        if not (settings.follow_gravity and any(settings.follow_gravity_axes)) or self._gravity is None:
            return sign * rates[index]
        return sign * self._followed(rates)[index]

    def _update_posture(self, rates, dt, physical: int = 0) -> None:
        """How the controller is held (up, sensor axes) for follow gravity.

        Taken from the gravity estimate only once the controller has been held steady for
        posture_settle_s. A quick flick that rolls the controller keeps the mapping it started
        with, so its own roll doesn't turn its pitch and twist sideways half way (that bent flicks
        up), and the flick back after a short pause uses that same mapping, so it undoes the way
        out. Holding it a new way (on its side) is taken up once you settle there."""
        g = self._gravity
        if g is None:
            return
        settings = self.settings
        pointing = self._state == "ARMED" and self._moving and not self._paused(physical)
        if self._posture is None or dt is None or settings.posture_settle_s <= 0 or not pointing:
            # Movement off or paused: nothing moves, so follow how it is held at once; turning
            # movement on (or letting go of pause) starts from exactly how it is held then.
            self._posture = list(g)
            self._steady_s = 0.0
            return
        speed = math.sqrt(sum(r * r for r in rates)) if rates is not None else 0.0
        self._steady_s = self._steady_s + dt if speed < settings.posture_still_dps else 0.0
        if self._steady_s < settings.posture_settle_s:
            return
        blend = min(1.0, dt / settings.posture_tau_s) if settings.posture_tau_s > 0 else 1.0
        p = [old + (new - old) * blend for old, new in zip(self._posture, g, strict=True)]
        size = math.sqrt(sum(v * v for v in p)) or 1.0
        self._posture = [v / size for v in p]

    def _followed(self, rates) -> list[float]:
        """Rates (sensor axes) with the chosen roll / pitch / twist following gravity.

        The orientation says which sensor axes are forward (roll), left (pitch) and up (twist).
        A role that follows gravity measures turning about a level, world-fixed direction instead
        of the controller's own axis: roll about forward made level, pitch about left made level,
        twist about straight up. Held normally (level, upright) nothing changes. Rolled 90°, pitch
        and twist swap jobs: pitch then turns sideways in the world and twist turns up / down, so up
        / down stays world up / down. Nose up 90°, roll and twist swap the same way. The result goes
        back to sensor axes, so the axis settings stay raw sensor axes either way.
        """
        own = self._to_controller(rates)
        up = [self._upright * value for value in self._to_controller(self._posture or self._gravity)]
        size = math.hypot(up[1], up[2])
        if size < 0.2:
            return list(rates)  # Pointing straight up or down: level forward is undefined.
        forward = [(1 - up[0] * up[0]) / size, -up[0] * up[1] / size, -up[0] * up[2] / size]
        directions = (forward, _cross(up, forward), up)
        followed = [
            sum(rate * value for rate, value in zip(own, direction, strict=True)) if chosen else own[role]
            for role, (chosen, direction) in enumerate(zip(self.settings.follow_gravity_axes, directions, strict=True))
        ]
        return self._to_sensor(followed)

    def roll_deg(self) -> float | None:
        """How far the controller is rolled from upright, in degrees; + is rolled right."""
        if self._gravity is None:
            return None
        g = self._to_controller(self._gravity)
        if math.hypot(g[1], g[2]) < 0.2:
            return None
        return math.degrees(math.atan2(self._upright * g[1], self._upright * g[2]))

    def _scaled_rates(self, rates) -> list[float]:
        """Gyro rates (deg/s) times the per-axis speed settings."""
        settings = self.settings
        gains = (settings.axis_gain_x, settings.axis_gain_y, settings.axis_gain_z)
        return [rate * gain for rate, gain in zip(rates, gains, strict=True)]

    def _wrist_motion(self, horizontal: float, vertical: float, dt: float) -> tuple[float, float]:
        """Points to move for this frame's rotation (deg/s): the speed and acceleration curve."""
        settings = self.settings
        speed = math.hypot(horizontal, vertical)
        if speed <= settings.deadzone_dps or speed == 0:
            return 0.0, 0.0
        effective = speed - settings.deadzone_dps
        blend = _clamp(effective / settings.fast_dps, 0.0, 1.0)
        acceleration = _clamp(settings.acceleration, 0.0, 1.0)
        slow = settings.gain_flat + (settings.gain_slow - settings.gain_flat) * acceleration
        fast = settings.gain_flat + (settings.gain_fast - settings.gain_flat) * acceleration
        gain = slow + (fast - slow) * blend
        scale = gain * effective / speed * dt
        return horizontal * scale, vertical * scale

    def _tilt_step(
        self, state: dict[str, Any], horizontal: float, vertical: float, now: float,
        step_deg: float, rearm_deg: float, repeat_delay_s: float, repeat_s: float,
    ) -> str | None:
        """One step (up/down/left/right) per tilt, repeating while the tilt is held, else None."""
        sideways = abs(horizontal) > abs(vertical)  # The dominant axis wins: no diagonal steps.
        value = horizontal if sideways else vertical
        direction = ("right" if value > 0 else "left") if sideways else ("down" if value > 0 else "up")
        if abs(value) < rearm_deg:
            state["held"] = None
            return None
        if state["held"] != direction:
            if abs(value) < step_deg:
                return None
            state["held"] = direction
            state["next"] = now + repeat_delay_s
        elif now >= state["next"]:
            state["next"] = now + repeat_s
        else:
            return None
        return direction

    def _menu_step(self, horizontal: float, vertical: float, now: float) -> None:
        """One arrow key per tilt, repeating while the tilt is held."""
        settings, menu = self.settings, self._menu
        if menu is None:
            self._ring_menu = False
            return
        key = self._tilt_step(
            menu, horizontal, vertical, now, settings.menu_step_deg, settings.menu_rearm_deg,
            settings.menu_repeat_delay_s, settings.menu_repeat_s,
        )
        if key is None:
            return
        menu["steps"] += 1
        menu["last"] = now
        self._tap_key(key)

    def _cancel_gestures(self) -> None:
        self._gestures.reset(self._previous_buttons)
        self._menu = None
        self._menu_candidate = None
        self._ring_menu = False
        self._ring_angles = None
        self._swallow_left = False

    # Output ----------------------------------------------------------------------------------

    def _move_to(self, x: float, y: float, dx: float, dy: float) -> None:
        left, top, width, height = _union(self.sink.displays())
        x = _clamp(x, left, left + width - 1)
        y = _clamp(y, top, top + height - 1)
        drag: MouseButton | None = next((name for name, held in self._held.items() if held), None)
        self.sink.move(x, y, dx, dy, drag)

    def _set_button(self, name: MouseButton, down: bool, x: float, y: float, now: float) -> None:
        if self._held[name] == down:
            return
        clicks = 1
        if name == "left" and down:
            last = self._last_click
            if last and now - last[0] < 0.4 and math.dist((x, y), last[1:3]) < 6:
                clicks = min(last[3] + 1, 3)
            self._last_click = (now, x, y, clicks)
        elif name == "left" and self._last_click:
            clicks = self._last_click[3]
        self._held[name] = down
        self.sink.button(name, down, x, y, clicks)

    def _reset_motion(self) -> None:
        self._remainder = [0.0, 0.0]
        self._scroll_remainder = [0.0, 0.0]

    def _release_all(self) -> None:
        for name in list(self._held):
            if self._held[name]:
                self._held[name] = False
                try:
                    x, y = self.sink.position()
                    self.sink.button(name, False, x, y, 1)
                except MouseOutputError as error:
                    self._error = str(error)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            armed = self._state == "ARMED"
            return {
                "state": self._state,
                "armed": armed,
                "moving": armed and self._moving,
                "reason": self._reason,
                "available": self.sink.available,
                "adapter": self.sink.name,
                "unavailable_reason": self.sink.unavailable_reason,
                "last_error": self._error,
                "held": [name for name, held in self._held.items() if held],
                "scrolling": armed and self._gestures.ring_free() and not self._ring_menu,
                "paused": armed and self._paused(self._previous_physical),
                "roll_deg": None if (roll := self.roll_deg()) is None else round(roll),
                "edge_deg": None if self._edge_angles is None else [round(a, 1) for a in self._edge_angles],
                "recording": None if self._recording is None
                else max(0.0, round(self._recording["until"] - self.clock(), 1)),
                "recorded": self._recorded,
                "menu": self._menu is not None,
                "auto_arm": self.auto_arm,
                "buttons_down": [name for name, bit in BUTTON_BITS.items() if self._previous_physical & bit],
                "rates": None if self._last_rates is None else [round(rate, 1) for rate in self._last_rates],
                "buttons": dict(self._buttons),
                "settings": asdict(self.settings),
            }
