from __future__ import annotations

import cv2
import numpy as np

# Stable FaceMesh points: nose, chin, outer eye corners, and mouth corners.
FACE_INDICES = (1, 152, 33, 263, 61, 291)
MODEL_POINTS = np.array(
    [
        (0.0, 0.0, 0.0),
        (0.0, -63.6, -12.5),
        (-43.3, 32.7, -26.0),
        (43.3, 32.7, -26.0),
        (-28.9, -28.9, -24.1),
        (28.9, -28.9, -24.1),
    ],
    dtype=np.float64,
)
# The template points toward +Z with Y up. A frontal face in OpenCV points
# toward the camera (-Z), with the top of the image at negative Y.
FRONTAL_ROTATION = np.diag([1.0, -1.0, -1.0])
# Roughly where the head turns about, in template millimetres: level with the eyes, behind them.
# Its position changes when the user leans or moves nearer/farther, but hardly when they only turn.
HEAD_CENTRE = np.array((0.0, 20.0, -95.0))


def estimate_head_pose(landmarks: list, width: int, height: int) -> dict[str, float] | None:
    image_points = np.array(
        [(landmarks[index].x * width, landmarks[index].y * height) for index in FACE_INDICES],
        dtype=np.float64,
    )
    if not np.isfinite(image_points).all():
        return None
    focal_length = float(width)
    camera_matrix = np.array(
        [[focal_length, 0, width / 2], [0, focal_length, height / 2], [0, 0, 1]],
        dtype=np.float64,
    )
    success, rotation, translation = cv2.solvePnP(
        MODEL_POINTS,
        image_points,
        camera_matrix,
        np.zeros((4, 1), dtype=np.float64),
        flags=cv2.SOLVEPNP_ITERATIVE,
    )
    if not success or not np.isfinite(rotation).all() or not np.isfinite(translation).all():
        return None
    matrix, _ = cv2.Rodrigues(rotation)
    camera_points = MODEL_POINTS @ matrix.T + translation.ravel()
    if camera_points[:, 2].min() <= 0 or matrix[2, 2] >= 0:
        return None
    reprojected, _ = cv2.projectPoints(MODEL_POINTS, rotation, translation, camera_matrix, None)
    error = np.sqrt(np.mean(np.sum((image_points - reprojected[:, 0]) ** 2, axis=1)))
    eye_span = np.linalg.norm(image_points[2] - image_points[3])
    if eye_span < 12 or error > 0.2 * eye_span:
        return None
    angles = cv2.RQDecomp3x3(matrix @ FRONTAL_ROTATION.T)[0]
    centre = matrix @ HEAD_CENTRE + translation.ravel()  # Camera frame, mm: x right, y down, z away.
    return {
        "pitch": round(float(angles[0]), 1),
        "yaw": round(float(angles[1]), 1),
        "roll": round(float(angles[2]), 1),
        # Head centre in cm relative to the camera (approximate scale: the focal length is guessed).
        "x": round(float(centre[0]) / 10, 2),
        "y": round(float(centre[1]) / 10, 2),
        "z": round(float(centre[2]) / 10, 2),
    }


# Refined FaceMesh / FaceLandmarker eye points (478-landmark topology).
# Each eye: image-left corner, image-right corner, upper lid, lower lid, iris centre.
EYES = ((33, 133, 159, 145, 468), (362, 263, 386, 374, 473))
NO_EYES = {"x": None, "y": None, "open": None}


def estimate_eye_gaze(landmarks: list, width: int, height: int) -> dict[str, float | None]:
    """Iris position inside each eye, averaged over both eyes.

    ``x`` is the iris position along the corner-to-corner line (0 at the image-left corner,
    1 at the image-right corner) minus 0.5. ``y`` is the iris distance below that line divided
    by the eye width. ``open`` is lid separation divided by eye width; it drops during blinks.
    Returns ``NO_EYES`` when iris landmarks are unavailable or implausible.
    """
    if len(landmarks) < 478:
        return dict(NO_EYES)
    horizontal, vertical, openness = [], [], []
    for left, right, upper, lower, iris in EYES:
        pts = {
            index: np.array((landmarks[index].x * width, landmarks[index].y * height))
            for index in (left, right, upper, lower, iris)
        }
        axis = pts[right] - pts[left]
        eye_width = float(np.linalg.norm(axis))
        if not np.isfinite(eye_width) or eye_width < 6:
            return dict(NO_EYES)
        unit = axis / eye_width
        normal = np.array((-unit[1], unit[0]))  # Points down in image coordinates.
        offset = pts[iris] - pts[left]
        along = float(offset @ unit) / eye_width
        if not -0.25 <= along <= 1.25:
            return dict(NO_EYES)
        horizontal.append(along - 0.5)
        vertical.append(float(offset @ normal) / eye_width)
        openness.append(float(np.linalg.norm(pts[upper] - pts[lower])) / eye_width)
    return {
        "x": round(sum(horizontal) / 2, 4),
        "y": round(sum(vertical) / 2, 4),
        "open": round(sum(openness) / 2, 4),
    }
