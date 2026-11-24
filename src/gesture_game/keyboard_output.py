from __future__ import annotations

import asyncio
import ctypes
import sys
import time
from collections.abc import Callable, Mapping
from typing import Protocol

BUTTON_BITS = {"F1": 0x01, "F2": 0x02, "F3": 0x04}
DEFAULT_MAPPING = {"F1": "1", "F2": "2", "F3": "3"}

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


class GameInputState:
    """Short-lived browser focus and gesture leases owned by the host service."""

    def __init__(
        self,
        *,
        timeout_ms: int = 250,
        clock: Callable[[], float] = time.monotonic,
        observation_current: Callable[[], bool] | None = None,
    ) -> None:
        self.timeout_ms = timeout_ms
        self.clock = clock
        self.observation_current = observation_current
        self._session: str | None = None
        self._focus_sequence: int | None = None
        self._focus_received: float | None = None
        self._focused = False
        self._intent_sequence: int | None = None
        self._intent_received: float | None = None
        self._forward = False

    def _accept(self, session: str, sequence: int, previous: int | None) -> bool:
        if session != self._session:
            self._session = session
            self._focus_sequence = None
            self._focus_received = None
            self._focused = False
            self._intent_sequence = None
            self._intent_received = None
            self._forward = False
            return True
        return previous is None or sequence > previous

    def update_focus(self, session: str, sequence: int, focused: bool) -> bool:
        if not self._accept(session, sequence, self._focus_sequence):
            return False
        self._focus_sequence = sequence
        self._focus_received = self.clock()
        self._focused = focused
        if not focused:
            self._forward = False
        return True

    def update_intent(self, session: str, sequence: int, forward: bool) -> bool:
        if not self._accept(session, sequence, self._intent_sequence):
            return False
        self._intent_sequence = sequence
        self._intent_received = self.clock()
        self._forward = forward
        return True

    def snapshot(self) -> dict[str, object]:
        now = self.clock()

        def age(received: float | None) -> float | None:
            return None if received is None else max(0.0, (now - received) * 1000)

        focus_age = age(self._focus_received)
        intent_age = age(self._intent_received)
        focus_fresh = focus_age is not None and focus_age <= self.timeout_ms
        intent_fresh = intent_age is not None and intent_age <= self.timeout_ms
        focus_active = self._focused and focus_fresh
        forward_active = self._forward and intent_fresh and focus_active
        if (
            forward_active
            and self.observation_current is not None
            and not self.observation_current()
        ):
            self._forward = forward_active = False
        return {
            "session": self._session,
            "focused": self._focused,
            "focus_fresh": focus_fresh,
            "focus_active": focus_active,
            "focus_age_ms": round(focus_age, 1) if focus_age is not None else None,
            "forward": self._forward,
            "intent_fresh": intent_fresh,
            "forward_active": forward_active,
            "intent_age_ms": round(intent_age, 1) if intent_age is not None else None,
            "timeout_ms": self.timeout_ms,
        }


class KeySink(Protocol):
    name: str

    @property
    def available(self) -> bool: ...

    @property
    def unavailable_reason(self) -> str | None: ...

    def key_down(self, key: str) -> None: ...

    def key_up(self, key: str) -> None: ...


