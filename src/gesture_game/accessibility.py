"""Read-only questions about the desktop, answered through the macOS Accessibility API.

The handle asks two things:

- Is an open menu under (or right next to) the pointer? Context-menu navigation with the ring is
  only used when the answer is a clear yes; otherwise the buttons behave like a normal mouse.
- Which application is in front? Back uses Cmd+[ in apps that ignore the mouse back button.

Every answer may be None (unknown): the Accessibility permission is missing, the app draws its own
menus, or the platform is not macOS. Callers must treat None as "behave like a normal mouse".
"""

from __future__ import annotations

import ctypes
import sys
from typing import Protocol

_UTF8 = 0x08000100  # kCFStringEncodingUTF8
_MENU_ROLES = {"AXMenu", "AXMenuItem"}
_PARENT_DEPTH = 6


class DesktopProbe(Protocol):
    def menu_near(self, x: float, y: float) -> bool | None: ...

    def front_app(self) -> str | None: ...


class NoDesktopProbe:
    """Unknown answers everywhere: the handle falls back to plain mouse behaviour."""

    def menu_near(self, x: float, y: float) -> bool | None:
        return None

    def front_app(self) -> str | None:
        return None


class MacOSDesktopProbe:
    def __init__(self) -> None:
        services = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        foundation = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        void_p = ctypes.c_void_p

        def bind(library, name, argtypes, restype):
            function = getattr(library, name)
            function.argtypes = argtypes
            function.restype = restype
            return function

        self._trusted = bind(services, "AXIsProcessTrusted", [], ctypes.c_bool)
        self._system = bind(services, "AXUIElementCreateSystemWide", [], void_p)
        self._at = bind(
            services, "AXUIElementCopyElementAtPosition",
            [void_p, ctypes.c_float, ctypes.c_float, ctypes.POINTER(void_p)], ctypes.c_int32,
        )
        self._attribute = bind(
            services, "AXUIElementCopyAttributeValue", [void_p, void_p, ctypes.POINTER(void_p)], ctypes.c_int32
        )
        self._make_string = bind(foundation, "CFStringCreateWithCString", [void_p, ctypes.c_char_p, ctypes.c_uint32], void_p)
        self._read_string = bind(
            foundation, "CFStringGetCString", [void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32], ctypes.c_bool
        )
        self._type_of = bind(foundation, "CFGetTypeID", [void_p], ctypes.c_ulong)
        self._string_type = bind(foundation, "CFStringGetTypeID", [], ctypes.c_ulong)()
        self._release = bind(foundation, "CFRelease", [void_p], None)
        self._names = {
            name: self._make_string(None, name.encode(), _UTF8)
            for name in ("AXRole", "AXParent", "AXFocusedApplication", "AXTitle")
        }
        self._wide = self._system()

    # Low-level helpers ------------------------------------------------------------------------

    def _copy(self, element, name: str):
        value = ctypes.c_void_p()
        if self._attribute(element, self._names[name], ctypes.byref(value)) != 0 or not value.value:
            return None
        return value.value

    def _text(self, value) -> str | None:
        if value is None or self._type_of(value) != self._string_type:
            return None
        buffer = ctypes.create_string_buffer(256)
        return buffer.value.decode() if self._read_string(value, buffer, 256, _UTF8) else None

    def _string_attribute(self, element, name: str) -> str | None:
        value = self._copy(element, name)
        try:
            return self._text(value)
        finally:
            if value is not None:
                self._release(value)

    def _in_menu(self, x: float, y: float) -> bool | None:
        element = ctypes.c_void_p()
        if self._at(self._wide, x, y, ctypes.byref(element)) != 0 or not element.value:
            return None
        current = element.value
        try:
            for _ in range(_PARENT_DEPTH):
                if self._string_attribute(current, "AXRole") in _MENU_ROLES:
                    return True
                parent = self._copy(current, "AXParent")
                self._release(current)
                current = parent
                if current is None:
                    return False
            return False
        finally:
            if current is not None:
                self._release(current)

    # Questions --------------------------------------------------------------------------------

    def menu_near(self, x: float, y: float) -> bool | None:
        """A menu is at the pointer or within a few points of it (menus open beside the click)."""
        if not self._trusted():
            return None
        unknown = True
        for dx, dy in ((0, 0), (6, 6), (-6, 6), (6, -6), (-6, -6)):
            found = self._in_menu(x + dx, y + dy)
            if found:
                return True
            if found is not None:
                unknown = False
        return None if unknown else False

    def front_app(self) -> str | None:
        if not self._trusted():
            return None
        app = self._copy(self._wide, "AXFocusedApplication")
        if app is None:
            return None
        try:
            return self._string_attribute(app, "AXTitle")
        finally:
            self._release(app)


def create_desktop_probe(enabled: bool) -> DesktopProbe:
    if enabled and sys.platform == "darwin":
        try:
            return MacOSDesktopProbe()
        except (OSError, AttributeError):
            return NoDesktopProbe()
    return NoDesktopProbe()
