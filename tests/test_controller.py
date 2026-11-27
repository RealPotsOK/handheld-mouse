import pytest
from fastapi.testclient import TestClient

from gesture_game.app import create_app
from gesture_game.config import Settings
from gesture_game.controller import (
    FRAME_SIZE,
    ControllerFrame,
    ControllerFrameError,
    ControllerState,
    FrameParser,
    SerialControllerReader,
    crc8,
    decode_payload,
    encode_frame,
)


def frame(sequence=1, device_us=5_000, angle=(0, 0, 0), buttons=0, **changes):
    values = {
        "buttons": buttons,
        "still": False,
        "imu_ready": True,
        "sequence": sequence,
        "device_us": device_us,
        "angle_mdeg": angle,
        "accel_mg": (0, -20, 1010),
    }
    values.update(changes)
    return ControllerFrame(**values)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_crc8_matches_firmware_polynomial():
    assert crc8(b"123456789") == 0xF4  # CRC-8/SMBUS check value


def test_frame_round_trip_and_rejections():
    original = frame(sequence=65_535, device_us=2**32 - 1, angle=(-1, 2**31 - 1, -(2**31)), buttons=0b1010)
    encoded = encode_frame(original)
    assert len(encoded) == FRAME_SIZE
    assert FrameParser().feed(encoded) == [original]

    payload = bytearray(encoded[3:-1])
    payload[0] = 1
    with pytest.raises(ControllerFrameError, match="version"):
        decode_payload(bytes(payload))
    payload[0] = 2
    payload[1] |= 0x10  # SCROLL, the fifth button, is valid.
    assert decode_payload(bytes(payload)).buttons & 0x10
    payload[1] |= 0x20
    with pytest.raises(ControllerFrameError, match="reserved"):
        decode_payload(bytes(payload))


def test_parser_resynchronises_across_noise_split_chunks_and_bad_crc():
    first, second = encode_frame(frame(1)), encode_frame(frame(2, buttons=1))
    corrupt = bytearray(encode_frame(frame(3)))
    corrupt[10] ^= 0xFF
    stream = b"boot text\r\n\xa5" + first + bytes(corrupt) + second
    parser = FrameParser()
    decoded = []
    for index in range(0, len(stream), 7):
        decoded += parser.feed(stream[index : index + 7])
    assert [item.sequence for item in decoded] == [1, 2]
    assert parser.crc_errors >= 1


def test_state_activates_computes_rates_and_expires():
    clock = Clock()
    state = ControllerState(enabled=True, timeout_ms=250, activation_frames=3, clock=clock)
    seen = []
    state.add_listener(lambda item, rates, now: seen.append(rates))

    for index in range(3):
        clock.now += 0.005
        # 50 millidegrees per 5 ms on X is 10 deg/s.
        state.receive(frame(index, device_us=5_000 * index, angle=(50 * index, 0, -25 * index), buttons=1))
    snapshot = state.snapshot()
    assert snapshot["link"] == "ACTIVE"
    assert snapshot["button_states"]["GAZE"] is True
    assert snapshot["gyro_dps"] == [10.0, 0.0, -5.0]
    assert len(seen) == 1  # Listeners only hear active frames.

    clock.now += 0.3
    snapshot = state.snapshot()
    assert snapshot["link"] == "STALE"
    assert snapshot["buttons"] == 0
    assert state.live_frame() is None


def test_state_counts_gaps_ignores_duplicates_and_handles_wraparound():
    state = ControllerState(enabled=True, activation_frames=1, clock=Clock())
    state.receive(frame(65_534, device_us=2**32 - 5_000, angle=(2**31 - 100, 0, 0)))
    state.receive(frame(65_534))  # duplicate
    state.receive(frame(1, device_us=5_000, angle=(-(2**31) + 100, 0, 0)))  # skipped 65535 and 0
    snapshot = state.snapshot()
    assert snapshot["sequence"] == 1
    assert snapshot["sequence_gaps"] == 2
    assert snapshot["gyro_dps"][0] == pytest.approx(20.0)  # 200 mdeg across 10 ms


class FakeSink:
    name = "fake"
    available = True
    unavailable_reason = None


