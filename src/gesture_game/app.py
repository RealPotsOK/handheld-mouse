from __future__ import annotations

import asyncio
import math
import subprocess
import time
from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .accessibility import create_desktop_probe
from .cameras import list_cameras
from .config import Settings
from .console_window import ConsoleOpener, console_origin
from .controller import BleControllerReader, ControllerState, SerialControllerReader
from .gaze import GazeCalibration, GazeModel, GazeSample
from .handle import HandleReceiver
from .keyboard_output import (
    GameInputState,
    KeyboardControlError,
    KeyboardController,
    KeySink,
    create_key_sink,
)
from .mouse_control import MouseControlError, MouseController, MouseSettings
from .mouse_output import MouseSink, create_mouse_sink
from .pointer_output import PointerControlError, PointerController, PointerSink, create_pointer_sink
from .state import StateStore, TrackingState
from .tracker import TrackingPipeline


class RecordingRequest(BaseModel):
    include_video: bool = False


class GestureRecordingRequest(BaseModel):
    id: UUID
    session_id: UUID
    label: Literal["STILL", "FORWARD", "BACKWARD", "LEFT", "RIGHT"]
    phase: Literal["training", "validation"]


class GestureRecordingStop(BaseModel):
    id: UUID
    outcome: Literal["accepted", "rejected", "interrupted"]
    sample_start_s: float | None = Field(default=None, allow_inf_nan=False)
    sample_end_s: float | None = Field(default=None, allow_inf_nan=False)


class CameraRequest(BaseModel):
    index: int = Field(ge=0, le=31, strict=True)
    name: str | None = Field(default=None, max_length=200)


class KeyboardMappingRequest(BaseModel):
    F1: str = Field(min_length=1, max_length=16)
    F2: str = Field(min_length=1, max_length=16)
    F3: str = Field(min_length=1, max_length=16)


class GameFocusRequest(BaseModel):
    session: str = Field(min_length=1, max_length=64)
    sequence: int = Field(ge=0, strict=True)
    focused: bool


class GameIntentRequest(BaseModel):
    session: str = Field(min_length=1, max_length=64)
    sequence: int = Field(ge=0, strict=True)
    forward: bool


