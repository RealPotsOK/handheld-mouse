"""Keyboard taps for the controller buttons (Escape, Enter, arrow keys, Cmd+[) on macOS."""

from __future__ import annotations

import ctypes
import sys
from typing import Protocol

# macOS virtual key codes. Keeping this allowlist small prevents mappings from
# becoming arbitrary shortcuts or macro sequences.
MAC_KEY_CODES = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "=": 24,
    "9": 25,
    "7": 26,
    "-": 27,
    "8": 28,
    "0": 29,
    "]": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "i": 34,
    "p": 35,
    "enter": 36,
    "l": 37,
    "j": 38,
    "'": 39,
    "k": 40,
    ";": 41,
    "\\": 42,
    ",": 43,
    "/": 44,
    "n": 45,
    "m": 46,
    ".": 47,
    "tab": 48,
    "space": 49,
    "backspace": 51,
    "escape": 53,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
}


_COMMAND_FLAG = 0x00100000  # kCGEventFlagMaskCommand


class KeyboardControlError(RuntimeError):
    """A requested keyboard control transition is unsafe or unavailable."""


class KeySink(Protocol):
    name: str

    @property
    def available(self) -> bool: ...

    @property
    def unavailable_reason(self) -> str | None: ...

    def key_down(self, key: str) -> None: ...

    def key_up(self, key: str) -> None: ...

    def tap(self, key: str, command: bool = False) -> None: ...


class DisabledKeySink:
    name = "disabled"
    available = False
    unavailable_reason = (
        "Keyboard output is disabled."
    )

    def key_down(self, key: str) -> None:
        raise KeyboardControlError(self.unavailable_reason)

    def key_up(self, key: str) -> None:
        return

    def tap(self, key: str, command: bool = False) -> None:
        raise KeyboardControlError(self.unavailable_reason)


class MacOSKeySink:
    name = "macos-core-graphics"

    def __init__(self) -> None:
        application_services = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        core_foundation = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        self._create = application_services.CGEventCreateKeyboardEvent
        self._create.argtypes = [ctypes.c_void_p, ctypes.c_ushort, ctypes.c_bool]
        self._create.restype = ctypes.c_void_p
        self._post = application_services.CGEventPost
        self._post.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        self._post.restype = None
        self._release = core_foundation.CFRelease
        self._release.argtypes = [ctypes.c_void_p]
        self._release.restype = None
        self._set_flags = application_services.CGEventSetFlags
        self._set_flags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        self._set_flags.restype = None
        self._preflight = getattr(application_services, "CGPreflightPostEventAccess", None)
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
            "macOS Accessibility permission is required for the terminal or packaged app "
            "running GestureGame."
        )

    def _send(self, key: str, pressed: bool, command: bool = False) -> None:
        if not self.available:
            raise KeyboardControlError(self.unavailable_reason or "Keyboard output is unavailable")
        try:
            key_code = MAC_KEY_CODES[key]
        except KeyError as error:
            raise KeyboardControlError(f"Unsupported key: {key}") from error
        event = self._create(None, key_code, pressed)
        if not event:
            raise KeyboardControlError("macOS could not create a keyboard event")
        try:
            if command:
                self._set_flags(event, _COMMAND_FLAG)
            self._post(0, event)  # kCGHIDEventTap
        finally:
            self._release(event)

    def key_down(self, key: str) -> None:
        self._send(key, True)

    def key_up(self, key: str) -> None:
        self._send(key, False)

    def tap(self, key: str, command: bool = False) -> None:
        """Press and release one key, optionally with Cmd held (menu Enter, Escape, Cmd+[)."""
        self._send(key, True, command)
        self._send(key, False, command)


def create_key_sink(enabled: bool) -> KeySink:
    if not enabled:
        return DisabledKeySink()
    if sys.platform == "darwin":
        return MacOSKeySink()
    raise KeyboardControlError(
        f"Keyboard output is not implemented for platform {sys.platform!r}; leave it disabled."
    )
