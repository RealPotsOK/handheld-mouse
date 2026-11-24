import asyncio

import pytest

from gesture_game.keyboard_output import (
    GameInputState,
    KeyboardControlError,
    KeyboardController,
    validate_mapping,
)


class FakeHandle:
    def __init__(self):
        self.state = {"link": "ACTIVE", "buttons": 0}

    def snapshot(self):
        return dict(self.state)


class RecordingSink:
    name = "recording"
    available = True
    unavailable_reason = None

    def __init__(self):
        self.events = []

    def key_down(self, key):
        self.events.append(("down", key))

    def key_up(self, key):
        self.events.append(("up", key))


def test_game_input_leases_reject_old_sequences_and_expire():
    now = [10.0]
    game = GameInputState(timeout_ms=250, clock=lambda: now[0])
    assert game.update_focus("page-1", 1, True)
    assert game.update_intent("page-1", 1, True)
    assert not game.update_intent("page-1", 1, False)
    assert game.snapshot()["forward_active"]

    now[0] += 0.251
    snapshot = game.snapshot()
    assert not snapshot["focus_active"]
    assert not snapshot["forward_active"]

    assert game.update_focus("page-2", 0, True)
    assert not game.snapshot()["forward_active"]


def test_arm_requires_active_handle_and_released_buttons():
    handle = FakeHandle()
    control = KeyboardController(handle, RecordingSink())

    handle.state["link"] = "STALE"
    with pytest.raises(KeyboardControlError, match="ACTIVE"):
        control.arm()

    handle.state.update(link="ACTIVE", buttons=0x01)
    with pytest.raises(KeyboardControlError, match="Release all"):
        control.arm()

    handle.state["buttons"] = 0
    control.arm()
    assert control.snapshot()["state"] == "ARMED"


def test_button_transitions_and_stale_link_release_every_key():
    async def scenario():
        handle = FakeHandle()
        sink = RecordingSink()
        control = KeyboardController(handle, sink, poll_interval=0.001)
        await control.start()
        control.arm()

        handle.state["buttons"] = 0x03
        await asyncio.sleep(0.01)
        assert control.snapshot()["pressed_keys"] == ["1", "2"]

        handle.state["buttons"] = 0x02
        await asyncio.sleep(0.01)
        assert ("up", "1") in sink.events
        assert control.snapshot()["pressed_keys"] == ["2"]

        handle.state["link"] = "STALE"
        await asyncio.sleep(0.01)
        snapshot = control.snapshot()
        assert snapshot["state"] == "FAULT"
        assert snapshot["pressed_keys"] == []
        assert ("up", "2") in sink.events
        await control.stop()

    asyncio.run(scenario())


def test_stop_releases_a_held_key():
    async def scenario():
        handle = FakeHandle()
        sink = RecordingSink()
        control = KeyboardController(handle, sink, poll_interval=0.001)
        await control.start()
        control.arm()
        handle.state["buttons"] = 0x04
        await asyncio.sleep(0.01)
        await control.stop()
        assert sink.events[-1] == ("up", "3")
        assert control.snapshot()["pressed_keys"] == []

    asyncio.run(scenario())


def test_forward_lease_holds_w_and_releases_without_disarming():
    async def scenario():
        now = [20.0]
        handle = FakeHandle()
        game = GameInputState(timeout_ms=250, clock=lambda: now[0])
        sink = RecordingSink()
        control = KeyboardController(
            handle, sink, game_input=game, poll_interval=0.001
        )
        game.update_focus("page", 1, True)
        game.update_intent("page", 1, False)
        await control.start()
        control.arm()

        game.update_intent("page", 2, True)
        await asyncio.sleep(0.01)
        assert control.snapshot()["pressed_keys"] == ["w"]

        now[0] += 0.251
        game.update_focus("page", 2, True)
        await asyncio.sleep(0.01)
        snapshot = control.snapshot()
        assert snapshot["state"] == "ARMED"
        assert snapshot["pressed_keys"] == []
        assert ("up", "w") in sink.events
        await control.stop()

    asyncio.run(scenario())


def test_focus_lease_loss_faults_and_releases_output():
    async def scenario():
        now = [30.0]
        handle = FakeHandle()
        game = GameInputState(timeout_ms=250, clock=lambda: now[0])
        sink = RecordingSink()
        control = KeyboardController(
            handle, sink, game_input=game, poll_interval=0.001
        )
        game.update_focus("page", 1, True)
        game.update_intent("page", 1, False)
        await control.start()
        control.arm()
        handle.state["buttons"] = 0x01
        await asyncio.sleep(0.01)
        assert control.snapshot()["pressed_keys"] == ["1"]

        now[0] += 0.251
        await asyncio.sleep(0.01)
        snapshot = control.snapshot()
        assert snapshot["state"] == "FAULT"
        assert snapshot["pressed_keys"] == []
        assert "focus lease" in snapshot["last_error"]
        await control.stop()

    asyncio.run(scenario())


def test_mapping_is_allowlisted_and_cannot_change_while_armed():
    assert validate_mapping({"F1": "Space", "F2": "A", "F3": "left"}) == {
        "F1": "space",
        "F2": "a",
        "F3": "left",
    }
    with pytest.raises(KeyboardControlError, match="Unsupported"):
        validate_mapping({"F1": "command", "F2": "2", "F3": "3"})

    control = KeyboardController(FakeHandle(), RecordingSink())
    control.arm()
    with pytest.raises(KeyboardControlError, match="Disarm"):
        control.set_mapping({"F1": "space", "F2": "2", "F3": "3"})
