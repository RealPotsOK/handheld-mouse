"""Operating-system mouse events (macOS Core Graphics)."""

from __future__ import annotations

import ctypes
import sys
from typing import Literal, Protocol

MouseButton = Literal["left", "right", "middle", "back"]  # "back" is mouse button 4 (X1)
Rect = tuple[float, float, float, float]  # x, y, width, height in global points


class MouseOutputError(RuntimeError):
    """The operating system rejected or cannot create a mouse event."""


class MouseSink(Protocol):
    name: str

    @property
    def available(self) -> bool: ...

    @property
    def unavailable_reason(self) -> str | None: ...

    def position(self) -> tuple[float, float]: ...

    def displays(self) -> list[Rect]: ...

    def main_display(self) -> Rect: ...

    def move(self, x: float, y: float, dx: float, dy: float, drag: MouseButton | None) -> None: ...

    def button(self, button: MouseButton, down: bool, x: float, y: float, clicks: int) -> None: ...

    def scroll(self, vertical: int, horizontal: int) -> None: ...


def order_displays(displays: list[Rect], main: Rect) -> list[Rect]:
    """Main display first, then left to right and top to bottom, like the calibration page."""
    return sorted(displays, key=lambda rect: (rect != main, rect[0], rect[1]))


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


# CGEventType values.
_MOVED = 5
_DOWN = {"left": 1, "right": 3, "middle": 25, "back": 25}   # 25: kCGEventOtherMouseDown
_UP = {"left": 2, "right": 4, "middle": 26, "back": 26}     # 26: kCGEventOtherMouseUp
_DRAGGED = {"left": 6, "right": 7, "middle": 27, "back": 27}
_CG_BUTTON = {"left": 0, "right": 1, "middle": 2, "back": 3}
# CGEventField values.
_CLICK_STATE = 1
_DELTA_X = 4
_DELTA_Y = 5
# Marks a scroll event as continuous (trackpad-like). Without it, apps treat each event as a
# mouse-wheel notch, read it in lines and apply wheel acceleration: a burst of small events (one
# per controller frame) then scrolls whole pages at a time.
_SCROLL_IS_CONTINUOUS = 88
_HID_EVENT_TAP = 0
_SCROLL_UNIT_PIXEL = 0