class DisabledKeySink:
    name = "disabled"
    available = False
    unavailable_reason = (
        "Keyboard output is disabled. Set GESTURE_KEYBOARD_ENABLED=true after testing diagnostics."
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


def validate_mapping(mapping: Mapping[str, str]) -> dict[str, str]:
    if set(mapping) != set(BUTTON_BITS):
        raise KeyboardControlError("Mapping must contain exactly F1, F2, and F3")
    normalized = {button: str(mapping[button]).strip().lower() for button in BUTTON_BITS}
    unsupported = sorted({key for key in normalized.values() if key not in MAC_KEY_CODES})
    if unsupported:
        raise KeyboardControlError(f"Unsupported key mapping: {', '.join(unsupported)}")
    return normalized


class KeyboardController:
    def __init__(
        self,
        handle,
        sink: KeySink,
        *,
        mapping: Mapping[str, str] | None = None,
        game_input: GameInputState | None = None,
        poll_interval: float = 0.01,
    ) -> None:
        self.handle = handle
        self.sink = sink
        self.mapping = validate_mapping(mapping or DEFAULT_MAPPING)
        self.game_input = game_input
        self.poll_interval = poll_interval
        self._task: asyncio.Task[None] | None = None
        self._state = "DISARMED"
        self._pressed: set[str] = set()
        self._proposed: set[str] = set()
        self._last_error: str | None = None
        self._reason = "User has not armed keyboard output"

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="keyboard-output")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._neutralize()
        self._state = "STOPPED"
        self._reason = "Application stopped"

    def arm(self) -> None:
        snapshot = self.handle.snapshot()
        if not self.sink.available:
            raise KeyboardControlError(
                self.sink.unavailable_reason or "Keyboard output is unavailable"
            )
        if snapshot["link"] != "ACTIVE":
            raise KeyboardControlError("The ESP-01S handle must be ACTIVE before arming")
        if snapshot["buttons"] & 0x07:
            raise KeyboardControlError("Release all three handle buttons before arming")
        if self.game_input is not None:
            game = self.game_input.snapshot()
            if not game["focus_active"]:
                raise KeyboardControlError("Focus the local test game before arming")
            if game["forward_active"]:
                raise KeyboardControlError("Return to neutral before arming")
        self._last_error = None
        self._state = "ARMED"
        self._reason = "Keyboard output armed"

    def pause(self) -> None:
        if self._state != "ARMED":
            raise KeyboardControlError("Keyboard output must be armed before it can be paused")
        self._neutralize()
        self._state = "PAUSED"
        self._reason = "Paused by user"

    def disarm(self) -> None:
        self._neutralize()
        self._state = "DISARMED"
        self._last_error = None
        self._reason = "Disarmed by user"

    def set_mapping(self, mapping: Mapping[str, str]) -> None:
        if self._state in {"ARMED", "PAUSED"}:
            raise KeyboardControlError("Disarm keyboard output before changing mappings")
        self.mapping = validate_mapping(mapping)
        self._reason = "Button mapping updated; keyboard output remains disarmed"

    def _neutralize(self) -> None:
        errors: list[str] = []
        for key in sorted(self._pressed):
            try:
                self.sink.key_up(key)
            except (KeyboardControlError, OSError, RuntimeError) as error:
                # Best-effort release must continue for every held key.
                errors.append(str(error))
        self._pressed.clear()
        if errors:
            self._last_error = "; ".join(errors)

    def _fault(self, message: str) -> None:
        self._neutralize()
        self._state = "FAULT"
        self._last_error = message
        self._reason = message

    def _apply(self, desired: set[str]) -> None:
        try:
            for key in sorted(self._pressed - desired):
                self.sink.key_up(key)
                self._pressed.remove(key)
            for key in sorted(desired - self._pressed):
                self.sink.key_down(key)
                self._pressed.add(key)
        except (KeyboardControlError, OSError, RuntimeError) as error:
            self._fault(f"Keyboard output failed: {error}")

    def _source_keys(self, handle: Mapping[str, object]) -> set[str]:
        desired: set[str] = set()
        if handle["link"] == "ACTIVE":
            mask = int(handle["buttons"]) & 0x07
            desired.update(
                self.mapping[button] for button, bit in BUTTON_BITS.items() if mask & bit
            )
        if self.game_input is not None and self.game_input.snapshot()["forward_active"]:
            desired.add("w")
        return desired

    async def _run(self) -> None:
        while True:
            snapshot = self.handle.snapshot()
            self._proposed = self._source_keys(snapshot)
            if self._state == "ARMED":
                if snapshot["link"] != "ACTIVE":
                    self._fault(f"Handle became {snapshot['link']}; output was disarmed")
                elif self.game_input is not None and not self.game_input.snapshot()["focus_active"]:
                    self._fault("Game focus lease expired; output was disarmed")
                else:
                    self._apply(self._proposed)
            elif self._pressed:
                self._neutralize()
            await asyncio.sleep(self.poll_interval)

    def snapshot(self) -> dict[str, object]:
        handle = self.handle.snapshot()
        return {
            "state": self._state,
            "armed": self._state == "ARMED",
            "paused": self._state == "PAUSED",
            "adapter": self.sink.name,
            "available": self.sink.available,
            "unavailable_reason": self.sink.unavailable_reason,
            "mapping": dict(self.mapping),
            "proposed_keys": sorted(self._proposed),
            "pressed_keys": sorted(self._pressed),
            "handle_link": handle["link"],
            "game": self.game_input.snapshot() if self.game_input is not None else None,
            "last_error": self._last_error,
            "reason": self._reason,
        }
