"""Print live XIAO ESP32S3 controller input from USB serial or Bluetooth LE.

Usage: uv run python scripts/controller-monitor.py [--port /dev/cu.usbmodemXXXX]
       uv run python scripts/controller-monitor.py --ble [--name GestureGame-XXXX]
Bluetooth on macOS: run it from Terminal.app and allow Bluetooth when asked.
"""

from __future__ import annotations

import argparse
import time

from gesture_game.controller import BleControllerReader, ControllerState, SerialControllerReader


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", help="Serial device; auto-detects an Espressif USB device")
    parser.add_argument("--ble", action="store_true", help="Connect over Bluetooth LE instead of USB")
    parser.add_argument("--name", help="Bluetooth name, e.g. GestureGame-A626 (default: first found)")
    args = parser.parse_args()

    state = ControllerState(enabled=True)
    reader = (
        BleControllerReader(state, name=args.name)
        if args.ble
        else SerialControllerReader(state, port=args.port)
    )
    reader.start()
    last_port = None
    try:
        while True:
            snap = state.snapshot()
            buttons = " ".join(
                f"{name}:{'#' if pressed else '.'}" for name, pressed in snap["button_states"].items()
            )
            if snap["port"] != last_port:
                last_port = snap["port"]
                if last_port:
                    print(f"\nConnected to {last_port}")
            if snap["link"] != "ACTIVE":
                detail = snap["last_error"] or snap["port"] or ""
                line = f"{snap['link']:<10} {detail}"
            elif not snap["imu_ready"]:
                line = f"{buttons} | IMU calibrating: hold still"
            else:
                gyro = " ".join(f"{value:+7.1f}" for value in snap["gyro_dps"] or (0, 0, 0))
                accel = " ".join(f"{value:+.2f}" for value in snap["accel_g"])
                line = (
                    f"{buttons} | gyro {gyro} | acc {accel}"
                    f" | {snap['frame_rate_hz'] or 0:3.0f}Hz gaps {snap['sequence_gaps']}"
                )
            print("\r" + line.ljust(98)[:98], end="", flush=True)
            time.sleep(0.1)
    except KeyboardInterrupt:
        print()
    finally:
        reader.stop()


if __name__ == "__main__":
    main()
