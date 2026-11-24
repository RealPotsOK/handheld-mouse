from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from gesture_game.head_pose import FACE_INDICES, MODEL_POINTS, estimate_head_pose


@pytest.mark.parametrize(
    ("angles", "axis", "expected"),
    [
        ((0, 0, 0), "pitch", 0),
        ((10, 0, 0), "pitch", 10),
        ((-10, 0, 0), "pitch", -10),
        ((0, 15, 0), "yaw", 15),
        ((0, -15, 0), "yaw", -15),
    ],
)
def test_head_pose_angles_relative_to_frontal_camera(angles, axis, expected):
    width, height = 1280, 720
    camera = np.array([[width, 0, width / 2], [0, width, height / 2], [0, 0, 1]], dtype=float)
    frontal = np.diag([1.0, -1.0, -1.0])
    turn = cv2.Rodrigues(np.deg2rad(angles))[0]
    rotation = cv2.Rodrigues(turn @ frontal)[0]
    image, _ = cv2.projectPoints(MODEL_POINTS, rotation, np.array([0.0, 0.0, 1200.0]), camera, None)
    face = [None] * (max(FACE_INDICES) + 1)
    for index, (x, y) in zip(FACE_INDICES, image[:, 0]):
        face[index] = SimpleNamespace(x=x / width, y=y / height)
    result = estimate_head_pose(face, width, height)
    assert result is not None
    assert result[axis] == pytest.approx(expected, abs=0.1)
