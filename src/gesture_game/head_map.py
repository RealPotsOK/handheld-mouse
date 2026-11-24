"""Uncalibrated head-to-desktop map and display geometry helpers.

The default map is affine: point = matrix @ (yaw, pitch) + offset, in global display points.
It is derived from the main display (a head turn of ``yaw_range`` degrees reaches its edge) and
extends past it, so other displays are reachable. Calibrated gaze lives in ``gaze.py``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .mouse_output import Rect

Pose = tuple[float, float]
Point = tuple[float, float]


def display_center(rect: Rect) -> Point:
    return rect[0] + rect[2] / 2, rect[1] + rect[3] / 2


def snap_to_displays(point: Point, displays: list[Rect]) -> Point:
    """Return ``point`` if it is on a display, else the nearest point on any display."""
    best: Point | None = None
    best_distance = math.inf
    for left, top, width, height in displays:
        candidate = (
            min(max(point[0], left), left + width - 1),
            min(max(point[1], top), top + height - 1),
        )
        distance = math.dist(candidate, point)
        if distance < best_distance:
            best, best_distance = candidate, distance
    return best if best is not None else point


def display_index(point: Point, displays: list[Rect]) -> int | None:
    for index, (left, top, width, height) in enumerate(displays):
        if left <= point[0] < left + width and top <= point[1] < top + height:
            return index
    return None


def layout_key(displays: list[Rect]) -> list[list[int]]:
    return sorted([round(value) for value in rect] for rect in displays)


@dataclass
class HeadMap:
    matrix: tuple[tuple[float, float], tuple[float, float]]
    offset: tuple[float, float]
    calibrated_displays: int = 0
    uses_eyes = False

    def apply(self, pose: Pose) -> Point:
        (a, b), (c, d) = self.matrix
        return (
            a * pose[0] + b * pose[1] + self.offset[0],
            c * pose[0] + d * pose[1] + self.offset[1],
        )

    def recentered(self, pose: Pose, point: Point) -> HeadMap:
        """Same scale, shifted so that ``pose`` maps to ``point``."""
        mapped = self.apply(pose)
        return HeadMap(
            self.matrix,
            (self.offset[0] + point[0] - mapped[0], self.offset[1] + point[1] - mapped[1]),
            self.calibrated_displays,
        )

    @classmethod
    def default(cls, main: Rect, neutral: Pose, yaw_range: float, pitch_range: float) -> HeadMap:
        scale_x = 0.5 * main[2] / yaw_range
        scale_y = 0.5 * main[3] / pitch_range
        base = cls(((scale_x, 0.0), (0.0, scale_y)), (0.0, 0.0))
        return base.recentered(neutral, display_center(main))