class MacOSMouseSink:
    name = "macos-core-graphics"

    def __init__(self) -> None:
        services = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        foundation = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )

        def bind(library, name, argtypes, restype):
            function = getattr(library, name)
            function.argtypes = argtypes
            function.restype = restype
            return function

        void_p = ctypes.c_void_p
        self._create = bind(services, "CGEventCreate", [void_p], void_p)
        self._location = bind(services, "CGEventGetLocation", [void_p], _CGPoint)
        self._mouse_event = bind(
            services,
            "CGEventCreateMouseEvent",
            [void_p, ctypes.c_uint32, _CGPoint, ctypes.c_uint32],
            void_p,
        )
        self._scroll_event = bind(
            services,
            "CGEventCreateScrollWheelEvent2",
            [void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32],
            void_p,
        )
        self._set_field = bind(
            services, "CGEventSetIntegerValueField", [void_p, ctypes.c_uint32, ctypes.c_int64], None
        )
        self._set_double = bind(
            services, "CGEventSetDoubleValueField", [void_p, ctypes.c_uint32, ctypes.c_double], None
        )
        self._post = bind(services, "CGEventPost", [ctypes.c_uint32, void_p], None)
        self._release = bind(foundation, "CFRelease", [void_p], None)
        self._main_id = bind(services, "CGMainDisplayID", [], ctypes.c_uint32)
        self._bounds = bind(services, "CGDisplayBounds", [ctypes.c_uint32], _CGRect)
        self._active = bind(
            services,
            "CGGetActiveDisplayList",
            [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)],
            ctypes.c_int32,
        )
        self._preflight = getattr(services, "CGPreflightPostEventAccess", None)
        if self._preflight is not None:
            self._preflight.argtypes = []
            self._preflight.restype = ctypes.c_bool

    @property
    def available(self) -> bool:
        return self._preflight is None or bool(self._preflight())

    @property
    def unavailable_reason(self) -> str | None:
        if self.available:
            return None
        return (
            "macOS Accessibility permission is required. Open System Settings > Privacy & "
            "Security > Accessibility and enable the terminal or app running GestureGame."
        )

    def position(self) -> tuple[float, float]:
        event = self._create(None)
        if not event:
            raise MouseOutputError("macOS could not read the pointer position")
        try:
            point = self._location(event)
            return point.x, point.y
        finally:
            self._release(event)

    def displays(self) -> list[Rect]:
        ids = (ctypes.c_uint32 * 16)()
        count = ctypes.c_uint32()
        if self._active(16, ids, ctypes.byref(count)) != 0 or count.value == 0:
            return [self.main_display()]
        return order_displays([self._rect(ids[index]) for index in range(count.value)], self.main_display())

    def main_display(self) -> Rect:
        return self._rect(self._main_id())

    def _rect(self, display: int) -> Rect:
        bounds = self._bounds(display)
        return bounds.origin.x, bounds.origin.y, bounds.size.width, bounds.size.height

    def _send(self, event) -> None:
        if not event:
            raise MouseOutputError("macOS could not create a mouse event")
        try:
            self._post(_HID_EVENT_TAP, event)
        finally:
            self._release(event)

    def move(self, x: float, y: float, dx: float, dy: float, drag: MouseButton | None) -> None:
        kind = _DRAGGED[drag] if drag else _MOVED
        event = self._mouse_event(None, kind, _CGPoint(x, y), _CG_BUTTON[drag or "left"])
        if event:
            # Relative deltas let games that read raw mouse motion see the movement too.
            self._set_field(event, _DELTA_X, round(dx))
            self._set_field(event, _DELTA_Y, round(dy))
        self._send(event)

    def button(self, button: MouseButton, down: bool, x: float, y: float, clicks: int) -> None:
        kind = (_DOWN if down else _UP)[button]
        event = self._mouse_event(None, kind, _CGPoint(x, y), _CG_BUTTON[button])
        if event:
            self._set_field(event, _CLICK_STATE, max(1, clicks))
        self._send(event)

    def scroll(self, vertical: int, horizontal: int) -> None:
        event = self._scroll_event(None, _SCROLL_UNIT_PIXEL, 2, vertical, horizontal, 0)
        if event:
            self._set_field(event, _SCROLL_IS_CONTINUOUS, 1)  # Exact pixels, no wheel acceleration.
        self._send(event)


    def scroll_variant(self, vertical: int, horizontal: int, *, tap: int = 0, wheels: int = 2,
                       continuous: int = 1, phase: int | None = None, fields: bool = False) -> None:
        """Diagnostic: one scroll event built a few different ways (see /api/debug/scroll-test)."""
        event = self._scroll_event(None, _SCROLL_UNIT_PIXEL, wheels, vertical, horizontal, 0)
        if not event:
            raise MouseOutputError("macOS could not create a scroll event")
        try:
            if continuous:
                self._set_field(event, _SCROLL_IS_CONTINUOUS, 1)
            if phase is not None:
                self._set_field(event, 99, phase)  # kCGScrollWheelEventScrollPhase
            if fields:
                self._set_field(event, 11, 0)  # kCGScrollWheelEventDeltaAxis1 (lines)
                self._set_double(event, 93, vertical / 10)  # FixedPtDeltaAxis1 (lines)
                self._set_double(event, 96, float(vertical))  # PointDeltaAxis1 (pixels)
            self._post(tap, event)
        finally:
            self._release(event)


class DisabledMouseSink:
    name = "disabled"
    available = False
    unavailable_reason = (
        "Mouse output is disabled. Set GESTURE_MOUSE_ENABLED=true to let the controller "
        "move the macOS pointer."
    )

    def position(self) -> tuple[float, float]:
        return 0.0, 0.0

    def displays(self) -> list[Rect]:
        return [self.main_display()]

    def main_display(self) -> Rect:
        return 0.0, 0.0, 1.0, 1.0

    def move(self, x, y, dx, dy, drag) -> None:
        raise MouseOutputError(self.unavailable_reason)

    def button(self, button, down, x, y, clicks) -> None:
        if down:
            raise MouseOutputError(self.unavailable_reason)

    def scroll(self, vertical, horizontal) -> None:
        raise MouseOutputError(self.unavailable_reason)


def create_mouse_sink(enabled: bool) -> MouseSink:
    if enabled and sys.platform == "darwin":
        return MacOSMouseSink()
    sink = DisabledMouseSink()
    if enabled:
        sink.unavailable_reason = f"Mouse output is not implemented for {sys.platform!r}."
    return sink
