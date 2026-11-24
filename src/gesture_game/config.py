from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GESTURE_", extra="ignore")

    camera_index: int = 0
    camera_name: str | None = None
    camera_width: int = 1280
    camera_height: int = 720
    camera_fps: int = 30
    inference_fps: float = 30.0
    preview_width: int = 960
    jpeg_quality: int = 78
    pose_visibility_threshold: float = 0.55
    stale_frame_ms: int = 750
    data_dir: Path = Path("data")
    record_video: bool = False
    remote_url: str = "http://127.0.0.1:18765"
    inference_mode: Literal["local", "remote"] = "local"
    face_tracking: bool = False
    host: str = "127.0.0.1"
    port: int = 8000
    handle_enabled: bool = False
    handle_bind_host: str = "0.0.0.0"
    handle_port: int = 4210
    handle_device_id: str = "handle-01"
    handle_timeout_ms: int = 250
    handle_activation_packets: int = 3
    handle_key_file: Path | None = None
    handle_max_packet_bytes: int = 512
    keyboard_enabled: bool = False
    controller_enabled: bool = False
    controller_port: str | None = None
    controller_transport: Literal["usb", "ble"] = "usb"
    controller_ble_name: str | None = None  # e.g. GestureGame-A626; default: the first one found.
    controller_timeout_ms: int = 250
    mouse_enabled: bool = False
    mouse_axis_x: str = "+x"
    mouse_axis_y: str = "+y"
    mouse_axis_yaw: str = "-z"  # "off" ignores twisting the handle.
    mouse_translate_gain: float = 3000.0  # Points per metre of hand travel; 0 turns it off.
    mouse_gain: float = 1.0
    mouse_head_mode: Literal["clutch", "warp", "off"] = "clutch"  # "warp" is the old name for clutch.
    game_lease_timeout_ms: int = 250
