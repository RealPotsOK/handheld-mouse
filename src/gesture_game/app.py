"""GestureGame controller mouse: run from a terminal, no website and no camera.

Connects to the XIAO ESP32S3 controller (USB or Bluetooth), arms by itself once the controller is
calibrated and no button is held, and drives the macOS pointer. Press the thumb (MOVE) button to
turn pointer movement on or off. Ctrl+C quits.

Usage: uv run gesture-game [--ble] [--name GestureGame-XXXX] [--port /dev/cu.usbmodemXXXX]
"""

from __future__ import annotations

import argparse
import time

from .accessibility import create_desktop_probe
from .config import Settings
from .controller import BleControllerReader, ControllerState, SerialControllerReader
from .keys import KeyboardControlError, create_key_sink
from .mouse_control import MouseControlError, MouseController, MouseSettings
from .mouse_output import create_mouse_sink

FAULT_RETRY_S = 2.0


def build(settings: Settings) -> tuple[SerialControllerReader | BleControllerReader, MouseController]:
    state = ControllerState(enabled=True, timeout_ms=settings.controller_timeout_ms)
    reader: SerialControllerReader | BleControllerReader
    if settings.controller_transport == "ble":
        reader = BleControllerReader(state, name=settings.controller_ble_name)
    else:
        reader = SerialControllerReader(state, port=settings.controller_port)
    try:
        keys = create_key_sink(True)
    except KeyboardControlError:
        keys = None  # Not macOS: Escape / Enter / arrow taps are skipped.
    mouse = MouseController(
        create_mouse_sink(True),
        state,
        settings=MouseSettings(
            axis_x=settings.mouse_axis_x,
            axis_y=settings.mouse_axis_y,
            axis_yaw=settings.mouse_axis_yaw,
            gain_slow=MouseSettings.gain_slow * settings.mouse_gain,
            gain_fast=MouseSettings.gain_fast * settings.mouse_gain,
        ),
        keys=keys,
        desktop=create_desktop_probe(True),
    )
    return reader, mouse


def try_arm(mouse: MouseController, now: float, faulted_at: float | None) -> str | None:
    """Arm when possible. Returns why it is not armed yet, or None once armed."""
    snap = mouse.snapshot()
    if snap["armed"]:
        return None
    if faulted_at is not None and now - faulted_at < FAULT_RETRY_S:
        return snap["reason"]
    try:
        mouse.arm()
    except MouseControlError as error:
        return str(error)
    return None


def status_line(reader: SerialControllerReader | BleControllerReader, mouse: MouseController, waiting: str | None) -> str:
    link = reader.state.snapshot()
    snap = mouse.snapshot()
    if link["link"] != "ACTIVE":
        detail = link["last_error"] or link["port"] or "looking for the controller"
        return f"Controller {link['link'].lower()}: {detail}"
    if waiting is not None:
        return f"Not armed: {waiting}"
    pointer = "MOVING (thumb to stop)" if snap["moving"] else "paused (thumb to move)"
    extra = " · scrolling" if snap["scrolling"] else ""
    held = f" · holding {'+'.join(snap['held'])}" if snap["held"] else ""
    return f"Armed · pointer {pointer}{extra}{held} · {link['frame_rate_hz'] or 0:.0f} Hz"


def run() -> None:
    parser = argparse.ArgumentParser(description="Use the GestureGame controller as a mouse.")
    parser.add_argument("--ble", action="store_true", help="Connect over Bluetooth LE instead of USB")
    parser.add_argument("--name", help="Bluetooth name, e.g. GestureGame-A626 (default: first found)")
    parser.add_argument("--port", help="USB serial device (default: auto-detect)")
    args = parser.parse_args()

    settings = Settings()
    if args.ble:
        settings.controller_transport = "ble"
    if args.name:
        settings.controller_ble_name = args.name
    if args.port:
        settings.controller_port = args.port

    reader, mouse = build(settings)
    reader.start()
    mouse.start()
    print("GestureGame controller mouse. Press the thumb button to turn movement on/off. Ctrl+C quits.")
    last = ""
    faulted_at: float | None = None
    try:
        while True:
            now = time.monotonic()
            if mouse.snapshot()["state"] == "FAULT" and faulted_at is None:
                faulted_at = now
            waiting = try_arm(mouse, now, faulted_at)
            if waiting is None:
                faulted_at = None
            line = status_line(reader, mouse, waiting)
            if line != last:
                print("\r" + line.ljust(100)[:100], end="", flush=True)
                last = line
            time.sleep(0.1)
    except KeyboardInterrupt:
        print()
    finally:
        mouse.stop()
        reader.stop()


if __name__ == "__main__":
    run()
