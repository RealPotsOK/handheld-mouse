"""GestureGame controller mouse with a small local web page to arm it. No camera.

Run ``uv run gesture-game`` and open http://127.0.0.1:8000. The page shows the controller and
has Arm / Disarm / Recalibrate gyro. Once armed, press the thumb (MOVE) button to turn pointer
movement on or off.
"""

from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from .accessibility import create_desktop_probe
from .config import Settings
from .controller import BleControllerReader, ControllerState, SerialControllerReader
from .keys import KeyboardControlError, create_key_sink
from .mouse_control import MouseControlError, MouseController, MouseSettings
from .mouse_output import MouseSink, create_mouse_sink

STATIC = Path(__file__).with_name("static")


def local_request(request: Request) -> bool:
    """Only a page opened on this Mac through localhost may arm the pointer."""
    if request.client is None:
        return False
    try:
        host = request.url.hostname
        return ip_address(request.client.host).is_loopback and (
            host == "localhost" or (host is not None and ip_address(host).is_loopback)
        )
    except ValueError:
        return False


async def require_local(request: Request) -> None:
    if not local_request(request):
        raise HTTPException(403, "Open the page on this Mac through http://127.0.0.1 to arm the mouse")


def create_app(
    settings: Settings | None = None,
    controller_reader: SerialControllerReader | BleControllerReader | None = None,
    mouse_sink: MouseSink | None = None,
    keys=None,
    desktop=None,
) -> FastAPI:
    config = settings or Settings()
    if controller_reader is not None:
        controller = controller_reader
    else:
        state = ControllerState(enabled=True, timeout_ms=config.controller_timeout_ms)
        if config.controller_transport == "ble":
            controller = BleControllerReader(state, name=config.controller_ble_name)
        else:
            controller = SerialControllerReader(state, port=config.controller_port)
    if keys is None:
        try:
            keys = create_key_sink(True)
        except KeyboardControlError:
            keys = None  # Not macOS: Escape / Enter / arrow taps are skipped.
    mouse = MouseController(
        mouse_sink if mouse_sink is not None else create_mouse_sink(True),
        controller.state,
        settings=MouseSettings(
            axis_x=config.mouse_axis_x,
            axis_y=config.mouse_axis_y,
            axis_yaw=config.mouse_axis_yaw,
            gain_slow=MouseSettings.gain_slow * config.mouse_gain,
            gain_fast=MouseSettings.gain_fast * config.mouse_gain,
        ),
        keys=keys,
        desktop=desktop if desktop is not None else create_desktop_probe(True),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        controller.start()
        mouse.start()
        try:
            yield
        finally:
            mouse.stop()
            controller.stop()

    app = FastAPI(title="GestureGame controller mouse", lifespan=lifespan)
    app.state.controller = controller.state
    app.state.mouse = mouse

    @app.get("/", response_class=HTMLResponse)
    async def page():
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/api/state")
    async def api_state():
        return {"controller": controller.state.snapshot(), "mouse": mouse.snapshot()}

    @app.post("/api/mouse/arm", dependencies=[Depends(require_local)])
    async def arm():
        try:
            mouse.arm()
        except MouseControlError as error:
            raise HTTPException(409, str(error)) from error
        return mouse.snapshot()

    @app.post("/api/mouse/disarm")
    async def disarm():
        mouse.disarm("Disarmed from the page")
        return mouse.snapshot()

    @app.post("/api/controller/recalibrate")
    async def recalibrate():
        if mouse.snapshot()["armed"]:
            raise HTTPException(409, "Disarm before recalibrating the gyro")
        if not controller.recalibrate():
            raise HTTPException(409, "The controller is not connected")
        return {"ok": True}

    return app


def run() -> None:
    parser = argparse.ArgumentParser(description="Use the GestureGame controller as a mouse.")
    parser.add_argument("--ble", action="store_true", help="Connect over Bluetooth LE instead of USB")
    parser.add_argument("--name", help="Bluetooth name, e.g. GestureGame-A626 (default: first found)")
    parser.add_argument("--serial", help="USB serial device (default: auto-detect)")
    args = parser.parse_args()

    settings = Settings()
    if args.ble:
        settings.controller_transport = "ble"
    if args.name:
        settings.controller_ble_name = args.name
    if args.serial:
        settings.controller_port = args.serial
    print(f"GestureGame controller mouse: open http://{settings.host}:{settings.port} to arm it.")
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, access_log=False)


if __name__ == "__main__":
    run()
