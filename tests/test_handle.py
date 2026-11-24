import json

import pytest

from gesture_game.handle import (
    HandlePacketError,
    HandleReceiver,
    encode_packet,
    parse_packet,
    sequence_is_newer,
)


def packet(**changes):
    payload = {
        "v": 1,
        "device": "handle-01",
        "session": 7,
        "seq": 1,
        "uptime_ms": 100,
        "buttons": 0x11,
        "rssi": -55,
    }
    payload.update(changes)
    return payload


def test_packet_round_trip_and_hmac():
    key = b"a unique test key"
    decoded = parse_packet(
        encode_packet(packet(), key), expected_device="handle-01", key=key
    )
    assert decoded.buttons == 0x11
    assert decoded.rssi == -55

    tampered = json.loads(encode_packet(packet(), key))
    tampered["buttons"] = 0
    with pytest.raises(HandlePacketError, match="authentication failed"):
        parse_packet(json.dumps(tampered).encode(), expected_device="handle-01", key=key)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"buttons": 32}, "buttons"),
        ({"buttons": True}, "buttons"),
        ({"device": "another-handle"}, "unconfigured"),
        ({"extra": 1}, "unknown fields"),
        ({"v": 2}, "v must"),
    ],
)
def test_packet_rejects_invalid_data(change, message):
    with pytest.raises(HandlePacketError, match=message):
        parse_packet(encode_packet(packet(**change)), expected_device="handle-01")


def test_sequence_order_handles_wraparound():
    assert sequence_is_newer(11, 10)
    assert not sequence_is_newer(10, 10)
    assert not sequence_is_newer(9, 10)
    assert sequence_is_newer(0, 0xFFFFFFFF)


def test_receiver_activation_duplicate_filter_and_watchdog():
    now = [10.0]
    receiver = HandleReceiver(
        enabled=True,
        bind_host="127.0.0.1",
        port=0,
        device_id="handle-01",
        activation_packets=2,
        timeout_ms=250,
        clock=lambda: now[0],
    )

    receiver.receive_datagram(encode_packet(packet(seq=1)), ("192.0.2.2", 1234))
    assert receiver.snapshot()["link"] == "CONNECTING"
    assert receiver.snapshot()["buttons"] == 0

    receiver.receive_datagram(encode_packet(packet(seq=2)), ("192.0.2.2", 1234))
    assert receiver.snapshot()["link"] == "ACTIVE"
    assert receiver.snapshot()["buttons"] == 0x11

    now[0] += 0.1
    receiver.receive_datagram(encode_packet(packet(seq=2, buttons=0)), ("192.0.2.2", 1234))
    assert receiver.snapshot()["duplicate_packets"] == 1
    assert receiver.snapshot()["buttons"] == 0x11

    now[0] += 0.151
    assert receiver.expire_if_stale()
    assert receiver.snapshot()["link"] == "STALE"
    assert receiver.snapshot()["buttons"] == 0

    receiver.receive_datagram(encode_packet(packet(seq=3)), ("192.0.2.2", 1234))
    assert receiver.snapshot()["link"] == "CONNECTING"
    assert receiver.snapshot()["buttons"] == 0


def test_new_device_session_cannot_inherit_held_buttons():
    receiver = HandleReceiver(
        enabled=True,
        bind_host="127.0.0.1",
        port=0,
        device_id="handle-01",
        activation_packets=1,
    )
    receiver.receive_datagram(encode_packet(packet(session=1, buttons=0x1F)), ("127.0.0.1", 1))
    assert receiver.snapshot()["buttons"] == 0x1F
    receiver.activation_packets = 2
    receiver.receive_datagram(encode_packet(packet(session=2, seq=0)), ("127.0.0.1", 1))
    assert receiver.snapshot()["link"] == "CONNECTING"
    assert receiver.snapshot()["buttons"] == 0
