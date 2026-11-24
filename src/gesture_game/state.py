from __future__ import annotations

from dataclasses import asdict, dataclass, field
from threading import Lock
from typing import Any


@dataclass
class TrackingState:
    body_landmarks: list[list[float]] = field(default_factory=list)
    service: str = "STARTING"
    backend: str | None = None
    tracking: str = "LOST"
    message: str = "Tracking service is starting"
    camera_open: bool = False
    camera_index: int = 0
    resolution: list[int] = field(default_factory=lambda: [0, 0])
    capture_fps: float = 0.0
    inference_fps: float = 0.0
    frame_age_ms: float | None = None
    inference_ms: float | None = None
    frames_captured: int = 0
    frames_inferred: int = 0
    frames_skipped: int = 0
    pose_detected: bool = False
    face_detected: bool = False
    faces_detected: int = 0
    landmarks: dict[str, float | None] = field(default_factory=dict)
    head: dict[str, float | None] = field(
        default_factory=lambda: {"yaw": None, "pitch": None, "roll": None}
    )
    eyes: dict[str, float | None] = field(
        default_factory=lambda: {"x": None, "y": None, "open": None}
    )
    recording: bool = False
    recording_name: str | None = None
    last_update_monotonic: float | None = None
    capture_monotonic: float | None = None
    camera_revision: int = 0


class StateStore:
    def __init__(self, initial: TrackingState | None = None) -> None:
        self._state = initial or TrackingState()
        self._lock = Lock()

    def update(self, **values: Any) -> None:
        with self._lock:
            for key, value in values.items():
                setattr(self._state, key, value)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return asdict(self._state)
