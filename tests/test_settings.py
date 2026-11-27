import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from gesture_game.app import create_app
from gesture_game.config import Settings
from gesture_game.controller import ControllerState, SerialControllerReader
from gesture_game.user_settings import ControllerSettings, load, save


class FakeSink:
    name = "fake"
    available = True
    unavailable_reason = None


LOCAL = {"base_url": "http://127.0.0.1", "client": ("127.0.0.1", 50000)}


def make_app(tmp_path, **env):
    reader = SerialControllerReader(ControllerState(enabled=False), discover=list)
    return create_app(Settings(data_dir=tmp_path, **env), controller_reader=reader, mouse_sink=FakeSink())


def test_settings_round_trip_and_fill_missing_buttons(tmp_path):
    path = tmp_path / "controller-settings.json"
    settings = ControllerSettings(axis_y="-z", pointer_speed=2.5, x_speed=3.0, buttons={"MOVE": "left_click"},
                                  auto_arm=True)
    assert settings.buttons["GAZE"] == "escape_back"  # Unlisted buttons keep their default.
    save(path, settings)
    loaded, error = load(path, ControllerSettings())
    assert error is None and loaded == settings
    mouse = loaded.mouse_settings()
    assert mouse.axis_y == "-z" and mouse.gain_slow == pytest.approx(15.0) and mouse.axis_gain_x == 3.0
    path.write_text('{"axis_x": "-x", "scroll_speed": 2.0, "scroll_amount": 30, "scroll_tilt": 4}')  # An older file still loads.
    older = load(path, ControllerSettings())[0]
    assert older.axis_x == "-x" and older.z_speed == 1.0 and older.scroll_distance == 1.0


def test_bad_settings_are_rejected_and_a_bad_file_falls_back(tmp_path):
    with pytest.raises(ValidationError):
        ControllerSettings(axis_x="+w")
    with pytest.raises(ValidationError):
        ControllerSettings(buttons={"MOVE": "launch_rocket"})
    with pytest.raises(ValidationError):
        ControllerSettings(pointer_speed=50)
    with pytest.raises(ValidationError):
        ControllerSettings(acceleration=2)
    with pytest.raises(ValidationError):
        ControllerSettings(scroll_axis_x="w")
    with pytest.raises(ValidationError):
        ControllerSettings(pins={"MOVE": "D4"})  # The IMU's bus, not a button pin.
    with pytest.raises(ValidationError):
        ControllerSettings(orient_forward="+z", orient_up="-z")
    with pytest.raises(ValidationError):
        ControllerSettings(orient_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, -1]])  # Left-handed.
    with pytest.raises(ValidationError):
        ControllerSettings(orient_matrix=[[1, 0, 0], [0.5, 1, 0], [0, 0, 1]])  # Not square.
    c, s = 0.866, 0.5
    tilted = ControllerSettings(orient_matrix=[[c, 0, s], [0, 1, 0], [-s, 0, c]])
    assert tilted.mouse_settings().orient_matrix == [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    wired = ControllerSettings(pins={"MOVE": "D2"}, orient_forward="+y", orient_up="-x")
    assert wired.pins["GAZE"] == "D10" and wired.mouse_settings().orient_up == "-x"
    path = tmp_path / "controller-settings.json"
    path.write_text("{not json")
    loaded, error = load(path, ControllerSettings(pointer_speed=3))
    assert loaded.pointer_speed == 3 and "using defaults" in error


def test_page_saves_settings_and_they_load_at_the_next_start(tmp_path):
    with TestClient(make_app(tmp_path), **LOCAL) as client:
        reply = client.get("/api/settings").json()
        assert reply["settings"] == reply["defaults"]
        assert set(reply["labels"]["roles"]) >= {"toggle_move", "none"}
        new = {**reply["settings"], "axis_y": "-y", "scroll_distance": 2.5, "acceleration": 0.25, "scroll_axis_y": "-z", "follow_gravity": False, "orient_forward": "+y", "orient_up": "-x",
               "pins": {**reply["settings"]["pins"], "MOVE": "D2", "SCROLL": "none"}, "auto_arm": True,
               "buttons": {**reply["settings"]["buttons"], "GAZE": "toggle_move", "MOVE": "none"}}
        assert client.put("/api/settings", json=new).status_code == 200
        mouse = client.get("/api/state").json()["mouse"]
        assert mouse["auto_arm"] is True and mouse["buttons"]["GAZE"] == "toggle_move"
        assert mouse["settings"]["axis_y"] == "-y" and mouse["settings"]["scroll_scale"] == pytest.approx(0.05)
        assert mouse["settings"]["acceleration"] == 0.25 and mouse["settings"]["follow_gravity"] is False
        assert mouse["settings"]["scroll_axis_y"] == "-z" and mouse["settings"]["orient_up"] == "-x"
        assert mouse["settings"]["pins"]["MOVE"] == "D2"
        assert client.put("/api/settings", json={**new, "axis_x": "sideways"}).status_code == 422

    saved = json.loads((tmp_path / "controller-settings.json").read_text())
    assert saved["axis_y"] == "-y" and saved["buttons"]["MOVE"] == "none"
    with TestClient(make_app(tmp_path), **LOCAL) as client:  # Restart: the saved file wins.
        assert client.get("/api/settings").json()["settings"] == new
        assert client.get("/api/state").json()["mouse"]["auto_arm"] is True


def test_environment_sets_the_defaults_and_only_a_local_page_can_save(tmp_path):
    app = make_app(tmp_path, mouse_axis_x="-y", mouse_gain=2.0)
    with TestClient(app, base_url="http://example.com") as client:
        reply = client.get("/api/settings").json()
        assert reply["defaults"]["axis_x"] == "-y" and reply["defaults"]["pointer_speed"] == 2.0
        assert client.put("/api/settings", json=reply["settings"]).status_code == 403
