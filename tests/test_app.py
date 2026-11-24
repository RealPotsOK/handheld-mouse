import json
import time
from uuid import uuid4

import cv2
import numpy as np
from fastapi.testclient import TestClient

from gesture_game.app import create_app
from gesture_game.config import Settings


def test_health_and_dashboard_without_camera(tmp_path):
    app = create_app(Settings(data_dir=tmp_path), start_pipeline=False)
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["service"] == "STARTING"
        assert response.json()["handle"]["link"] == "DISABLED"
        assert response.json()["keyboard"]["state"] == "DISARMED"
        assert not response.json()["keyboard"]["available"]
        dashboard = client.get("/")
        assert dashboard.status_code == 200
        assert "GestureGame Control Center" in dashboard.text
        for route in ("/camera", "/controller", "/mouse", "/keyboard", "/gestures", "/calibrate"):
            page = client.get(route)
            assert page.status_code == 200 and '<div id="root">' in page.text
        studio = client.get("/studio")
        assert studio.status_code == 200 and 'id="gestureScreen"' in studio.text
        gaze = client.get("/api/gaze/model").json()
        assert gaze["saved"] is False and gaze["matches_displays"] is False
        assert client.get("/api/state").json()["face_tracking"] is False


def test_handle_listener_lifecycle(tmp_path, monkeypatch):
    class FakeTransport:
        def get_extra_info(self, name):
            assert name == "sockname"
            return ("127.0.0.1", 4210)

        def close(self):
            pass

    async def create_datagram_endpoint(_loop, protocol_factory, **_kwargs):
        return FakeTransport(), protocol_factory()

    monkeypatch.setattr("asyncio.BaseEventLoop.create_datagram_endpoint", create_datagram_endpoint)
    settings = Settings(
        data_dir=tmp_path,
        handle_enabled=True,
        handle_bind_host="127.0.0.1",
        handle_port=0,
    )
    app = create_app(settings, start_pipeline=False)
    with TestClient(app) as client:
        response = client.get("/api/handle")
        assert response.status_code == 200
        assert response.json()["link"] == "LISTENING"
        assert response.json()["port"] == 4210


def test_recording_requires_a_camera_frame(tmp_path):
    app = create_app(Settings(data_dir=tmp_path), start_pipeline=False)
    with TestClient(app) as client:
        response = client.post("/api/recording/start", json={"include_video": False})
        assert response.status_code == 409
        assert response.json()["detail"] == "No camera frame is available"


def test_gesture_video_records_raw_frames_and_labels(tmp_path):
    app = create_app(Settings(data_dir=tmp_path), start_pipeline=False)
    pipeline = app.state.pipeline
    clip_id = str(uuid4())
    session_id = str(uuid4())
    start = {"id": clip_id, "session_id": session_id, "label": "LEFT", "phase": "validation"}
    frame = np.zeros((64, 96, 3), dtype=np.uint8)
    frame[:, :, 1] = 220
    captured = time.monotonic()
    with TestClient(app) as client:
        response = client.post("/api/gesture-recording/start", json=start)
        assert response.status_code == 409
        pipeline._frame = frame
        pipeline._frame_time = captured
        response = client.post("/api/gesture-recording/start", json=start)
        assert response.status_code == 200, response.text
        folder = tmp_path / response.json()["directory"]
        for index in range(3):
            pipeline.gesture_recorder.write(
                {"frame_seq": 20 + index, "capture_monotonic_s": captured + index / 30}, frame
            )
        url = f"/api/gesture-recording/{clip_id}/video"
        assert client.get(url).status_code == 404
        stop = {
            "id": clip_id,
            "outcome": "accepted",
            "sample_start_s": captured,
            "sample_end_s": captured + 2 / 30,
        }
        assert client.post("/api/gesture-recording/stop", json=stop).status_code == 200
        assert client.get(url).headers["content-type"] == "video/mp4"

    metadata = json.loads((folder / "clip.json").read_text())
    assert metadata["session_id"] == session_id
    assert (metadata["label"], metadata["phase"]) == ("LEFT", "validation")
    records = [json.loads(line) for line in (folder / "frames.ndjson").read_text().splitlines()]
    assert [record["video_frame"] for record in records] == [0, 1, 2]
    assert [record["frame_seq"] for record in records] == [20, 21, 22]
    assert json.loads((folder / "result.json").read_text())["sample_start_s"] == captured
    video = cv2.VideoCapture(str(folder / "raw.mp4"))
    try:
        decoded = [video.read()[1] for _ in range(3)]
    finally:
        video.release()
    assert all(image is not None and image[:, :, 1].mean() > 210 for image in decoded)


