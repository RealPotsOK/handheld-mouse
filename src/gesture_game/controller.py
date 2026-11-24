"""Handheld IMU + button controller (XIAO ESP32S3 + MPU-6050).

The firmware in button-handler/firmware/XIAO_ESP32S3_Controller sends 26-byte payloads over
USB serial (wrapped in a small frame) and over Bluetooth LE (one to four payloads per
notification). This module decodes both, tracks link health, and keeps the latest controller
state for the dashboard and the pointer fusion.
"""

from __future__ import annotations

import struct
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

PROTOCOL_VERSION = 2
PAYLOAD_SIZE = 26
SYNC = b"\xa5\x5a"
FRAME_SIZE = len(SYNC) + 1 + PAYLOAD_SIZE + 1
ESPRESSIF_USB_VID = 0x303A
BUTTON_NAMES = ("GAZE", "MOVE", "LEFT", "RIGHT", "SCROLL")  # Flag bits 0-4.
BLE_SERVICE_UUID = "aa790001-3603-46dd-97fa-1a24bf51fa5d"
BLE_INPUT_UUID = "aa790002-3603-46dd-97fa-1a24bf51fa5d"
BLE_COMMAND_UUID = "aa790003-3603-46dd-97fa-1a24bf51fa5d"
BLE_STATUS_UUID = "aa790004-3603-46dd-97fa-1a24bf51fa5d"
BLE_NAME_PREFIX = "GestureGame-"
FLAG_STILL = 0x40
FLAG_IMU_READY = 0x80
UINT16 = 1 << 16
UINT32 = 1 << 32
_PAYLOAD = struct.Struct("<BBHI3i3h")


class ControllerFrameError(ValueError):
    """Bytes are not a valid controller payload."""


@dataclass(frozen=True)
class ControllerFrame:
    buttons: int
    still: bool
    imu_ready: bool
    sequence: int
    device_us: int
    angle_mdeg: tuple[int, int, int]
    accel_mg: tuple[int, int, int]


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def decode_payload(payload: bytes) -> ControllerFrame:
    if len(payload) != PAYLOAD_SIZE:
        raise ControllerFrameError(f"payload must be {PAYLOAD_SIZE} bytes")
    version, flags, sequence, device_us, *values = _PAYLOAD.unpack(payload)
    if version != PROTOCOL_VERSION:
        raise ControllerFrameError(f"unsupported protocol version {version}")
    if flags & 0x20:
        raise ControllerFrameError("reserved flag bits are set")
    return ControllerFrame(
        buttons=flags & 0x1F,
        still=bool(flags & FLAG_STILL),
        imu_ready=bool(flags & FLAG_IMU_READY),
        sequence=sequence,
        device_us=device_us,
        angle_mdeg=tuple(values[:3]),
        accel_mg=tuple(values[3:]),
    )


def encode_frame(frame: ControllerFrame) -> bytes:
    """Encode a serial frame exactly as the firmware does (used by tests and simulators)."""
    flags = (
        frame.buttons
        | (FLAG_STILL if frame.still else 0)
        | (FLAG_IMU_READY if frame.imu_ready else 0)
    )
    wrapped = [((value + (1 << 31)) % UINT32) - (1 << 31) for value in frame.angle_mdeg]
    payload = _PAYLOAD.pack(
        PROTOCOL_VERSION,
        flags,
        frame.sequence % UINT16,
        frame.device_us % UINT32,
        *wrapped,
        *frame.accel_mg,
    )
    body = bytes([PAYLOAD_SIZE]) + payload
    return SYNC + body + bytes([crc8(body)])