class CalibrationScreen(BaseModel):
    left: float = Field(allow_inf_nan=False)
    top: float = Field(allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    height: float = Field(gt=0, allow_inf_nan=False)


class CalibrationStartRequest(BaseModel):
    screens: list[CalibrationScreen] = Field(min_length=1, max_length=8)
    only_screen: int | None = Field(default=None, ge=0, le=7)  # Redo one screen, keep the rest.
    add_posture: bool = False  # Add dots in the current posture to the saved calibration.


class CalibrationTargetRequest(BaseModel):
    index: int = Field(ge=0, le=100, strict=True)


class PointerSessionRequest(BaseModel):
    session: str = Field(min_length=1, max_length=64)
    trial: UUID


class PointerMoveRequest(PointerSessionRequest):
    x: float = Field(ge=0, le=1, strict=True, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, strict=True, allow_inf_nan=False)


def local_pointer_request(request: Request) -> bool:
    if request.client is None:
        return False
    try:
        host = request.url.hostname
        return ip_address(request.client.host).is_loopback and (
            host == "localhost" or (host is not None and ip_address(host).is_loopback)
        )
    except ValueError:
        return False


async def require_local_pointer(request: Request) -> None:
    if not local_pointer_request(request):
        raise HTTPException(403, "Open /game on this Mac using localhost to test the mouse")


def create_app(
    settings: Settings | None = None,
    start_pipeline: bool = True,
    keyboard_sink: KeySink | None = None,
    pointer_sink: PointerSink | None = None,
    controller_reader: SerialControllerReader | BleControllerReader | None = None,
    mouse_sink: MouseSink | None = None,
) -> FastAPI:
    config = settings or Settings()
    state = StateStore(TrackingState(camera_index=config.camera_index))
    pipeline = TrackingPipeline(config, state)
    head_enabled = config.face_tracking or config.inference_mode == "remote"

    def frame_current(sample: dict[str, Any]) -> bool:
        captured = sample["capture_monotonic"]
        return (
            sample["camera_open"]
            and sample["service"] == "RUNNING"
            and captured is not None
            and time.monotonic() - captured < 0.25
        )

    def observation_current() -> bool:
        sample = state.snapshot()
        return (
            frame_current(sample)
            and sample["pose_detected"]
            and sample["faces_detected"] <= 1
            and (not head_enabled or sample["head"]["yaw"] is not None)
        )

    def head_current(sample: dict[str, Any]) -> bool:
        return (
            head_enabled
            and frame_current(sample)
            and sample["faces_detected"] == 1
            and all(
                isinstance(angle, (int, float)) and math.isfinite(angle)
                for angle in (sample["head"].get("yaw"), sample["head"].get("pitch"))
            )
        )

    handle = HandleReceiver(
        enabled=config.handle_enabled,
        bind_host=config.handle_bind_host,
        port=config.handle_port,
        device_id=config.handle_device_id,
        timeout_ms=config.handle_timeout_ms,
        activation_packets=config.handle_activation_packets,
        key_file=config.handle_key_file,
        max_packet_bytes=config.handle_max_packet_bytes,
    )
    controller_state = ControllerState(
        enabled=config.controller_enabled, timeout_ms=config.controller_timeout_ms
    )
    if controller_reader is not None:
        controller = controller_reader
    elif config.controller_transport == "ble":
        controller = BleControllerReader(controller_state, name=config.controller_ble_name)
    else:
        controller = SerialControllerReader(controller_state, port=config.controller_port)
    controller_state = controller.state

    head_cache: dict[str, Any] = {"at": -1.0, "value": None}

    def read_gaze() -> GazeSample | None:
        sample = state.snapshot()
        if not head_current(sample):
            return None
        eyes = sample.get("eyes") or {}
        eye_x, eye_y, openness = eyes.get("x"), eyes.get("y"), eyes.get("open")
        head = sample["head"]
        return GazeSample(
            sample["capture_monotonic"],
            head["yaw"],
            head["pitch"],
            eye_x,
            eye_y,
            openness,
            head.get("x"),
            head.get("y"),
            head.get("z"),
        )

    def read_head() -> tuple | None:
        now = time.monotonic()
        if now - head_cache["at"] >= 0.01:
            gaze = read_gaze()
            blink = gaze is not None and gaze.openness is not None and gaze.openness < 0.12
            head_cache["value"] = (
                None
                if gaze is None
                else (gaze.yaw, gaze.pitch, None, None, gaze.head_x, gaze.head_y, gaze.head_z, None)
                if blink
                else gaze.features()
            )
            head_cache["at"] = now
        return head_cache["value"]

    mouse = MouseController(
        mouse_sink if mouse_sink is not None else create_mouse_sink(config.mouse_enabled),
        controller_state,
        head=read_head,
        settings=MouseSettings(
            axis_x=config.mouse_axis_x,
            axis_y=config.mouse_axis_y,
            axis_yaw=config.mouse_axis_yaw,
            translate_gain=config.mouse_translate_gain,
            gain_slow=MouseSettings.gain_slow * config.mouse_gain,
            gain_fast=MouseSettings.gain_fast * config.mouse_gain,
            head_mode="off" if config.mouse_head_mode == "off" else "clutch",
        ),
        gaze_path=config.data_dir / "gaze-calibration.json",
        learning_path=config.data_dir / "gaze-refined.json",
        keys=create_key_sink(config.mouse_enabled),
        desktop=create_desktop_probe(config.mouse_enabled),
        open_console=ConsoleOpener(console_origin(config.host, config.port)) if config.mouse_enabled else None,
    )

    gaze_file = config.data_dir / "gaze-calibration.json"

    def store_gaze_model(model: GazeModel, screens: list) -> None:
        # Raises on failure; the calibration session reports it instead of claiming success.
        model.save(gaze_file, mouse.sink.displays())
        # Called from inside the session (its lock is held): read its mode without status().
        partial = gaze_calibration._add_posture or gaze_calibration._only_screen is not None
        mouse.set_gaze_model(model, keep_learning=partial)

    gaze_calibration = GazeCalibration(
        read_gaze, store_gaze_model, load_base=lambda: GazeModel.load(gaze_file, mouse.sink.displays())
    )
    game_input = GameInputState(
        timeout_ms=config.game_lease_timeout_ms,
        observation_current=observation_current if start_pipeline else None,
    )
    control = KeyboardController(
        handle,
        keyboard_sink if keyboard_sink is not None else create_key_sink(config.keyboard_enabled),
        game_input=game_input,
    )
    pointer = PointerController(
        pointer_sink if pointer_sink is not None else create_pointer_sink(),
        game_input,
        lambda: head_current(state.snapshot()),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await handle.start()
        controller.start()
        mouse.start()
        await control.start()
        if start_pipeline:
            pipeline.start()
        try:
            yield
        finally:
            await control.stop()
            if start_pipeline:
                pipeline.stop()
            mouse.stop()
            gaze_calibration.cancel()
            controller.stop()
            await handle.stop()

    app = FastAPI(title="GestureGame Control Center", version="0.1.0", lifespan=lifespan)
    app.state.tracking = state
    app.state.pipeline = pipeline
    app.state.handle = handle
    app.state.controller = controller_state
    app.state.mouse = mouse
    app.state.game_input = game_input
    app.state.control = control
    static_dir = Path(__file__).with_name("static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    app_index = static_dir / "app" / "index.html"

    def control_center() -> HTMLResponse:
        if not app_index.is_file():
            return HTMLResponse(
                "<!doctype html><title>GestureGame Control Center</title>"
                "<h1>GestureGame Control Center</h1><p>The web app is not built. Run "
                "<code>npm install && npm run build</code> in the <code>web</code> folder.</p>",
                status_code=503,
            )
        return HTMLResponse(app_index.read_text(encoding="utf-8"))

    # Client-side routes of the React Control Center.
    for route in ("/", "/camera", "/controller", "/mouse", "/keyboard", "/gestures", "/calibrate"):
        app.add_api_route(route, control_center, methods=["GET"], response_class=HTMLResponse)

    @app.get("/studio", response_class=HTMLResponse)
    async def studio():
        return (static_dir / "studio.html").read_text(encoding="utf-8")

    @app.get("/game", response_class=HTMLResponse)
    async def game():
        return (static_dir / "game.html").read_text(encoding="utf-8")

    @app.get("/api/state")
    async def api_state():
        return {
            **state.snapshot(),
            "face_tracking": head_enabled,
            "handle": handle.snapshot(),
            "controller": controller_state.snapshot(),
            "mouse": mouse.snapshot(),
            "keyboard": control.snapshot(),
        }

    @app.get("/api/controller")
    async def api_controller():
        return controller_state.snapshot()

    @app.post("/api/controller/recalibrate")
    async def recalibrate_controller():
        if not controller.recalibrate():
            raise HTTPException(409, "The controller is not connected")
        return {"ok": True}

    @app.get("/api/mouse")
    async def api_mouse():
        return mouse.snapshot()

    @app.post("/api/mouse/arm", dependencies=[Depends(require_local_pointer)])
    async def arm_mouse():
        try:
            mouse.arm()
        except MouseControlError as error:
            raise HTTPException(409, str(error)) from error
        return mouse.snapshot()

    @app.post("/api/mouse/disarm")
    async def disarm_mouse():
        mouse.disarm("Disarmed from the dashboard")
        return mouse.snapshot()

    @app.post("/api/gaze/calibration/start", dependencies=[Depends(require_local_pointer)])
    async def start_gaze_calibration(request: CalibrationStartRequest):
        if not head_enabled:
            raise HTTPException(409, "Start GestureGame with GESTURE_FACE_TRACKING=true")
        if mouse.snapshot()["armed"]:
            raise HTTPException(409, "Disarm mouse control before calibrating")
        screens = [(s.left, s.top, s.width, s.height) for s in request.screens]
        try:
            return gaze_calibration.start(
                screens, only_screen=request.only_screen, add_posture=request.add_posture
            )
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/api/gaze/calibration/target")
    async def gaze_calibration_target(request: CalibrationTargetRequest):
        try:
            return gaze_calibration.begin_target(request.index)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/gaze/model")
    async def gaze_model_summary():
        path = config.data_dir / "gaze-calibration.json"
        model = GazeModel.load(path, mouse.sink.displays())
        return {
            "saved": path.is_file(),
            "matches_displays": model is not None,
            "uses_eyes": bool(model and model.uses_eyes),
            "uses_position": bool(model and model.uses_position),
            "uses_lids": bool(model and model.uses_lids),
            "kind": model.kind if model else None,
            "calibrated_displays": model.calibrated_displays if model else 0,
            "training_error": model.training_error if model else None,
            "validation_error": model.validation_error if model else None,
            "per_display_error": model.per_display_error if model else {},
        }

    @app.post("/api/gaze/learning/reset", dependencies=[Depends(require_local_pointer)])
    async def reset_gaze_learning():
        mouse.reset_gaze_learning()
        return mouse.snapshot()

    @app.get("/api/gaze/calibration")
    async def gaze_calibration_status():
        status = gaze_calibration.status()
        predicted = gaze_calibration.predict_now()
        status["gaze"] = [round(predicted[0]), round(predicted[1])] if predicted else None
        status["os_displays"] = [list(display) for display in mouse.sink.displays()]
        return status

    @app.post("/api/gaze/calibration/cancel")
    async def cancel_gaze_calibration():
        gaze_calibration.cancel()
        return gaze_calibration.status()

    @app.post("/api/mouse/recenter")
    async def recenter_mouse():
        if not mouse.recenter():
            raise HTTPException(409, "Face tracking has no current head pose to use as centre")
        return mouse.snapshot()

    @app.get("/api/handle")
    async def api_handle():
        return handle.snapshot()

    @app.get("/api/control")
    async def keyboard_control():
        return control.snapshot()

    @app.get("/api/input")
    async def live_input():
        return {
            "handle": handle.snapshot(),
            "controller": controller_state.snapshot(),
            "mouse": mouse.snapshot(),
            "keyboard": control.snapshot(),
        }

    @app.get("/api/game/state")
    async def game_state(request: Request):
        return {
            "game": game_input.snapshot(),
            "handle": handle.snapshot(),
            "keyboard": control.snapshot(),
            "pointer_available": pointer.sink is not None and local_pointer_request(request),
        }

    @app.post("/api/game/focus")
    async def update_game_focus(request: GameFocusRequest):
        accepted = game_input.update_focus(request.session, request.sequence, request.focused)
        if accepted and not request.focused:
            pointer.stop(request.session)
        return {"accepted": accepted, **game_input.snapshot()}

    @app.post("/api/game/intent")
    async def update_game_intent(request: GameIntentRequest):
        accepted = game_input.update_intent(request.session, request.sequence, request.forward)
        return {"accepted": accepted, **game_input.snapshot()}

    @app.post("/api/game/pointer/start", dependencies=[Depends(require_local_pointer)])
    async def start_game_pointer(request: PointerSessionRequest):
        try:
            pointer.start(request.session, request.trial)
        except PointerControlError as error:
            raise HTTPException(409, str(error)) from error
        return {"active": True}

    @app.post("/api/game/pointer/move", dependencies=[Depends(require_local_pointer)])
    async def move_game_pointer(request: PointerMoveRequest):
        try:
            pointer.move(request.session, request.trial, request.x, request.y)
        except PointerControlError as error:
            raise HTTPException(409, str(error)) from error
        return {"active": True}

    @app.post("/api/game/pointer/stop", dependencies=[Depends(require_local_pointer)])
    async def stop_game_pointer(request: PointerSessionRequest):
        pointer.stop(request.session, request.trial)
        return {"active": False}

    @app.post("/api/control/arm")
    async def arm_keyboard():
        try:
            control.arm()
        except KeyboardControlError as error:
            raise HTTPException(409, str(error)) from error
        return control.snapshot()

    @app.post("/api/control/pause")
    async def pause_keyboard():
        try:
            control.pause()
        except KeyboardControlError as error:
            raise HTTPException(409, str(error)) from error
        return control.snapshot()

    @app.post("/api/control/disarm")
    async def disarm_keyboard():
        control.disarm()
        return control.snapshot()

    @app.get("/api/mapping")
    async def keyboard_mapping():
        return control.snapshot()["mapping"]

    @app.put("/api/mapping")
    async def update_keyboard_mapping(request: KeyboardMappingRequest):
        try:
            control.set_mapping(request.model_dump())
        except KeyboardControlError as error:
            raise HTTPException(409, str(error)) from error
        return control.snapshot()

    @app.get("/api/gesture-profile/recovered")
    async def recovered_profile():
        path = config.data_dir / "gesture-profile-recovered.json"
        if not path.is_file():
            raise HTTPException(404, "No recovered gesture recording is available")
        return FileResponse(
            path, media_type="application/json", headers={"Cache-Control": "no-store"}
        )

    @app.post("/api/camera")
    async def select_camera(request: CameraRequest):
        pipeline.select_camera(request.index, request.name)
        return {"requested_index": request.index}

    @app.get("/api/cameras")
    def cameras():
        try:
            return {"cameras": list_cameras(), "active": state.snapshot()["camera_index"]}
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise HTTPException(
                503, "Camera names unavailable. Check macOS developer tools."
            ) from error

    @app.get("/api/body")
    async def body():
        sample = state.snapshot()
        updated = sample["last_update_monotonic"]
        valid = (
            sample["camera_open"]
            and sample["service"] == "RUNNING"
            and sample["pose_detected"]
            and sample["faces_detected"] <= 1
            and updated is not None
            and time.monotonic() - updated < 0.5
            and (sample["frame_age_ms"] or 0) < 500
        )
        return {
            "seq": sample["frames_inferred"],
            "time": sample["capture_monotonic"]
            if sample["capture_monotonic"] is not None
            else updated,
            "points": sample["body_landmarks"] if valid else [],
            "aspect": sample["resolution"][0] / sample["resolution"][1] if valid else 1,
            "age_ms": (time.monotonic() - sample["capture_monotonic"]) * 1000
            if sample["capture_monotonic"] is not None
            else None,
            "camera_revision": sample["camera_revision"],
            "head_enabled": head_enabled,
            "head": sample["head"] if valid or head_current(sample) else None,
        }

    @app.get("/api/health")
    async def health():
        snapshot = state.snapshot()
        handle_snapshot = handle.snapshot()
        return {
            "ok": snapshot["service"] in {"STARTING", "RUNNING"}
            and handle_snapshot["link"] != "FAULT",
            **snapshot,
            "handle": handle_snapshot,
            "keyboard": control.snapshot(),
        }

    @app.post("/api/recording/start")
    async def start_recording(request: RecordingRequest):
        try:
            name = pipeline.start_recording(request.include_video)
            return {"ok": True, "name": name}
        except RuntimeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.post("/api/recording/stop")
    async def stop_recording():
        return {"ok": True, "name": pipeline.stop_recording()}

    @app.post("/api/gesture-recording/start")
    def start_gesture_recording(request: GestureRecordingRequest):
        name = f"gesture-{request.id}"
        try:
            pipeline.start_gesture_recording(
                name, str(request.session_id), request.label, request.phase
            )
        except (RuntimeError, OSError) as error:
            raise HTTPException(409, str(error)) from error
        return {"id": request.id, "directory": name}

    @app.post("/api/gesture-recording/stop")
    def stop_gesture_recording(request: GestureRecordingStop):
        pipeline.gesture_recorder.finish(
            f"gesture-{request.id}", request.model_dump(exclude={"id"})
        )
        return {"id": request.id}

    @app.get("/api/gesture-recording/{clip_id}/video")
    def gesture_video(clip_id: UUID):
        directory = config.data_dir / f"gesture-{clip_id}"
        path = directory / "raw.mp4"
        if not path.is_file() or not (directory / "result.json").is_file():
            raise HTTPException(404, "No finished gesture video is available")
        return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @app.get("/video.mjpg")
    async def video():
        async def frames():
            previous = None
            while True:
                jpeg = pipeline.snapshot_jpeg()
                if jpeg is not previous:
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                    previous = jpeg
                await asyncio.sleep(1 / 30)

        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")

    return app


app = create_app()


def run() -> None:
    settings = Settings()
    uvicorn.run(
        "gesture_game.app:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        access_log=False,
    )


if __name__ == "__main__":
    run()
