from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GESTURE_", extra="ignore")

    data_dir: Path = Path("data")  # controller-settings.json is saved here.
    host: str = "127.0.0.1"
    port: int = 8000
    controller_port: str | None = None
    controller_transport: Literal["usb", "ble"] = "usb"
    controller_ble_name: str | None = None  # e.g. GestureGame-A626; default: the first one found.
    controller_timeout_ms: int = 250
    # Defaults until settings are saved from the page (then the saved file wins).
    mouse_axis_x: str = "+x"
    mouse_axis_y: str = "+y"
    mouse_axis_yaw: str = "-z"  # "off" ignores twisting the handle.
    mouse_gain: float = 1.0
