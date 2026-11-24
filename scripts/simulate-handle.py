from __future__ import annotations

import argparse
import secrets
import socket
import time
from pathlib import Path

from gesture_game.handle import PROTOCOL_VERSION, encode_packet


def integer(value: str) -> int:
    return int(value, 0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Send simulated ESP-01S handle heartbeats")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4210)
    parser.add_argument("--device", default="handle-01")
    parser.add_argument("--buttons", type=integer, default=0, help="button mask, e.g. 0x11")
    parser.add_argument("--rssi", type=int, default=-50)
    parser.add_argument("--hz", type=float, default=20.0)
    parser.add_argument("--duration", type=float, default=10.0, help="seconds; 0 runs until Ctrl-C")
    parser.add_argument("--session", type=integer, default=None)
    parser.add_argument("--key-file", type=Path)
    args = parser.parse_args()

    if not 0 <= args.buttons <= 0x1F:
        parser.error("--buttons must be between 0 and 0x1f")
    if args.hz <= 0:
        parser.error("--hz must be greater than zero")
    key = args.key_file.read_bytes().strip() if args.key_file else None
    session = args.session if args.session is not None else secrets.randbits(32)
    sequence = 0
    started = time.monotonic()
    interval = 1 / args.hz
    target = (args.host, args.port)

    print(
        f"Sending device={args.device} session={session} buttons={args.buttons:#04x} "
        f"to {args.host}:{args.port} at {args.hz:g} Hz"
    )
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            while args.duration == 0 or time.monotonic() - started < args.duration:
                payload = {
                    "v": PROTOCOL_VERSION,
                    "device": args.device,
                    "session": session,
                    "seq": sequence,
                    "uptime_ms": int((time.monotonic() - started) * 1000),
                    "buttons": args.buttons,
                    "rssi": args.rssi,
                }
                sender.sendto(encode_packet(payload, key), target)
                sequence = (sequence + 1) & 0xFFFFFFFF
                time.sleep(interval)
    except KeyboardInterrupt:
        pass
    print(f"Stopped after {sequence} packets. The receiver should become STALE within 250 ms.")


if __name__ == "__main__":
    main()
