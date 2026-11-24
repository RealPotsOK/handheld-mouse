from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import threading
import time
from collections import deque
from types import SimpleNamespace
from urllib.request import Request, urlopen

import cv2

from .config import Settings
from .head_pose import NO_EYES, estimate_eye_gaze, estimate_head_pose
from .mac_capture import MacCapture
from .recording import SessionRecorder
from .state import StateStore

LOGGER = logging.getLogger(__name__)

IMPORTANT_POSE = {
    "left_hip": 23,
    "right_hip": 24,
    "left_knee": 25,
    "right_knee": 26,
    "left_ankle": 27,
    "right_ankle": 28,
    "left_heel": 29,
    "right_heel": 30,
    "left_foot": 31,
    "right_foot": 32,
}
BODY_EDGES = (
    (11, 12),
    (11, 13),
    (13, 15),
    (12, 14),
    (14, 16),
    (11, 23),
    (12, 24),
    (23, 24),
    (23, 25),
    (25, 27),
    (24, 26),
    (26, 28),
    (27, 29),
    (29, 31),
    (28, 30),
    (30, 32),
)


class TrackingPipeline:
    backend = "mediapipe-cpu"

    def __init__(self, settings: Settings, state: StateStore) -> None:
        self.settings = settings
        self.state = state
        self.recorder = SessionRecorder(settings.data_dir, settings.record_video)
        self.gesture_recorder = SessionRecorder(settings.data_dir, allow_video=True)
        self._stop = threading.Event()
        self._capture_thread: threading.Thread | None = None
        self._inference_thread: threading.Thread | None = None
        self._frame_lock = threading.Lock()
        self._frame = None
        self._frame_seq = 0
        self._camera_revision = 0
        self._camera_name = settings.camera_name
        self._frame_time = 0.0
        self._jpeg = self._status_jpeg("Waiting for camera")
        self._capture = None
        self._capture_times: deque[float] = deque(maxlen=90)
        self._inference_times: deque[float] = deque(maxlen=60)
        self._mp = None
        self._pose = None
        self._face = None

    def start(self) -> None:
        self._stop.clear()
        self._capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._inference_thread = threading.Thread(target=self._inference_loop, daemon=True)
        self._capture_thread.start()
        self._inference_thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in (self._capture_thread, self._inference_thread):
            if thread:
                thread.join(timeout=3)
        if self._capture is not None:
            self._capture.release()
        self.recorder.stop()
        self.gesture_recorder.stop()
        self._close_models()

    def snapshot_jpeg(self) -> bytes:
        with self._frame_lock:
            return self._jpeg

    def start_recording(self, include_video: bool = False) -> str:
        with self._frame_lock:
            frame = None if self._frame is None else self._frame.copy()
        if frame is None:
            raise RuntimeError("No camera frame is available")
        height, width = frame.shape[:2]
        name = self.recorder.start(
            include_video, (width, height), max(1.0, self._fps(self._capture_times))
        )
        self.state.update(recording=True, recording_name=name)
        return name

    def stop_recording(self) -> str | None:
        name = self.recorder.stop()
        self.state.update(recording=False, recording_name=None)
        return name

    def start_gesture_recording(self, name: str, session_id: str, label: str, phase: str) -> str:
        with self._frame_lock:
            if self._frame is None or time.monotonic() - self._frame_time > 0.5:
                raise RuntimeError("No fresh camera frame is available")
            height, width = self._frame.shape[:2]
            fps = self._fps(self._capture_times) or self.settings.camera_fps
            return self.gesture_recorder.start(
                True,
                (width, height),
                fps,
                name=name,
                metadata={
                    "session_id": session_id,
                    "label": label,
                    "phase": phase,
                    "width": width,
                    "height": height,
                    "nominal_fps": fps,
                },
                max_seconds=20,
            )

    @staticmethod
    def _fps(times: deque[float]) -> float:
        if len(times) < 2:
            return 0.0
        elapsed = times[-1] - times[0]
        return round((len(times) - 1) / elapsed, 1) if elapsed > 0 else 0.0

    def select_camera(self, index: int, name: str | None = None) -> None:
        self.settings.camera_index = index
        self._camera_name = name
        self._camera_revision += 1

    def _open_camera(self, index: int):
        if platform.system() == "Darwin" and self._camera_name and shutil.which("ffmpeg"):
            return MacCapture(
                self._camera_name,
                self.settings.camera_width,
                self.settings.camera_height,
                self.settings.camera_fps,
            )
        backend = cv2.CAP_V4L2 if platform.system() == "Linux" else cv2.CAP_ANY
        capture = cv2.VideoCapture(index, backend)
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.settings.camera_width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.settings.camera_height)
        capture.set(cv2.CAP_PROP_FPS, self.settings.camera_fps)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture

    def _capture_loop(self) -> None:
        while not self._stop.is_set():
            revision = self._camera_revision
            index = self.settings.camera_index
            self.state.update(
                camera_index=index,
                camera_revision=revision,
                camera_open=False,
                message=f"Opening camera {index}",
            )
            capture = self._open_camera(index)
            self._capture = capture
            if not capture.isOpened():
                self.state.update(
                    service="DEGRADED",
                    tracking="NO_CAMERA",
                    message=f"Cannot open camera {index}. Try another index.",
                    camera_open=False,
                )
                self._jpeg = self._status_jpeg("No camera detected")
                capture.release()
                self._stop.wait(3)
                continue
            failures = 0
            while not self._stop.is_set() and revision == self._camera_revision:
                ok, frame = capture.read()
                now = time.monotonic()
                if not ok:
                    failures += 1
                    if not capture.isOpened() or failures >= 3:
                        break
                    continue
                failures = 0
                self._capture_times.append(now)
                with self._frame_lock:
                    self._frame = frame
                    self._frame_seq += 1
                    self._frame_time = now
                    seq = self._frame_seq
                try:
                    self.gesture_recorder.write(
                        {"frame_seq": seq, "capture_monotonic_s": round(now, 6)}, frame
                    )
                except (OSError, cv2.error):
                    name = self.gesture_recorder.stop()
                    LOGGER.exception("Could not write gesture video %s", name)
                    if name:
                        try:
                            self.gesture_recorder.finish(name, {"outcome": "write_failed"})
                        except OSError:
                            LOGGER.exception("Could not save video failure metadata")
                height, width = frame.shape[:2]
                current = self.state.snapshot()
                self.state.update(
                    camera_open=True,
                    resolution=[width, height],
                    capture_fps=self._fps(self._capture_times),
                    frames_captured=seq,
                    frames_skipped=max(0, seq - current["frames_inferred"] - 1),
                )
            capture.release()
            if revision != self._camera_revision:
                self.stop_recording()
            with self._frame_lock:
                self._frame = None
                self._jpeg = self._status_jpeg("Camera disconnected")
                self.gesture_recorder.stop()
            self._capture_times.clear()
            self.state.update(
                service="DEGRADED",
                tracking="NO_CAMERA",
                camera_open=False,
                message="Camera stopped delivering frames; retrying",
                capture_fps=0,
                body_landmarks=[],
                last_update_monotonic=None,
                capture_monotonic=None,
                resolution=[0, 0],
                pose_detected=False,
                face_detected=False,
                faces_detected=0,
                landmarks={},
                head={"yaw": None, "pitch": None, "roll": None},
                eyes=dict(NO_EYES),
            )
            self._stop.wait(1)

    def _load_models(self, *, desktop: bool = False) -> bool:
        try:
            import mediapipe as mp

            self._mp = mp
            if (
                not desktop
                and os.path.isfile("models/pose.task")
                and os.path.isfile("models/face.task")
            ):
                try:
                    vision = mp.tasks.vision
                    options = mp.tasks.BaseOptions
                    self._pose = vision.PoseLandmarker.create_from_options(
                        vision.PoseLandmarkerOptions(
                            base_options=options(
                                model_asset_path="models/pose.task", delegate=options.Delegate.GPU
                            )
                        )
                    )
                    self._face = vision.FaceLandmarker.create_from_options(
                        vision.FaceLandmarkerOptions(
                            base_options=options(
                                model_asset_path="models/face.task", delegate=options.Delegate.GPU
                            ),
                            num_faces=2,
                        )
                    )
                    self.backend = "mediapipe-gpu"
                    return True
                except Exception:
                    LOGGER.exception("GPU initialization failed; trying CPU")
                    self._close_models()
            self._pose = mp.solutions.pose.Pose(
                static_image_mode=False,
                model_complexity=1,
                smooth_landmarks=True,
                min_detection_confidence=0.5,
                min_tracking_confidence=0.5,
            )
            if not desktop or self.settings.face_tracking:
                self._face = mp.solutions.face_mesh.FaceMesh(
                    static_image_mode=False,
                    max_num_faces=2,
                    refine_landmarks=True,  # Adds the iris landmarks used for eye gaze.
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
            if desktop:
                self.backend = "mac-local-pose+face" if self._face else "mac-local-pose"
            return True
        except Exception as error:  # dashboard must remain reachable
            LOGGER.exception("Unable to initialize MediaPipe")
            self.state.update(service="DEGRADED", message=f"MediaPipe unavailable: {error}")
            return False

    def _close_models(self) -> None:
        for model in (self._pose, self._face):
            if model is not None:
                model.close()

    def _inference_loop(self) -> None:
        local = self.settings.inference_mode == "local"
        if local and not self._load_models(desktop=True):
            return
        last_seq = -1
        interval = 1.0 / max(1.0, self.settings.inference_fps)
        while not self._stop.is_set():
            revision = self._camera_revision
            started = time.monotonic()
            with self._frame_lock:
                if self._frame is None or self._frame_seq == last_seq:
                    frame = None
                else:
                    frame = self._frame.copy()
                    frame_time = self._frame_time
                    last_seq = self._frame_seq
            if frame is None:
                self.gesture_recorder.expire()
                self._stop.wait(0.02)
                continue
            try:
                event = (
                    self._process_frame(frame, frame_time) if local else self._remote_frame(frame)
                )
                annotated = self._annotate(frame, event)
            except (OSError, ValueError, KeyError, cv2.error) as error:
                with self._frame_lock:
                    self._jpeg = self._status_jpeg("Inference unavailable")
                self.state.update(
                    service="DEGRADED",
                    tracking="LOST",
                    message=str(error),
                    pose_detected=False,
                    face_detected=False,
                    faces_detected=0,
                    landmarks={},
                    head={"yaw": None, "pitch": None, "roll": None},
                    eyes=dict(NO_EYES),
                    inference_fps=0,
                    frame_age_ms=None,
                    inference_ms=None,
                )
                self._inference_times.clear()
                self._stop.wait(0.5)
                continue
            now = time.monotonic()
            if revision != self._camera_revision or not self.state.snapshot()["camera_open"]:
                continue
            self._inference_times.append(now)
            elapsed_ms = (now - started) * 1000
            event.update(
                {
                    "frame_seq": last_seq,
                    "capture_monotonic_s": round(frame_time, 6),
                    "frame_age_ms": round((now - frame_time) * 1000, 1),
                    "inference_ms": round(elapsed_ms, 1),
                    "monotonic_s": round(now, 6),
                }
            )
            encoded_frame = self._resize_preview(annotated)
            ok, encoded = cv2.imencode(
                ".jpg", encoded_frame, [cv2.IMWRITE_JPEG_QUALITY, self.settings.jpeg_quality]
            )
            if ok:
                with self._frame_lock:
                    self._jpeg = encoded.tobytes()
            self.recorder.write(event, annotated)
            self.state.update(
                service="RUNNING",
                tracking=event["tracking"],
                message=event["message"],
                backend=event["backend"],
                pose_detected=event["pose_detected"],
                faces_detected=event["faces_detected"],
                face_detected=event["faces_detected"] == 1,
                landmarks=event["landmark_visibility"],
                head=event["head"],
                eyes=event.get("eyes") or dict(NO_EYES),
                inference_fps=self._fps(self._inference_times),
                inference_ms=round(elapsed_ms, 1),
                frame_age_ms=event["frame_age_ms"],
                frames_inferred=self.state.snapshot()["frames_inferred"] + 1,
                last_update_monotonic=now,
                capture_monotonic=frame_time,
                body_landmarks=event["body_landmarks"],
            )
            remaining = interval - (time.monotonic() - started)
            if remaining > 0:
                self._stop.wait(remaining)

    def _remote_frame(self, frame):
        ok, jpeg = cv2.imencode(".jpg", frame)
        if not ok:
            raise ValueError("Could not encode camera frame")
        request = Request(
            self.settings.remote_url.rstrip("/") + "/infer",
            data=jpeg.tobytes(),
            headers={"Content-Type": "image/jpeg"},
        )
        with urlopen(request, timeout=3) as response:
            return json.load(response)

    def _annotate(self, frame, event):
        height, width = frame.shape[:2]
        body = event["body_landmarks"]
        if body:
            points = [(int(p[0] * width), int(p[1] * height)) for p in body]
            for a, b in BODY_EDGES:
                if min(body[a][3], body[b][3]) >= self.settings.pose_visibility_threshold:
                    cv2.line(frame, points[a], points[b], (130, 220, 100), 2)
            for index in IMPORTANT_POSE.values():
                if body[index][3] >= self.settings.pose_visibility_threshold:
                    cv2.circle(frame, points[index], 5, (0, 255, 255), -1)
        bounds = event.pop("face_bounds")
        if bounds:
            x1, y1, x2, y2 = bounds
            cv2.rectangle(
                frame,
                (int(x1 * width), int(y1 * height)),
                (int(x2 * width), int(y2 * height)),
                (255, 180, 80),
                2,
            )
        return frame

    def _process_frame(self, frame, frame_time: float):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        if self.backend == "mediapipe-gpu":
            from mediapipe.framework.formats import landmark_pb2

            def as_proto(points):
                return landmark_pb2.NormalizedLandmarkList(
                    landmark=[
                        landmark_pb2.NormalizedLandmark(
                            x=p.x, y=p.y, z=p.z, visibility=p.visibility, presence=p.presence
                        )
                        for p in points
                    ]
                )

            image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
            poses = self._pose.detect(image).pose_landmarks
            face_points = self._face.detect(image).face_landmarks
            pose_result = SimpleNamespace(pose_landmarks=as_proto(poses[0]) if poses else None)
            face_result = SimpleNamespace(
                multi_face_landmarks=[as_proto(points) for points in face_points]
            )
        else:
            pose_result = self._pose.process(rgb)
            face_result = self._face.process(rgb) if self._face else None
        rgb.flags.writeable = True
        pose_detected = pose_result.pose_landmarks is not None
        faces = (face_result.multi_face_landmarks or []) if face_result else []
        face_detected = len(faces) == 1
        visibility: dict[str, float | None] = {}
        if pose_detected:
            landmarks = pose_result.pose_landmarks.landmark
            visibility = {
                name: round(float(landmarks[index].visibility), 3)
                for name, index in IMPORTANT_POSE.items()
            }
        head = {"yaw": None, "pitch": None, "roll": None}
        eyes = dict(NO_EYES)
        face_bounds = None
        if face_detected:
            height, width = frame.shape[:2]
            points = faces[0].landmark
            xs, ys = [p.x for p in points], [p.y for p in points]
            face_bounds = [min(xs), min(ys), max(xs), max(ys)]
            x1, y1, x2, y2 = face_bounds
            face_width, face_height = x2 - x1, y2 - y1
            body_nose = landmarks[0] if pose_detected else None
            same_player = body_nose is None or (
                x1 - face_width * 0.15 <= body_nose.x <= x2 + face_width * 0.15
                and y1 - face_height * 0.15 <= body_nose.y <= y2 + face_height * 0.15
            )
            if same_player:
                try:
                    head = estimate_head_pose(points, width, height) or head
                    if head["yaw"] is not None:
                        eyes = estimate_eye_gaze(points, width, height)
                except cv2.error:
                    LOGGER.debug("Head pose solve failed", exc_info=True)
        required = [
            visibility.get(name, 0.0) or 0.0
            for name in (
                "left_hip",
                "right_hip",
                "left_knee",
                "right_knee",
                "left_ankle",
                "right_ankle",
            )
        ]
        body_good = (
            pose_detected and min(required, default=0.0) >= self.settings.pose_visibility_threshold
        )
        if body_good and (face_detected or self._face is None):
            tracking = "TRACKED"
            message = "Body and one face tracked" if face_detected else "Body tracked"
        elif pose_detected or faces:
            tracking, message = (
                "PARTIAL",
                "Reposition until hips, knees, and ankles are clearly visible",
            )
        else:
            tracking, message = "LOST", "No body detected"
        if len(faces) > 1:
            tracking, message = "PARTIAL", "Multiple faces detected; only one player is supported"
        return {
            "face_bounds": face_bounds,
            "backend": self.backend,
            "tracking": tracking,
            "message": message,
            "pose_detected": pose_detected,
            "faces_detected": len(faces),
            "landmark_visibility": visibility,
            "body_landmarks": [
                [point.x, point.y, point.z, point.visibility]
                for point in pose_result.pose_landmarks.landmark
            ]
            if pose_detected
            else [],
            "head": head,
            "eyes": eyes,
            "capture_monotonic_s": round(frame_time, 6),
        }

    def _resize_preview(self, frame):
        width = frame.shape[1]
        if width <= self.settings.preview_width:
            return frame
        scale = self.settings.preview_width / width
        return cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    @staticmethod
    def _status_jpeg(message: str) -> bytes:
        import numpy as np

        image = np.full((540, 960, 3), (15, 23, 42), dtype=np.uint8)
        cv2.putText(image, message, (70, 280), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (230, 238, 255), 2)
        ok, encoded = cv2.imencode(".jpg", image)
        return encoded.tobytes() if ok else b""