class FrameParser:
    """Reassemble frames from an arbitrary byte stream, resynchronising after noise."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self.crc_errors = 0
        self.invalid_frames = 0
        self.skipped_bytes = 0

    def feed(self, data: bytes) -> list[ControllerFrame]:
        self._buffer.extend(data)
        frames: list[ControllerFrame] = []
        while True:
            start = self._buffer.find(SYNC)
            if start < 0:
                # Keep a trailing 0xA5 in case the next chunk starts with 0x5A.
                keep = 1 if self._buffer[-1:] == SYNC[:1] else 0
                self.skipped_bytes += len(self._buffer) - keep
                del self._buffer[: len(self._buffer) - keep]
                return frames
            if start:
                self.skipped_bytes += start
                del self._buffer[:start]
            if len(self._buffer) < FRAME_SIZE:
                return frames
            body = bytes(self._buffer[2 : FRAME_SIZE - 1])
            if body[0] != PAYLOAD_SIZE or crc8(body) != self._buffer[FRAME_SIZE - 1]:
                self.crc_errors += 1
                del self._buffer[:1]
                continue
            try:
                frames.append(decode_payload(body[1:]))
            except ControllerFrameError:
                self.invalid_frames += 1
                del self._buffer[:1]
                continue
            del self._buffer[:FRAME_SIZE]


def _signed_delta(current: int, previous: int, modulus: int) -> int:
    return ((current - previous + modulus // 2) % modulus) - modulus // 2


FrameListener = Callable[[ControllerFrame, tuple[float, float, float] | None, float], None]


class ControllerState:
    """Latest controller input plus link health. Thread safe."""

    def __init__(
        self,
        *,
        enabled: bool,
        timeout_ms: int = 250,
        activation_frames: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.enabled = enabled
        self.timeout_ms = timeout_ms
        self.activation_frames = activation_frames
        self.clock = clock
        self._lock = threading.Lock()
        self._listeners: list[FrameListener] = []
        self._link = "SEARCHING" if enabled else "DISABLED"
        self._port: str | None = None
        self._frame: ControllerFrame | None = None
        self._rates: tuple[float, float, float] | None = None
        self._last_received: float | None = None
        self._activation = 0
        self._frames = 0
        self._sequence_gaps = 0
        self._rate_hz: float | None = None
        self._rate_window: tuple[float, int] | None = None
        self._last_error: str | None = None

    def add_listener(self, listener: FrameListener) -> None:
        self._listeners.append(listener)

    def set_link(self, link: str, *, port: str | None = None, error: str | None = None) -> None:
        with self._lock:
            self._link = link
            if port is not None or link in {"SEARCHING", "DISABLED"}:
                self._port = port
            self._last_error = error
            if link != "ACTIVE":
                self._rate_window = None
                self._rate_hz = None
                self._activation = 0
                self._frame = None
                self._rates = None

    def receive(self, frame: ControllerFrame) -> None:
        now = self.clock()
        with self._lock:
            previous = self._frame
            rates = None
            if previous is not None:
                advance = _signed_delta(frame.sequence, previous.sequence, UINT16)
                if advance <= 0:
                    return
                if self._link == "ACTIVE":  # Ignore the backlog flushed while connecting.
                    self._sequence_gaps += advance - 1
                elapsed_us = _signed_delta(frame.device_us, previous.device_us, UINT32)
                if 0 < elapsed_us <= 100_000:
                    seconds = elapsed_us / 1e6
                    rates = tuple(
                        _signed_delta(a, b, UINT32) / 1000 / seconds
                        for a, b in zip(frame.angle_mdeg, previous.angle_mdeg, strict=True)
                    )
            self._frame = frame
            self._rates = rates  # type: ignore[assignment]
            self._last_received = now
            self._frames += 1
            if self._rate_window is None:
                self._rate_window = (now, self._frames)
            elif now - self._rate_window[0] >= 1.0:
                self._rate_hz = (self._frames - self._rate_window[1]) / (now - self._rate_window[0])
                self._rate_window = (now, self._frames)
            self._activation = min(self._activation + 1, self.activation_frames)
            self._link = "ACTIVE" if self._activation >= self.activation_frames else "CONNECTING"
            self._last_error = None
            active = self._link == "ACTIVE"
        if active:
            for listener in self._listeners:
                listener(frame, rates, now)

    def expire_if_stale(self, now: float | None = None) -> bool:
        current = self.clock() if now is None else now
        with self._lock:
            if self._link not in {"ACTIVE", "CONNECTING"} or self._last_received is None:
                return False
            if (current - self._last_received) * 1000 <= self.timeout_ms:
                return False
            self._link = "STALE"
            self._activation = 0
            self._frame = None
            self._rates = None
            return True

    def live_frame(self) -> ControllerFrame | None:
        """The latest frame if the link is active and fresh, else None (buttons released)."""
        self.expire_if_stale()
        with self._lock:
            return self._frame if self._link == "ACTIVE" else None

    def snapshot(self) -> dict[str, Any]:
        self.expire_if_stale()
        with self._lock:
            frame = self._frame if self._link == "ACTIVE" else None
            age_ms = None
            if self._last_received is not None:
                age_ms = round(max(0.0, (self.clock() - self._last_received) * 1000), 1)
            buttons = frame.buttons if frame else 0
            return {
                "enabled": self.enabled,
                "link": self._link,
                "port": self._port,
                "buttons": buttons,
                "button_states": {
                    name: bool(buttons & (1 << index)) for index, name in enumerate(BUTTON_NAMES)
                },
                "imu_ready": frame.imu_ready if frame else False,
                "still": frame.still if frame else False,
                "gyro_dps": [round(rate, 1) for rate in self._rates]
                if frame and self._rates
                else None,
                "accel_g": [round(value / 1000, 3) for value in frame.accel_mg] if frame else None,
                "sequence": frame.sequence if frame else None,
                "frame_age_ms": age_ms,
                "frame_rate_hz": round(self._rate_hz, 1) if self._rate_hz else None,
                "frames": self._frames,
                "sequence_gaps": self._sequence_gaps,
                "timeout_ms": self.timeout_ms,
                "last_error": self._last_error,
            }


def find_controller_ports() -> list[str]:
    from serial.tools import list_ports

    # On macOS each device appears as /dev/cu.* and /dev/tty.*; cu does not wait for carrier.
    return sorted(
        port.device
        for port in list_ports.comports()
        if port.vid == ESPRESSIF_USB_VID and not port.device.startswith("/dev/tty.")
    )


class SerialControllerReader:
    """Background thread that keeps a USB serial controller connected and decoded."""

    def __init__(
        self,
        state: ControllerState,
        *,
        port: str | None = None,
        retry_s: float = 1.0,
        discover: Callable[[], Iterable[str]] = find_controller_ports,
    ) -> None:
        self.state = state
        self.port = port
        self.retry_s = retry_s
        self.discover = discover
        self.parser = FrameParser()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._serial: Any = None
        self._write_lock = threading.Lock()

    def start(self) -> None:
        if not self.state.enabled or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="usb-controller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        if self.state.enabled:
            self.state.set_link("STOPPED")

    def recalibrate(self) -> bool:
        with self._write_lock:
            if self._serial is None:
                return False
            try:
                self._serial.write(b"R")
                return True
            except Exception:  # noqa: BLE001 - serial errors vary by platform
                return False

    def _run(self) -> None:
        import serial

        while not self._stop.is_set():
            candidates = [self.port] if self.port else list(self.discover())
            if not candidates:
                self.state.set_link("SEARCHING", error="No ESP32 USB controller found")
                self._stop.wait(self.retry_s)
                continue
            device = candidates[0]
            try:
                connection = serial.Serial(device, 115200, timeout=0.05)
            except (serial.SerialException, OSError) as error:
                self.state.set_link("SEARCHING", error=str(error))
                self._stop.wait(self.retry_s)
                continue
            with self._write_lock:
                self._serial = connection
            self.state.set_link("CONNECTING", port=device)
            try:
                while not self._stop.is_set():
                    data = connection.read(connection.in_waiting or 1)
                    for frame in self.parser.feed(data):
                        self.state.receive(frame)
                    self.state.expire_if_stale()
            except (serial.SerialException, OSError) as error:
                self.state.set_link("SEARCHING", error=f"Controller disconnected: {error}")
            finally:
                with self._write_lock:
                    self._serial = None
                connection.close()
            self._stop.wait(self.retry_s)


def split_ble_payloads(data: bytes | bytearray) -> list[ControllerFrame]:
    """Decode a BLE notification: whole 26-byte payloads back to back; bad ones are skipped."""
    frames = []
    for offset in range(0, len(data) - PAYLOAD_SIZE + 1, PAYLOAD_SIZE):
        try:
            frames.append(decode_payload(bytes(data[offset : offset + PAYLOAD_SIZE])))
        except ControllerFrameError:
            continue
    return frames


def ble_device_matches(name: str | None, service_uuids: Iterable[str], wanted: str | None) -> bool:
    """A GestureGame controller, or the specific one named or addressed by ``wanted``."""
    if wanted:
        return (name or "").lower() == wanted.lower()
    uuids = {uuid.lower() for uuid in service_uuids}
    return BLE_SERVICE_UUID in uuids or (name or "").startswith(BLE_NAME_PREFIX)


class BleControllerReader:
    """Background thread that keeps a Bluetooth LE controller connected and decoded.

    On macOS the launching app (Terminal, for example) needs Bluetooth permission; without it
    the operating system stops the process as soon as Bluetooth is used.
    """

    def __init__(
        self,
        state: ControllerState,
        *,
        name: str | None = None,
        address: str | None = None,
        retry_s: float = 1.0,
        scan_s: float = 5.0,
    ) -> None:
        self.state = state
        self.name = name
        self.address = address
        self.retry_s = retry_s
        self.scan_s = scan_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: Any = None
        self._client: Any = None

    def start(self) -> None:
        if not self.state.enabled or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ble-controller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.scan_s + 3)
            self._thread = None
        if self.state.enabled:
            self.state.set_link("STOPPED")

    def recalibrate(self) -> bool:
        import asyncio

        client, loop = self._client, self._loop
        if client is None or loop is None or not client.is_connected:
            return False
        future = asyncio.run_coroutine_threadsafe(
            client.write_gatt_char(BLE_COMMAND_UUID, b"R", response=True), loop
        )
        try:
            future.result(timeout=2)
            return True
        except Exception:  # noqa: BLE001 - Bluetooth errors vary by platform
            return False

    def _run(self) -> None:
        import asyncio

        try:
            asyncio.run(self._main())
        except Exception as error:  # noqa: BLE001
            self.state.set_link("FAULT", error=f"Bluetooth failed: {error}")

    async def _main(self) -> None:
        import asyncio

        from bleak import BleakClient, BleakScanner
        from bleak.exc import BleakError

        self._loop = asyncio.get_running_loop()
        while not self._stop.is_set():
            self.state.set_link("SEARCHING", error="Scanning for a GestureGame Bluetooth controller")
            try:
                if self.address:
                    device = await BleakScanner.find_device_by_address(self.address, timeout=self.scan_s)
                else:
                    device = await BleakScanner.find_device_by_filter(
                        lambda found, adv: ble_device_matches(
                            found.name or adv.local_name, adv.service_uuids, self.name
                        ),
                        timeout=self.scan_s,
                    )
            except (BleakError, OSError) as error:
                self.state.set_link("SEARCHING", error=f"Bluetooth unavailable: {error}")
                await asyncio.sleep(self.retry_s)
                continue
            if device is None:
                continue
            label = f"Bluetooth {device.name or device.address}"
            try:
                async with BleakClient(device, timeout=10) as client:
                    self._client = client
                    try:
                        status = bytes(await client.read_gatt_char(BLE_STATUS_UUID)).decode()
                        label = f"{label} ({status})"
                    except (BleakError, OSError, UnicodeDecodeError):
                        pass  # Older firmware has no status characteristic.
                    self.state.set_link("CONNECTING", port=label)

                    def on_notify(_sender: Any, data: bytearray) -> None:
                        for frame in split_ble_payloads(data):
                            self.state.receive(frame)

                    await client.start_notify(BLE_INPUT_UUID, on_notify)
                    while client.is_connected and not self._stop.is_set():
                        await asyncio.sleep(0.05)
                        self.state.expire_if_stale()
                    if not client.is_connected:
                        self.state.set_link("SEARCHING", error=f"{label} disconnected")
            except (TimeoutError, BleakError, OSError) as error:
                self.state.set_link("SEARCHING", error=f"{label}: {error}")
            finally:
                self._client = None
            if not self._stop.is_set():
                await asyncio.sleep(self.retry_s)
