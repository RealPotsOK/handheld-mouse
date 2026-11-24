"""Head + handheld controller mouse for the operating system pointer.

The thumb clutch decides when the pointer may move, so it never drifts on its own:

  MOVE   (side thumb)     press: the pointer jumps to where you look (first 0.2 s, gaze only),
                          then, while still held, wrist rotation moves it (gaze is ignored
                          until the button is released and pressed again). A press while
                          looking near the parked pointer, or while index/middle is held
                          (dragging), skips the jump: only the wrist moves it.
  GAZE   (top thumb)      tap: Escape. Hold 0.7–2.5 s and release: Back (one step).
  LEFT   (index finger)   left button (hold to drag, press twice quickly to double-click). In a
                          context menu stepped through with the ring, a press on the menu is Enter;
                          a press off the menu is a normal click, which closes it.
  RIGHT  (middle finger)  right button (hold to right-drag)
  SCROLL (ring finger)    quick still tap: middle-click. Hold and tilt: scroll at a speed set by
                          the tilt angle, or step through an open context menu; the pointer
                          stays still.
  SCROLL held + GAZE double-tap: teach gaze at the pointer (see gaze_learning)
  SCROLL + GAZE held together for 1 s: open the Gesture Control Console
  (button_gestures has the timing rules)

With head_mode "off", MOVE skips the gaze step and the wrist moves the pointer at once.
With the thumb released the pointer stays where it is.

Gaze covers every display. Without calibration the head direction is mapped from the main
display outward. The /calibrate page fits a gaze model (head pose plus iris position) from dots
shown on every display; it is saved for the current display layout and used here when present.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from .accessibility import DesktopProbe, NoDesktopProbe
from .button_gestures import ButtonGestures, GestureTiming
from .controller import ControllerFrame, ControllerState
from .gaze import GazeModel, has_eyes
from .gaze_learning import GazeLearner, median_features
from .hand_motion import HandTranslation
from .head_map import HeadMap, Point, display_center, display_index, snap_to_displays
from .keyboard_output import KeyboardControlError
from .mouse_output import MouseButton, MouseOutputError, MouseSink, Rect

GAZE, MOVE, LEFT, RIGHT, SCROLL = 0x01, 0x02, 0x04, 0x08, 0x10
_AXES = {"x": 0, "y": 1, "z": 2}
# (yaw, pitch) or (yaw, pitch, eye_x, eye_y); eye values may be None.
HeadReader = Callable[[], tuple | None]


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
    translate_x: str = "-y"       # Accelerometer axis for moving the handle sideways (left = left).
    translate_y: str = "-z"       # Accelerometer axis for moving the handle up/down (up = up).
    translate_gain: float = 3000.0  # Pointer points per metre of hand travel; 0 turns translation off.
    deadzone_dps: float = 1.5
    gain_slow: float = 6.0        # Pointer points per degree for slow, careful motion.
    gain_fast: float = 22.0       # Points per degree for fast flicks.
    fast_dps: float = 150.0       # Speed at which the gain reaches gain_fast.
    scroll_dead_deg: float = 4.0  # Ring held: tilt within this of the press angle does nothing.
    scroll_linear: float = 30.0   # Scroll speed (px/s) per degree beyond the dead zone ...
    scroll_quadratic: float = 6.0  # ... plus this per degree squared, so big tilts go fast.
    scroll_max: float = 4000.0    # Scroll speed cap, px/s.
    menu_step_deg: float = 8.0    # In a context menu: tilt this far for one arrow step ...
    menu_rearm_deg: float = 5.0   # ... and come back within this for the next one.
    menu_repeat_delay_s: float = 0.45  # Holding the tilt repeats after this ...
    menu_repeat_s: float = 0.15   # ... every this long.
    menu_timeout_s: float = 5.0   # Menu mode ends after this long without ring input.
    nudge_radius: float = 80.0    # Thumb press while looking this close to the pointer: wrist only.
    nudge_repress_s: float = 0.6  # A re-press this soon after release widens that radius 4x.
    head_mode: Literal["clutch", "off"] = "clutch"
    head_yaw_range: float = 22.0  # Uncalibrated: head yaw (deg) from centre to a main-display edge.
    head_pitch_range: float = 14.0
    gaze_follow_deadband: float = 0.05  # While GAZE is held, re-aim after the gaze moves this far
                                         # (fraction of main-display width), ignoring jitter.
    glide_ms: float = 110.0
    move_aim_s: float = 0.2       # After pressing MOVE, gaze alone places the pointer for this long.
    teach_gap_s: float = 0.45     # Ring held, top double-tap: second release within this long ...
    teach_tap_s: float = 0.35     # ... and each top press shorter than this.
    teach_capture_s: float = 0.6  # Gaze recorded after the double-tap.
    teach_max_spread: float = 3.0  # Degrees of head yaw/pitch wobble allowed while recording.
    back_s: float = 0.7           # Top held this long, then released: Back.
    back_cancel_s: float = 2.5    # Top held longer than this: nothing.
    console_hold_s: float = 1.0   # Ring + top held together: open the console.
    console_cue_s: float = 0.5
    ring_tap_s: float = 0.3       # Quick, still ring tap: middle-click.

    def gesture_timing(self) -> GestureTiming:
        return GestureTiming(
            teach_tap_s=self.teach_tap_s, teach_gap_s=self.teach_gap_s, back_s=self.back_s,
            back_cancel_s=self.back_cancel_s, console_s=self.console_hold_s,
            console_cue_s=self.console_cue_s, ring_tap_s=self.ring_tap_s,
        )


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _angle_about(axis: int, before: list[float], after: list[float]) -> float:
    """Signed angle (degrees) that turns ``before`` into ``after`` about a sensor axis."""
    b, c = (axis + 1) % 3, (axis + 2) % 3
    if math.hypot(before[b], before[c]) < 0.3 or math.hypot(after[b], after[c]) < 0.3:
        return 0.0  # Gravity lies along this axis: turning about it cannot be measured.
    cross = before[b] * after[c] - before[c] * after[b]
    dot = before[b] * after[b] + before[c] * after[c]
    return math.degrees(math.atan2(cross, dot))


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
        head: HeadReader | None = None,
        settings: MouseSettings | None = None,
        clock: Callable[[], float] = time.monotonic,
        gaze_path: Path | None = None,
        learning_path: Path | None = None,
        keys: Any = None,
        desktop: DesktopProbe | None = None,
        open_console: Callable[[], None] | None = None,
    ) -> None:
        self.sink = sink
        self._keys = keys  # Anything with tap(key, command=False): Escape, Enter, arrows, Cmd+[.
        self._desktop = desktop or NoDesktopProbe()
        self._open_console = open_console
        self.gaze_path = gaze_path
        self.controller = controller
        self.head = head or (lambda: None)
        self.settings = settings or MouseSettings()
        self.clock = clock
        self._axis_x = parse_axis(self.settings.axis_x)
        self._axis_y = parse_axis(self.settings.axis_y)
        self._axis_yaw = None if self.settings.axis_yaw == "off" else parse_axis(self.settings.axis_yaw)
        self._translate_x = parse_axis(self.settings.translate_x)
        self._translate_y = parse_axis(self.settings.translate_y)
        self._hand = HandTranslation()
        self._learner = GazeLearner(learning_path, background=True)
        self._fresh_head: tuple | None = None
        self._was_aiming = False
        self._steered_at: float | None = None  # Thumb held: when the wrist last moved the pointer.
        self._gestures = ButtonGestures(self.settings.gesture_timing())
        self._gravity: list[float] | None = None      # Low-passed accelerometer direction.
        self._ring_neutral: list[float] | None = None  # Gravity when the ring went down.
        self._ring_menu = False                       # This ring hold steps a menu.
        self._menu: dict[str, Any] | None = None      # Context menu navigated with the ring.
        self._menu_candidate: tuple[float, float, float] | None = None  # Last right-click.
        self._swallow_left = False                    # Index press became Enter: skip release.
        self._move_released = -math.inf
        self._nudge_from: Point | None = None          # Thumb press that skipped the gaze jump.
        self._console_opens = 0
        self._teach: dict[str, Any] | None = None   # Capture in progress.
        self._teach_result: dict[str, Any] | None = None
        self._last_head: tuple | None = None
        self._lock = threading.RLock()
        self._state = "DISARMED"
        self._reason = "Select Arm to control the pointer"
        self._error: str | None = None
        self._held: dict[MouseButton, bool] = {"left": False, "right": False}
        self._previous_buttons = 0
        self._previous_device_us: int | None = None
        self._remainder = [0.0, 0.0]
        self._scroll_remainder = [0.0, 0.0]
        self._gaze_placed: Point | None = None
        self._move_since = -math.inf
        self._map: HeadMap | GazeModel | None = None
        self._last_eyes = -math.inf
        self._head_raw: tuple[float, float] | None = None
        self._head_target: Point | None = None
        self._glide: tuple[float, tuple[float, float], tuple[float, float]] | None = None
        self._last_click: tuple[float, float, float, int] | None = None
        self._warps = 0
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

    def check_link(self) -> None:
        with self._lock:
            if self._state == "ARMED" and self.controller.live_frame() is None:
                self.disarm("Controller signal lost; buttons released")

    # Commands ------------------------------------------------------------------------------

    def arm(self) -> None:
        with self._lock:
            if not self.sink.available:
                raise MouseControlError(self.sink.unavailable_reason or "Mouse output unavailable")
            frame = self.controller.live_frame()
            if frame is None:
                raise MouseControlError("Connect the USB controller first")
            if not frame.imu_ready:
                raise MouseControlError("Hold the controller still until the gyro is calibrated")
            if frame.buttons:
                raise MouseControlError("Release all controller buttons before arming")
            self._reset_motion()
            self._previous_buttons = frame.buttons
            self._gestures.reset(frame.buttons)
            saved = GazeModel.load(self.gaze_path, self.sink.displays()) if self.gaze_path else None
            refined = self._learner.start(saved, self.sink.displays())
            self._reset_head(refined or saved)
            if saved is None and refined is None:
                self._recenter_locked()
            self._state = "ARMED"
            self._reason = (
                "Armed · press the thumb button to jump to your gaze, keep holding to move with the wrist"
                " · hold ring and double-tap top while looking at the pointer to teach gaze"
                " · hold ring + top for 1 s to open this console"
            )
            if saved is not None:
                kind = "eyes + head" if saved.uses_eyes else "head"
                self._reason += f" · gaze calibrated ({kind}, {saved.calibrated_displays} display(s))"
            if refined is not None:
                self._reason += f" · refined from {len(self._learner.clicks)} clicks"
            self._error = None

    def disarm(self, reason: str = "Disarmed", state: str = "DISARMED") -> None:
        with self._lock:
            self._release_all()
            self._state = state
            self._reason = reason
            self._glide = None
            self._cancel_gestures()

    def recenter(self) -> bool:
        with self._lock:
            return self._recenter_locked()

    def _recenter_locked(self) -> bool:
        """Keep the head map's scale but make the current pose point at the main display centre."""
        head = self.head()
        if head is None:
            return False
        main = self.sink.main_display()
        if self._map is None:
            self._map = HeadMap.default(
                main, head, self.settings.head_yaw_range, self.settings.head_pitch_range
            )
        else:
            self._map = self._map.recentered(head, display_center(main))
        self._head_raw = None
        self._head_target = display_center(main)
        return True

    def set_gaze_model(self, model: GazeModel, keep_learning: bool = False) -> None:
        """A new full calibration replaces anything learned; adding a posture or redoing a screen
        (``keep_learning``) keeps taught points and clicks. Used at once if armed."""
        with self._lock:
            if keep_learning:
                self._learner.rebase(model, self.sink.displays())
            else:
                self._learner.reset(model, self.sink.displays())
            if self._state == "ARMED":
                self._reset_head(model)

    def reset_gaze_learning(self) -> None:
        """Forget click learning and go back to the saved calibration."""
        with self._lock:
            saved = GazeModel.load(self.gaze_path, self.sink.displays()) if self.gaze_path else None
            self._learner.reset(saved, self.sink.displays())
            if self._state == "ARMED" and saved is not None:
                self._reset_head(saved)

    def _reset_head(self, head_map: HeadMap | GazeModel | None) -> None:
        self._map = head_map
        self._head_raw = None
        self._head_target = None
        self._gaze_placed = None

    # Frame processing ------------------------------------------------------------------------

    def on_frame(
        self,
        frame: ControllerFrame,
        rates: tuple[float, float, float] | None,
        now: float,
    ) -> None:
        with self._lock:
            previous_us = self._previous_device_us
            self._previous_device_us = frame.device_us
            if self._state != "ARMED":
                self._previous_buttons = frame.buttons
                return
            try:
                self._process(frame, rates, now, previous_us)
            except MouseOutputError as error:
                self._error = str(error)
                self.disarm(f"Mouse output failed: {error}", state="FAULT")

    def _process(self, frame, rates, now, previous_us) -> None:
        settings = self.settings
        buttons = frame.buttons
        changed = buttons ^ self._previous_buttons
        self._previous_buttons = buttons
        self._update_gravity(frame.accel_mg)

        x, y = self.sink.position()
        refined = self._learner.take_refined()
        if refined is not None:
            self._map = refined
        self._update_head(now)
        if self._fresh_head is not None:
            self._learner.recent_sample(now, self._fresh_head)
        if changed & SCROLL and buttons & SCROLL:
            self._ring_neutral = self._gravity
            self._scroll_remainder = [0.0, 0.0]
            self._ring_menu = self._menu_ready(x, y, now)
        for command in self._gestures.update(buttons, now):
            self._command(command, x, y, now)
        self._advance_teach(x, y, now)
        if self._menu is not None and now - self._menu["last"] > settings.menu_timeout_s:
            self._menu = None

        if changed & LEFT:
            self._index(bool(buttons & LEFT), x, y, now)
        if changed & RIGHT:
            self._set_button("right", bool(buttons & RIGHT), x, y, now)
            if not buttons & RIGHT:
                self._menu_candidate = (now, x, y)  # A context menu may be open now.

        motion: tuple[float, float, float] | None = None  # (horizontal, vertical, dt) in deg/s
        hand: tuple[float, float] | None = None  # Hand velocity (horizontal, vertical) in m/s
        dt = None
        if previous_us is not None:
            dt = ((frame.device_us - previous_us) % (1 << 32)) / 1e6
            dt = dt if 0 < dt <= 0.05 else None
        if rates is not None and frame.imu_ready and dt is not None:
            horizontal = self._axis_x[1] * rates[self._axis_x[0]]
            if self._axis_yaw is not None:
                horizontal += self._axis_yaw[1] * rates[self._axis_yaw[0]]
            vertical = self._axis_y[1] * rates[self._axis_y[0]]
            motion = (horizontal, vertical, dt)
            velocity = self._hand.update(frame.accel_mg, rates, dt, frame.still)
            hand = (
                self._translate_x[1] * velocity[self._translate_x[0]],
                self._translate_y[1] * velocity[self._translate_y[0]],
            )

        move_held = bool(buttons & MOVE)
        if changed & MOVE and move_held:
            # A nudge keeps the gaze aim for learning, but the pointer never jumps: the wrist
            # moves it from the first frame. The gaze target stands in for the jump.
            self._nudge_from = self._head_target if self._wrist_only_press(x, y, now) else None
            self._move_since = now
            self._steered_at = None
            self._menu = None
            self._menu_candidate = None
        if changed & MOVE and not move_held:
            self._move_released = now
        if changed & MOVE and not move_held and settings.head_mode != "off":
            # Thumb released: a steer-and-rest without a click is a weak learning sample.
            self._steered_at = None
            refined = self._learner.end_press(now, self._map)
            if refined is not None:
                self._map = refined
        aim_window = (
            move_held
            and settings.head_mode != "off"
            and now - self._move_since < settings.move_aim_s
        )
        nudging = move_held and self._nudge_from is not None
        aiming = aim_window and not nudging  # Gaze places the pointer.
        # Gaze learning: remember the gaze features of this aim, to pair with the next click.
        if aim_window and changed & MOVE:
            self._learner.begin_aim()
        if aim_window and self._fresh_head is not None:
            self._learner.aim_sample(self._fresh_head)
        elif self._was_aiming and not aim_window and move_held:
            self._learner.end_aim(now, self._nudge_from if nudging else self._gaze_placed)
        self._was_aiming = aim_window
        self._fresh_head = None

        # SCROLL held: the pointer stays still; the tilt scrolls or steps a menu.
        if buttons & SCROLL:
            self._glide = None
            self._remainder = [0.0, 0.0]
            self._hand.stop()
            if self._gestures.ring_free():
                self._ring_tilt(now, dt)
            return

        if aiming:
            # Thumb just pressed: gaze alone places the pointer; the wrist is ignored.
            self._follow_gaze(x, y, now, pressed=bool(changed & MOVE))
        elif not move_held:
            self._gaze_placed = None

        dx = dy = 0.0
        if not move_held or aiming:
            self._remainder = [0.0, 0.0]
            self._hand.stop()
        elif motion is not None:
            horizontal, vertical, dt = motion
            speed = math.hypot(horizontal, vertical)
            if speed > settings.deadzone_dps:
                effective = speed - settings.deadzone_dps
                blend = _clamp(effective / settings.fast_dps, 0.0, 1.0)
                gain = settings.gain_slow + (settings.gain_fast - settings.gain_slow) * blend
                scale = gain * effective / speed * dt
                dx, dy = horizontal * scale, vertical * scale
                self._glide = None  # Wrist motion always wins over a gaze glide.
            if hand is not None and settings.translate_gain > 0 and any(hand):
                dx += hand[0] * settings.translate_gain * dt
                dy += hand[1] * settings.translate_gain * dt
                self._glide = None

        if move_held and not aiming:
            if dx or dy:
                self._steered_at = now
            elif self._steered_at is not None and now - self._steered_at >= self._learner.settings.pause_s:
                self._learner.pause((x, y))

        if self._advance_glide(now, x, y):
            return
        self._remainder[0] += dx
        self._remainder[1] += dy
        step_x, step_y = int(self._remainder[0]), int(self._remainder[1])
        if step_x or step_y:
            self._remainder[0] -= step_x
            self._remainder[1] -= step_y
            self._move_to(x + step_x, y + step_y, step_x, step_y)

    def _start_teach(self, x: float, y: float, now: float) -> None:
        """Ring held, top double-tapped: record where the user looks while they look at the pointer."""
        if self.settings.head_mode == "off":
            return
        self._teach = {"since": now, "point": (x, y), "samples": []}
        self._teach_result = {"state": "capturing", "message": "Keep looking at the pointer"}

    def _advance_teach(self, x: float, y: float, now: float) -> None:
        settings = self.settings
        if self._teach is None:
            return
        if math.dist((x, y), self._teach["point"]) > 1:
            self._teach = None
            self._teach_result = {"state": "failed", "message": "Pointer moved; try again"}
            return
        if self._fresh_head is not None:
            self._teach["samples"].append(self._fresh_head)
        if now - self._teach["since"] < settings.teach_capture_s:
            return
        capture, self._teach = self._teach, None
        samples = capture["samples"]
        if len(samples) < 4:
            self._teach_result = {"state": "failed", "message": "No face seen; look at the camera and try again"}
            return
        yaws, pitches = [s[0] for s in samples], [s[1] for s in samples]
        if max(yaws) - min(yaws) > settings.teach_max_spread or (
            max(pitches) - min(pitches) > settings.teach_max_spread
        ):
            self._teach_result = {"state": "failed", "message": "Head moved; hold still and try again"}
            return
        features = median_features(samples)
        if features is None:
            self._teach_result = {"state": "failed", "message": "Gaze not measured; try again"}
            return
        refined = self._learner.teach(features, capture["point"], self._map)
        if refined is not None:
            self._map = refined
        teach = self._learner.last_teach or {}
        error, after = teach.get("error"), teach.get("after")
        message = "Taught"
        if error is not None:
            message = f"Taught · gaze was {round(error)} points off here"
            if after is not None:
                message += f", now {round(after)}"
        self._teach_result = {"state": "saved", "message": message}

    # Gestures --------------------------------------------------------------------------------

    def _command(self, command: str, x: float, y: float, now: float) -> None:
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
        elif command == "teach":
            self._start_teach(x, y, now)
        elif command == "console":
            self._console_opens += 1
            if self._open_console is not None:
                self._open_console()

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

    def _wrist_only_press(self, x: float, y: float, now: float) -> bool:
        """A thumb press that should not jump to gaze: dragging, or nudging a parked pointer."""
        if self._held["left"] or self._held["right"]:
            return True
        target = self._head_target
        if target is None or self.settings.head_mode == "off":
            return False
        distance = math.dist(target, (x, y))
        radius = self.settings.nudge_radius
        if now - self._move_released <= self.settings.nudge_repress_s:
            radius *= 4
        return distance <= radius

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

    def _update_gravity(self, accel_mg: tuple[int, int, int]) -> None:
        g = [value / 1000 for value in accel_mg]
        norm = math.sqrt(sum(value * value for value in g))
        if norm < 0.3:
            return
        g = [value / norm for value in g]
        if self._gravity is None:
            self._gravity = g
            return
        blended = [old + (new - old) * 0.2 for old, new in zip(self._gravity, g, strict=True)]
        norm = math.sqrt(sum(value * value for value in blended)) or 1.0
        self._gravity = [value / norm for value in blended]

    def _tilt(self) -> tuple[float, float] | None:
        """(roll right, pitch nose-down) in degrees since the ring went down, from gravity."""
        if self._ring_neutral is None or self._gravity is None:
            return None
        horizontal = -_angle_about(self._axis_x[0], self._ring_neutral, self._gravity) * self._axis_x[1]
        vertical = -_angle_about(self._axis_y[0], self._ring_neutral, self._gravity) * self._axis_y[1]
        return horizontal, vertical

    def _ring_tilt(self, now: float, dt: float | None) -> None:
        settings = self.settings
        tilt = self._tilt()
        if tilt is None:
            return
        horizontal, vertical = tilt
        if max(abs(horizontal), abs(vertical)) > settings.scroll_dead_deg:
            self._gestures.mark_ring_active()  # Tilted: the release is not a middle-click.
        if self._ring_menu:
            self._menu_step(horizontal, vertical, now)
            return
        if dt is None or self._gestures.ring_held_for(now) < settings.ring_tap_s:
            return
        sideways = abs(horizontal) > abs(vertical)  # Lock to the dominant axis: no diagonal creep.
        value = horizontal if sideways else vertical
        excess = abs(value) - settings.scroll_dead_deg
        if excess <= 0:
            self._scroll_remainder = [0.0, 0.0]
            return
        self._gestures.mark_ring_active()
        speed = min(settings.scroll_max, settings.scroll_linear * excess + settings.scroll_quadratic * excess**2)
        index = 1 if sideways else 0
        # Nose up scrolls up (content moves down), like a scroll wheel; roll left scrolls left.
        self._scroll_remainder[index] += -math.copysign(speed * dt, value)
        self._scroll_remainder[1 - index] = 0.0
        steps = [int(value) for value in self._scroll_remainder]
        if any(steps):
            self._scroll_remainder = [r - step for r, step in zip(self._scroll_remainder, steps, strict=True)]
            self.sink.scroll(steps[0], steps[1])

    def _menu_step(self, horizontal: float, vertical: float, now: float) -> None:
        """One arrow key per tilt, repeating while the tilt is held."""
        settings, menu = self.settings, self._menu
        if menu is None:
            self._ring_menu = False
            return
        sideways = abs(horizontal) > abs(vertical)
        value = horizontal if sideways else vertical
        key = ("right" if value > 0 else "left") if sideways else ("down" if value > 0 else "up")
        if abs(value) < settings.menu_rearm_deg:
            menu["held"] = None
            return
        if menu["held"] != key:
            if abs(value) < settings.menu_step_deg:
                return
            menu["held"] = key
            menu["next"] = now + settings.menu_repeat_delay_s
        elif now >= menu["next"]:
            menu["next"] = now + settings.menu_repeat_s
        else:
            return
        menu["steps"] += 1
        menu["last"] = now
        self._tap_key(key)

    def _cancel_gestures(self) -> None:
        self._gestures.reset(self._previous_buttons)
        self._teach = None
        self._menu = None
        self._menu_candidate = None
        self._ring_menu = False
        self._ring_neutral = None
        self._swallow_left = False

    def _follow_gaze(self, x: float, y: float, now: float, pressed: bool) -> None:
        """Glide to the gaze target, then keep following it past a small deadband."""
        target = self._head_target
        if target is None:
            return
        if not pressed and self._gaze_placed is not None:
            deadband = self.settings.gaze_follow_deadband * self._main_width()
            if self._glide is not None or math.dist(target, self._gaze_placed) < deadband:
                return
        if pressed or self._gaze_placed is None:
            self._warps += 1
        self._gaze_placed = target
        if math.dist(target, (x, y)) >= 1:
            self._glide = (now, (x, y), target)

    def _advance_glide(self, now: float, x: float, y: float) -> bool:
        if self._glide is None:
            return False
        start, origin, goal = self._glide
        progress = _clamp((now - start) * 1000 / self.settings.glide_ms, 0.0, 1.0)
        eased = 1 - (1 - progress) ** 3
        target = (
            origin[0] + (goal[0] - origin[0]) * eased,
            origin[1] + (goal[1] - origin[1]) * eased,
        )
        if progress >= 1:
            self._glide = None
        self._move_to(target[0], target[1], target[0] - x, target[1] - y)
        return True

    def _move_to(self, x: float, y: float, dx: float, dy: float) -> None:
        left, top, width, height = _union(self.sink.displays())
        x = _clamp(x, left, left + width - 1)
        y = _clamp(y, top, top + height - 1)
        drag: MouseButton | None = (
            "left" if self._held["left"] else "right" if self._held["right"] else None
        )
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
        other = "right" if name == "left" else "left"
        if down and not self._held[other] and self.settings.head_mode != "off":
            refined = self._learner.click((x, y), now, self._map)
            if refined is not None:
                self._map = refined
        self._held[name] = down
        self._glide = None
        self.sink.button(name, down, x, y, clicks)

    # Head ----------------------------------------------------------------------------------

    def _update_head(self, now: float) -> None:
        if self.settings.head_mode == "off":
            return
        head = self.head()
        if head is None:
            self._head_target = None
            return
        if self._map is None:
            self._recenter_locked()
            return
        if head == self._head_raw:
            return
        self._head_raw = head
        self._fresh_head = head
        self._last_head = head
        if has_eyes(head):
            self._last_eyes = now
        elif getattr(self._map, "uses_eyes", False) and now - self._last_eyes < 0.3:
            return  # Blink: hold the gaze target instead of switching to the head-only model.

        raw = snap_to_displays(self._learner.correct(self._map.apply(head), head), self.sink.displays())
        previous = self._head_target
        target = raw if previous is None else (
            previous[0] + (raw[0] - previous[0]) * 0.5,
            previous[1] + (raw[1] - previous[1]) * 0.5,
        )
        self._head_target = target

    def _main_width(self) -> float:
        return self.sink.main_display()[2]

    # Helpers ---------------------------------------------------------------------------------

    def _reset_motion(self) -> None:
        self._remainder = [0.0, 0.0]
        self._scroll_remainder = [0.0, 0.0]
        self._glide = None
        self._gaze_placed = None
        self._move_since = -math.inf
        self._hand.reset()

    def _release_all(self) -> None:
        for name in ("left", "right"):
            if self._held[name]:
                self._held[name] = False
                try:
                    x, y = self.sink.position()
                    self.sink.button(name, False, x, y, 1)
                except MouseOutputError as error:
                    self._error = str(error)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "armed": self._state == "ARMED",
                "reason": self._reason,
                "available": self.sink.available,
                "adapter": self.sink.name,
                "unavailable_reason": self.sink.unavailable_reason,
                "last_error": self._error,
                "held": [name for name, held in self._held.items() if held],
                "head_mode": self.settings.head_mode,
                "head_calibrated": self._map is not None,
                "head_calibrated_displays": getattr(self._map, "calibrated_displays", 0),
                "gaze_uses_eyes": getattr(self._map, "uses_eyes", False),
                "head_target": [round(value) for value in self._head_target]
                if self._head_target
                else None,
                "head_display": display_index(self._head_target, self.sink.displays())
                if self._head_target
                else None,
                "display_count": len(self.sink.displays()),
                "displays": [list(display) for display in self.sink.displays()],
                "main_display": list(self.sink.main_display()),
                "gaze_jumps": self._warps,
                "clutch": ["move"] if self._state == "ARMED" and self._previous_buttons & MOVE else [],
                "aiming": self._state == "ARMED"
                and bool(self._previous_buttons & MOVE)
                and self._nudge_from is None
                and self.settings.head_mode != "off"
                and self.clock() - self._move_since < self.settings.move_aim_s,
                "gaze_learning": self._learner.snapshot(),
                "teach": self._teach_result,
                "posture": None if self._last_head is None else {
                    "label": self._learner.posture(self._last_head),
                    "novel_cm": self._learner.novelty(self._last_head),
                    "novel": (self._learner.novelty(self._last_head) or 0) > self._learner.settings.novel_cm,
                },
                "scrolling": self._state == "ARMED" and self._gestures.ring_free() and not self._ring_menu,
                "menu": self._menu is not None,
                "cue": self._gestures.cue(self.clock()) if self._state == "ARMED" else None,
                "console_opens": self._console_opens,
                "settings": asdict(self.settings),
            }
