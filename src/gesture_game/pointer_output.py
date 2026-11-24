from __future__ import annotations

import ctypes
import sys
import time
from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from .keyboard_output import GameInputState


class PointerControlError(RuntimeError):
    pass


class PointerSink(Protocol):
    def move(self, x: float, y: float) -> None: ...


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


class MacOSPointerSink:
    def __init__(self) -> None:
        quartz = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        self._main_display = quartz.CGMainDisplayID
        self._main_display.argtypes = []
        self._main_display.restype = ctypes.c_uint32
        self._bounds = quartz.CGDisplayBounds
        self._bounds.argtypes = [ctypes.c_uint32]
        self._bounds.restype = CGRect
        self._move = quartz.CGDisplayMoveCursorToPoint
        self._move.argtypes = [ctypes.c_uint32, CGPoint]
        self._move.restype = ctypes.c_int32

    def move(self, x: float, y: float) -> None:
        display = self._main_display()
        size = self._bounds(display).size
        if display == 0 or size.width <= 0 or size.height <= 0:
            raise PointerControlError("No main macOS display is available")
        point = CGPoint(x * (size.width - 1), y * (size.height - 1))
        result = self._move(display, point)
        if result != 0:
            raise PointerControlError(f"macOS could not move the mouse pointer ({result})")


def create_pointer_sink() -> PointerSink | None:
    return MacOSPointerSink() if sys.platform == "darwin" else None


class PointerController:
    """Accept cursor positions only for the active, focused head-mouse test."""

    def __init__(
        self,
        sink: PointerSink | None,
        game_input: GameInputState,
        head_current: Callable[[], bool],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.sink = sink
        self.game_input = game_input
        self.head_current = head_current
        self.clock = clock
        self._active: tuple[str, UUID] | None = None
        self._last_update = 0.0

    def _require_live_input(self, session: str) -> None:
        game = self.game_input.snapshot()
        if game["session"] != session or not game["focus_active"]:
            raise PointerControlError("Mouse test stopped because the game lost focus")
        if not self.head_current():
            raise PointerControlError("Mouse test stopped because head tracking is unavailable")

    def start(self, session: str, trial: UUID) -> None:
        if self.sink is None:
            raise PointerControlError("The mouse test requires macOS")
        self._require_live_input(session)
        self._active = (session, trial)
        self._last_update = self.clock()

    def move(self, session: str, trial: UUID, x: float, y: float) -> None:
        if self._active != (session, trial) or self.sink is None:
            raise PointerControlError("Mouse test is stopped")
        try:
            now = self.clock()
            if (now - self._last_update) * 1000 > self.game_input.timeout_ms:
                raise PointerControlError("Mouse test stopped because updates timed out")
            self._require_live_input(session)
            self.sink.move(x, y)
        except PointerControlError:
            self._active = None
            raise
        self._last_update = now

    def stop(self, session: str, trial: UUID | None = None) -> None:
        if self._active and self._active[0] == session and (
            trial is None or self._active[1] == trial
        ):
            self._active = None