def test_page_and_state_are_served_and_arming_reports_why_it_cannot():
    reader = SerialControllerReader(ControllerState(enabled=False), discover=list)
    app = create_app(Settings(), controller_reader=reader, mouse_sink=FakeSink())
    local = {"base_url": "http://127.0.0.1", "client": ("127.0.0.1", 50000)}
    with TestClient(app, **local) as client:
        page = client.get("/").text
        state = client.get("/api/state").json()
        assert "Arm" in page and f'"{state["page"]}"' in page and "__PAGE_VERSION__" not in page
        assert state["controller"]["link"] == "DISABLED" and state["mouse"]["armed"] is False
        response = client.post("/api/mouse/arm")
        assert response.status_code == 409 and "Connect" in response.json()["detail"]
        assert client.post("/api/mouse/disarm").json()["state"] == "DISARMED"
        assert client.post("/api/controller/recalibrate").status_code == 409


def test_only_a_local_page_can_arm():
    reader = SerialControllerReader(ControllerState(enabled=False), discover=list)
    app = create_app(Settings(), controller_reader=reader, mouse_sink=FakeSink())
    with TestClient(app, base_url="http://example.com") as client:
        assert client.post("/api/mouse/arm").status_code == 403


def test_arm_succeeds_once_the_controller_is_live():
    reader = SerialControllerReader(
        ControllerState(enabled=False, activation_frames=1, clock=Clock()), discover=list
    )
    app = create_app(Settings(), controller_reader=reader, mouse_sink=FakeSink())
    local = {"base_url": "http://127.0.0.1", "client": ("127.0.0.1", 50000)}
    with TestClient(app, **local) as client:
        reader.state.receive(frame(1))
        reader.state.receive(frame(2, device_us=10_000))
        snapshot = client.post("/api/mouse/arm").json()
        assert snapshot["armed"] is True and snapshot["moving"] is False


def test_ble_notification_splits_payloads_and_matches_devices():
    from gesture_game.controller import (
        BLE_SERVICE_UUID,
        ble_device_matches,
        encode_frame,
        split_ble_payloads,
    )

    frames = [
        ControllerFrame(
            buttons=index, still=False, imu_ready=True, sequence=index, device_us=5000 * index,
            angle_mdeg=(index, -index, 0), accel_mg=(0, 0, 1000),
        )
        for index in range(3)
    ]
    payloads = b"".join(encode_frame(frame)[3:-1] for frame in frames)
    assert split_ble_payloads(payloads) == frames
    assert split_ble_payloads(payloads[:40]) == frames[:1]  # A truncated tail is ignored.
    corrupt = bytearray(payloads)
    corrupt[26] = 99  # Unknown version in the second payload.
    assert split_ble_payloads(corrupt) == [frames[0], frames[2]]

    assert ble_device_matches(None, [BLE_SERVICE_UUID.upper()], None)
    assert ble_device_matches("GestureGame-A626", [], None)
    assert not ble_device_matches("Keyboard", [], None)
    assert ble_device_matches("GestureGame-A626", [], "gesturegame-a626")
    assert not ble_device_matches("GestureGame-0001", [BLE_SERVICE_UUID], "GestureGame-A626")


def test_version_3_frames_carry_every_pin_and_mix_with_version_2():
    from gesture_game.controller import PINS_PAYLOAD_SIZE, legacy_pins, pins_down

    pinned = frame(7, pins=(1 << 2) | (1 << 7) | (1 << 10), buttons=0b10001)
    encoded = encode_frame(pinned)
    assert len(encoded) == 4 + PINS_PAYLOAD_SIZE and encoded[3] == 3
    stream = encode_frame(frame(6)) + encoded + encode_frame(frame(8, buttons=0b100))
    decoded = FrameParser().feed(stream)
    assert [item.sequence for item in decoded] == [6, 7, 8]
    assert decoded[1] == pinned and pins_down(decoded[1].pin_mask) == ["D2", "D7", "D10"]
    assert decoded[2].pins is None and decoded[2].pin_mask == legacy_pins(0b100) == 1 << 0  # LEFT: D0


def test_version_3_bluetooth_payloads_and_state_report_pins():
    from gesture_game.controller import split_ble_payloads

    payloads = b"".join(encode_frame(frame(n, pins=1 << 3))[3:-1] for n in (1, 2, 3))
    assert [item.pins for item in split_ble_payloads(payloads)] == [8, 8, 8]
    state = ControllerState(enabled=True, activation_frames=1, clock=Clock())
    state.receive(frame(1, pins=(1 << 3) | (1 << 9), angle=(1500, 0, -250)))
    snapshot = state.snapshot()
    assert snapshot["pins_down"] == ["D3", "D9"] and snapshot["angle_deg"] == [1.5, 0.0, -0.25]
