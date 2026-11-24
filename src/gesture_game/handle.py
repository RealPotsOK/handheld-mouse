from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = 1
BUTTON_MASK = 0x1F
UINT32_MASK = 0xFFFFFFFF
REQUIRED_FIELDS = {"v", "device", "session", "seq", "uptime_ms", "buttons"}
OPTIONAL_FIELDS = {"rssi", "auth"}
SIGNED_FIELDS = ("v", "device", "session", "seq", "uptime_ms", "buttons", "rssi")


class HandlePacketError(ValueError):
    """A datagram is not a valid handle protocol packet."""


@dataclass(frozen=True)
class HandlePacket:
    version: int
    device: str
    session: int
    sequence: int
    uptime_ms: int
    buttons: int
    rssi: int | None = None


def _canonical_payload(payload: Mapping[str, Any]) -> bytes:
    signed = {name: payload[name] for name in SIGNED_FIELDS if name in payload}
    return json.dumps(signed, sort_keys=True, separators=(",", ":")).encode("utf-8")


def encode_packet(payload: Mapping[str, Any], key: bytes | None = None) -> bytes:
    """Encode a simulator/firmware packet using the protocol's canonical HMAC form."""
    packet = dict(payload)
    packet.pop("auth", None)
    if key is not None:
        packet["auth"] = hmac.new(key, _canonical_payload(packet), hashlib.sha256).hexdigest()
    return json.dumps(packet, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _require_int(payload: Mapping[str, Any], name: str, low: int, high: int) -> int:
    value = payload.get(name)
    if type(value) is not int or not low <= value <= high:
        raise HandlePacketError(f"{name} must be an integer from {low} to {high}")
    return value


def parse_packet(
    data: bytes,
    *,
    expected_device: str,
    key: bytes | None = None,
    max_bytes: int = 512,
) -> HandlePacket:
    if not data or len(data) > max_bytes:
        raise HandlePacketError(f"packet size must be 1 to {max_bytes} bytes")
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HandlePacketError("packet must be UTF-8 JSON") from error
    if not isinstance(payload, dict):
        raise HandlePacketError("packet must be a JSON object")

    fields = set(payload)
    missing = REQUIRED_FIELDS - fields
    unknown = fields - REQUIRED_FIELDS - OPTIONAL_FIELDS
    if missing:
        raise HandlePacketError(f"missing fields: {', '.join(sorted(missing))}")
    if unknown:
        raise HandlePacketError(f"unknown fields: {', '.join(sorted(unknown))}")

    version = _require_int(payload, "v", PROTOCOL_VERSION, PROTOCOL_VERSION)
    device = payload.get("device")
    if not isinstance(device, str) or not 1 <= len(device) <= 64:
        raise HandlePacketError("device must be a string of 1 to 64 characters")
    if device != expected_device:
        raise HandlePacketError("packet is from an unconfigured device")

    session = _require_int(payload, "session", 0, UINT32_MASK)
    sequence = _require_int(payload, "seq", 0, UINT32_MASK)
    uptime_ms = _require_int(payload, "uptime_ms", 0, (1 << 53) - 1)
    buttons = _require_int(payload, "buttons", 0, BUTTON_MASK)
    rssi = None
    if "rssi" in payload:
        rssi = _require_int(payload, "rssi", -127, 0)

    supplied = payload.get("auth")
    if "auth" in payload and (not isinstance(supplied, str) or len(supplied) != 64):
        raise HandlePacketError("auth must be a 64-character HMAC-SHA256 hex digest")
    if key is not None:
        if not isinstance(supplied, str) or len(supplied) != 64:
            raise HandlePacketError("auth must be a 64-character HMAC-SHA256 hex digest")
        expected = hmac.new(key, _canonical_payload(payload), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied.lower(), expected):
            raise HandlePacketError("packet authentication failed")

    return HandlePacket(version, device, session, sequence, uptime_ms, buttons, rssi)


def sequence_is_newer(sequence: int, previous: int) -> bool:
    difference = (sequence - previous) & UINT32_MASK
    return 0 < difference < 0x80000000


class _HandleDatagramProtocol(asyncio.DatagramProtocol):
    def __init__(self, receiver: HandleReceiver) -> None:
        self.receiver = receiver

    def datagram_received(self, data: bytes, address: tuple[str, int]) -> None:
        self.receiver.receive_datagram(data, address)

    def error_received(self, error: Exception) -> None:
        self.receiver.note_transport_error(error)


class HandleReceiver:
    def __init__(
        self,
        *,
        enabled: bool,
        bind_host: str,
        port: int,
        device_id: str,
        timeout_ms: int = 250,
        activation_packets: int = 3,
        key_file: Path | None = None,
        max_packet_bytes: int = 512,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.enabled = enabled
        self.bind_host = bind_host
        self.port = port
        self.device_id = device_id
        self.timeout_ms = timeout_ms
        self.activation_packets = activation_packets
        self.key_file = key_file
        self.max_packet_bytes = max_packet_bytes
        self.clock = clock

        self._transport: asyncio.DatagramTransport | None = None
        self._watchdog: asyncio.Task[None] | None = None
        self._key: bytes | None = None
        self._link = "DISABLED" if not enabled else "STARTING"
        self._buttons = 0
        self._session: int | None = None
        self._sequence: int | None = None
        self._last_received: float | None = None
        self._source: str | None = None
        self._activation_count = 0
        self._valid_packets = 0
        self._invalid_packets = 0
        self._duplicate_packets = 0
        self._sequence_gaps = 0
        self._rssi: int | None = None
        self._last_error: str | None = None
        self._bound_host: str | None = None
        self._bound_port: int | None = None

    async def start(self) -> None:
        if not self.enabled:
            return
        try:
            if self.key_file is not None:
                self._key = self.key_file.read_bytes().strip()
                if len(self._key) < 16:
                    raise ValueError("handle key must contain at least 16 bytes")
            loop = asyncio.get_running_loop()
            transport, _ = await loop.create_datagram_endpoint(
                lambda: _HandleDatagramProtocol(self),
                local_addr=(self.bind_host, self.port),
            )
            self._transport = transport
            address = transport.get_extra_info("sockname")
            self._bound_host, self._bound_port = str(address[0]), int(address[1])
            self._link = "LISTENING"
            self._last_error = None
            self._watchdog = asyncio.create_task(
                self._watchdog_loop(), name="esp01s-handle-watchdog"
            )
        except (OSError, ValueError) as error:
            self._link = "FAULT"
            self._buttons = 0
            self._last_error = str(error)

    async def stop(self) -> None:
        self._buttons = 0
        if self._watchdog is not None:
            self._watchdog.cancel()
            try:
                await self._watchdog
            except asyncio.CancelledError:
                pass
            self._watchdog = None
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        if self.enabled:
            self._link = "STOPPED"

    async def _watchdog_loop(self) -> None:
        interval = min(0.05, max(0.01, self.timeout_ms / 4000))
        while True:
            await asyncio.sleep(interval)
            self.expire_if_stale()

    def receive_datagram(self, data: bytes, address: tuple[str, int]) -> None:
        if not self.enabled:
            return
        try:
            packet = parse_packet(
                data,
                expected_device=self.device_id,
                key=self._key,
                max_bytes=self.max_packet_bytes,
            )
        except HandlePacketError as error:
            self._invalid_packets += 1
            self._last_error = str(error)
            return

        now = self.clock()
        if packet.session != self._session:
            self._session = packet.session
            self._sequence = None
            self._activation_count = 0
            self._buttons = 0
            self._link = "CONNECTING"

        if self._sequence is not None:
            if not sequence_is_newer(packet.sequence, self._sequence):
                self._duplicate_packets += 1
                return
            difference = (packet.sequence - self._sequence) & UINT32_MASK
            if difference > 1:
                self._sequence_gaps += difference - 1

        self._sequence = packet.sequence
        self._last_received = now
        self._source = f"{address[0]}:{address[1]}"
        self._valid_packets += 1
        self._activation_count += 1
        self._rssi = packet.rssi
        self._last_error = None

        if self._activation_count >= self.activation_packets:
            self._link = "ACTIVE"
            self._buttons = packet.buttons
        else:
            self._link = "CONNECTING"
            self._buttons = 0

    def expire_if_stale(self, now: float | None = None) -> bool:
        current = self.clock() if now is None else now
        if self._last_received is None or self._link not in {"ACTIVE", "CONNECTING"}:
            return False
        if (current - self._last_received) * 1000 <= self.timeout_ms:
            return False
        self._link = "STALE"
        self._buttons = 0
        self._activation_count = 0
        return True

    def note_transport_error(self, error: Exception) -> None:
        self._link = "FAULT"
        self._buttons = 0
        self._activation_count = 0
        self._last_error = str(error)

    def snapshot(self) -> dict[str, Any]:
        age_ms = None
        if self._last_received is not None:
            age_ms = max(0.0, (self.clock() - self._last_received) * 1000)
        return {
            "enabled": self.enabled,
            "link": self._link,
            "device": self.device_id,
            "source": self._source,
            "session": self._session,
            "sequence": self._sequence,
            "buttons": self._buttons,
            "button_states": {
                "F1": bool(self._buttons & 0x01),
                "F2": bool(self._buttons & 0x02),
                "F3": bool(self._buttons & 0x04),
                "F4": bool(self._buttons & 0x08),
                "T": bool(self._buttons & 0x10),
            },
            "packet_age_ms": round(age_ms, 1) if age_ms is not None else None,
            "rssi": self._rssi,
            "valid_packets": self._valid_packets,
            "invalid_packets": self._invalid_packets,
            "duplicate_packets": self._duplicate_packets,
            "sequence_gaps": self._sequence_gaps,
            "activation_progress": min(self._activation_count, self.activation_packets),
            "activation_required": self.activation_packets,
            "authenticated": self._key is not None,
            "bind_host": self._bound_host,
            "port": self._bound_port,
            "timeout_ms": self.timeout_ms,
            "last_error": self._last_error,
        }

