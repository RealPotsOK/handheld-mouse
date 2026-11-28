"""GestureGame controller mouse with a small local web page to arm it. No camera.

Run ``uv run gesture-game`` and open http://127.0.0.1:8000. The page shows the controller, has
Arm / Disarm / Recalibrate gyro, and lets you change the axes, speeds, button actions and auto-arm.
Those settings are saved to data/controller-settings.json and loaded at the next start.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from .accessibility import create_desktop_probe
from .config import Settings
from .controller import BleControllerReader, ControllerState, SerialControllerReader
from .keys import KeyboardControlError, create_key_sink
from .mouse_control import MouseControlError, MouseController
from .mouse_output import MouseSink, create_mouse_sink
from .user_settings import (
    AXIS_LABELS,
    BUTTON_LABELS,
    PIN_LABELS,
    ROLE_LABELS,
    ControllerSettings,
)
from .user_settings import load as load_settings
from .user_settings import save as save_settings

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


def env_defaults(config: Settings) -> ControllerSettings:
    """Starting settings from the GESTURE_MOUSE_* environment variables (before anything is saved)."""

    def signed(axis: str) -> str:
        axis = axis.strip().lower()
        return axis if axis[:1] in "+-" or axis == "off" else f"+{axis}"

    try:
        return ControllerSettings(
            axis_x=signed(config.mouse_axis_x),
            axis_y=signed(config.mouse_axis_y),
            axis_yaw=signed(config.mouse_axis_yaw),
            pointer_speed=config.mouse_gain,
        )
    except ValidationError:
        return ControllerSettings()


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
    settings_path = config.data_dir / "controller-settings.json"
    defaults = env_defaults(config)
    current: dict[str, Any] = {}
    current["settings"], current["load_error"] = load_settings(settings_path, defaults)
    saved = current["settings"]
    mouse = MouseController(
        mouse_sink if mouse_sink is not None else create_mouse_sink(True),
        controller.state,
        settings=saved.mouse_settings(),
        keys=keys,
        desktop=desktop if desktop is not None else create_desktop_probe(True),
        buttons=saved.buttons,
        auto_arm=saved.auto_arm,
    )
    mouse.scroll_log_path = config.data_dir / "scroll-log.csv"  # The last scroll hold, for checking.

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        controller.start()
        mouse.start()
        try:
            yield
        finally:
            mouse.stop()
            controller.stop()

    # Changes whenever the page changes, so an open tab from before an update can reload itself.
    page_version = hashlib.sha256((STATIC / "index.html").read_bytes()).hexdigest()[:12]

    app = FastAPI(title="GestureGame controller mouse", lifespan=lifespan)
    app.state.controller = controller.state
    app.state.mouse = mouse

    @app.get("/", response_class=HTMLResponse)
    async def page():
        return (STATIC / "index.html").read_text(encoding="utf-8").replace("__PAGE_VERSION__", page_version)

    @app.post("/api/debug/scroll-test", dependencies=[Depends(require_local)])
    async def scroll_test(count: int = 8, px: int = 1, gap_ms: int = 80, axis: str = "y", tap: int = 0,
                          wheels: int = 2, continuous: int = 1, phase: int = 0, fields: int = 0):
        """Diagnostic: post `count` scroll events of `px` pixels, built as asked, to whatever is
        under the pointer (see /wheel-test)."""
        sink = mouse.sink
        if not hasattr(sink, "scroll_variant"):
            raise HTTPException(409, "Scroll test needs macOS mouse output")
        options = {"tap": tap, "wheels": wheels, "continuous": continuous, "fields": bool(fields)}
        for index in range(count):
            vertical, horizontal = (-px, 0) if axis == "y" else (0, -px)
            sink.scroll_variant(vertical, horizontal, phase=(1 if index == 0 else 2) if phase else None, **options)
            await asyncio.sleep(gap_ms / 1000)
        if phase:
            sink.scroll_variant(0, 0, phase=4, **options)
        return {"ok": True}

    @app.get("/wheel-test", response_class=HTMLResponse)
    async def wheel_test():
        return (STATIC / "wheel-test.html").read_text(encoding="utf-8")

    @app.get("/api/state")
    async def api_state():
        return {"controller": controller.state.snapshot(), "mouse": mouse.snapshot(), "page": page_version}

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

    def settings_reply() -> dict[str, Any]:
        return {
            "settings": current["settings"].model_dump(),
            "defaults": defaults.model_dump(),
            "file": str(settings_path),
            "load_error": current["load_error"],
            "labels": {"buttons": BUTTON_LABELS, "roles": ROLE_LABELS, "axes": AXIS_LABELS, "pins": PIN_LABELS},
        }

    @app.get("/api/settings")
    async def get_settings():
        return settings_reply()

    @app.put("/api/settings", dependencies=[Depends(require_local)])
    async def put_settings(new: ControllerSettings):
        try:
            save_settings(settings_path, new)
        except OSError as error:
            raise HTTPException(500, f"Could not save {settings_path}: {error}") from error
        mouse.configure(new.mouse_settings(), new.buttons, new.auto_arm)
        current["settings"], current["load_error"] = new, None
        return settings_reply()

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