def test_keyboard_api_is_safe_by_default(tmp_path):
    app = create_app(Settings(data_dir=tmp_path), start_pipeline=False)
    with TestClient(app) as client:
        response = client.post("/api/control/arm")
        assert response.status_code == 409
        assert "disabled" in response.json()["detail"]

        response = client.put("/api/mapping", json={"F1": "space", "F2": "2", "F3": "3"})
        assert response.status_code == 200
        assert response.json()["mapping"]["F1"] == "space"
        assert response.json()["state"] == "DISARMED"


def test_game_page_and_short_lived_intent_api(tmp_path):
    app = create_app(Settings(data_dir=tmp_path), start_pipeline=False)
    with TestClient(app) as client:
        response = client.get("/game")
        assert response.status_code == 200
        assert "Forward Run Lab" in response.text

        response = client.post(
            "/api/game/focus",
            json={"session": "test-page", "sequence": 1, "focused": True},
        )
        assert response.status_code == 200
        assert response.json()["focus_active"]

        response = client.post(
            "/api/game/intent",
            json={"session": "test-page", "sequence": 1, "forward": True},
        )
        assert response.status_code == 200
        assert response.json()["forward_active"]

        state = client.get("/api/game/state").json()
        assert state["game"]["forward_active"]
        assert state["keyboard"]["game"]["focus_active"]


def test_head_mouse_uses_face_only_and_stops_on_focus_or_tracking_loss(tmp_path):
    class FakeMouse:
        def __init__(self):
            self.positions = []

        def move(self, x, y):
            self.positions.append((x, y))

    mouse = FakeMouse()
    app = create_app(Settings(data_dir=tmp_path, face_tracking=True), False, pointer_sink=mouse)
    tracking = app.state.tracking
    trial = {"session": "local-game", "trial": str(uuid4())}
    focus = {"session": trial["session"], "focused": True}
    target = {**trial, "x": 0.7, "y": 0.2}

    def update_face(**overrides):
        now = time.monotonic()
        tracking.update(
            **{
                "camera_open": True,
                "service": "RUNNING",
                "faces_detected": 1,
                "head": {"yaw": 3.0, "pitch": 2.0, "roll": 0.0},
                "capture_monotonic": now,
                "last_update_monotonic": now,
                **overrides,
            }
        )

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        base = "/api/game/pointer/"
        assert client.post(base + "move", json=target).status_code == 409
        client.post("/api/game/focus", json={**focus, "sequence": 0})
        assert client.post(base + "start", json=trial).status_code == 409
        update_face()
        sample = client.get("/api/body").json()
        assert sample["points"] == []
        assert sample["head"]["pitch"] == 2.0
        assert client.get("/api/game/state").json()["pointer_available"]
        assert client.post(base + "start", json=trial, headers={"host": "other.test"}).status_code == 403
        assert client.post(base + "start", json=trial).is_success
        assert client.post(base + "move", json={**target, "x": 1.1}).status_code == 422
        assert client.post(base + "move", json={**target, "trial": str(uuid4())}).status_code == 409
        assert client.post(base + "move", json=target).is_success

        client.post("/api/game/focus", json={**focus, "focused": False, "sequence": 1})
        client.post("/api/game/focus", json={**focus, "sequence": 2})
        assert client.post(base + "move", json=target).status_code == 409
        update_face()
        assert client.post(base + "start", json=trial).is_success
        update_face(capture_monotonic=time.monotonic() - 1)
        assert client.post(base + "move", json=target).status_code == 409
        update_face()
        assert client.post(base + "move", json=target).status_code == 409
        assert client.post(base + "start", json=trial).is_success
        assert client.post(base + "stop", json=trial).is_success
        assert client.post(base + "move", json=target).status_code == 409
        assert mouse.positions == [(0.7, 0.2)]
