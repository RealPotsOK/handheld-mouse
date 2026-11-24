from __future__ import annotations

import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any

import cv2


class SessionRecorder:
    def __init__(self, data_dir: Path, allow_video: bool) -> None:
        self.data_dir = data_dir
        self.allow_video = allow_video
        self._lock = Lock()
        self._events = None
        self._video = None
        self._deadline: float | None = None
        self._video_frame = 0
        self.name: str | None = None

    @property
    def active(self) -> bool:
        return self._events is not None

    def start(
        self,
        include_video: bool,
        frame_size: tuple[int, int],
        fps: float,
        *,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
        max_seconds: float | None = None,
    ) -> str:
        with self._lock:
            self._expire()
            if self.active:
                if name is not None and name != self.name:
                    raise RuntimeError("Another gesture video is still recording")
                return self.name or "active"
            name = name or datetime.now(UTC).strftime("session-%Y%m%dT%H%M%S%fZ")
            folder = self.data_dir / name
            try:
                folder.mkdir(parents=True, exist_ok=False)
            except FileExistsError as error:
                raise RuntimeError("This recording ID has already been used") from error
            try:
                if metadata is not None:
                    (folder / "clip.json").write_text(json.dumps(metadata), encoding="utf-8")
                events_file = "frames.ndjson" if metadata is not None else "tracking.ndjson"
                self._events = (folder / events_file).open("w", encoding="utf-8")
                if include_video and self.allow_video:
                    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                    video_file = "raw.mp4" if metadata is not None else "annotated.mp4"
                    self._video = cv2.VideoWriter(
                        str(folder / video_file), fourcc, max(1.0, fps), frame_size
                    )
                    if not self._video.isOpened():
                        raise RuntimeError("Could not open the MP4 video encoder")
            except (OSError, RuntimeError, cv2.error):
                self._stop()
                shutil.rmtree(folder, ignore_errors=True)
                raise
            self.name = name
            self._video_frame = 0
            self._deadline = time.monotonic() + max_seconds if max_seconds is not None else None
            return name

    def write(self, event: dict[str, Any], frame=None) -> None:
        with self._lock:
            self._expire()
            if not self.active:
                return
            if self._video is not None and frame is not None:
                self._video.write(frame)
                if self._deadline is not None:
                    event = {**event, "video_frame": self._video_frame}
                    self._video_frame += 1
            self._events.write(json.dumps(event, separators=(",", ":")) + "\n")
            self._events.flush()

    def expire(self) -> None:
        with self._lock:
            self._expire()

    def _expire(self) -> None:
        if self._deadline is not None and time.monotonic() >= self._deadline:
            self._stop()

    def _stop(self) -> str | None:
        name = self.name
        if self._events is not None:
            self._events.close()
        if self._video is not None:
            self._video.release()
        self._events = None
        self._video = None
        self.name = None
        self._deadline = None
        return name

    def stop(self, name: str | None = None) -> str | None:
        with self._lock:
            if name is not None and self.name != name:
                return None
            return self._stop()

    def finish(self, name: str, result: dict[str, Any]) -> None:
        with self._lock:
            if self.name == name:
                self._stop()
            folder = self.data_dir / name
            result_path = folder / "result.json"
            if (folder / "clip.json").is_file() and not result_path.exists():
                pending = folder / "result.tmp"
                pending.write_text(json.dumps(result), encoding="utf-8")
                pending.replace(result_path)
