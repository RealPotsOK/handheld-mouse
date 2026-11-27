"""Settings the user changes on the web page, saved as JSON and loaded at the next start."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .controller import PIN_NAMES
from .mouse_control import DEFAULT_BUTTONS, DEFAULT_PINS, ROLES, MouseSettings

Axis = Literal["+x", "-x", "+y", "-y", "+z", "-z"]
Pin = Literal["D0", "D1", "D2", "D3", "D6", "D7", "D8", "D9", "D10", "none"]
assert set(Pin.__args__) == {*PIN_NAMES, "none"}  # type: ignore[attr-defined]
ButtonName = Literal["GAZE", "MOVE", "LEFT", "RIGHT", "SCROLL"]
Role = Literal[
    "toggle_move", "left_click", "right_click", "scroll", "escape_back",
    "pause_move", "middle_click", "escape", "back", "none",
]
assert set(Role.__args__) == set(ROLES)  # type: ignore[attr-defined]

# Scroll distance 1x: scroll pixels per point the pointer would move for the same rotation. Scrolling
# the pointer's full distance was far too fast; 1x is what felt right in testing.
SCROLL_BASE = 0.02

# Shown on the page.
BUTTON_LABELS = {"GAZE": "Top", "MOVE": "Thumb", "LEFT": "Index finger", "RIGHT": "Middle finger",
                 "SCROLL": "Ring finger"}
ROLE_LABELS = {
    "toggle_move": "Toggle pointer movement",
    "left_click": "Left click (hold to drag, double-click)",
    "right_click": "Right click (hold to drag)",
    "scroll": "Scroll: hold and rotate (follows the controller) · tap for middle click",
    "escape_back": "Escape on tap · Back when held",
    "pause_move": "Pause pointer while held",
    "middle_click": "Middle click",
    "escape": "Escape",
    "back": "Back",
    "none": "Nothing",
}
AXIS_LABELS = {
    "+x": "Roll (X)", "-x": "Roll reversed (−X)",
    "+y": "Pitch (Y)", "-y": "Pitch reversed (−Y)",
    "+z": "Twist (Z)", "-z": "Twist reversed (−Z)",
    "off": "Off",
}


PIN_LABELS = {
    "D0": "D0 (GPIO1)", "D1": "D1 (GPIO2)", "D2": "D2 (GPIO3)", "D3": "D3 (GPIO4)",
    "D6": "D6 (GPIO43)", "D7": "D7 (GPIO44)", "D8": "D8 (GPIO7)", "D9": "D9 (GPIO8)",
    "D10": "D10 (GPIO9)", "none": "Not connected",
}


class ControllerSettings(BaseModel):
    # Wiring: which pin each button is on, and how the motion sensor is mounted.
    pins: dict[ButtonName, Pin] = Field(default_factory=lambda: dict(DEFAULT_PINS))
    orient_forward: Axis = "+x"  # Sensor axis pointing forward (the controller's roll axis) ...
    orient_up: Axis = "+z"       # ... and up, when held normally.
    # Set by Detect orientation: rows forward / left / up in sensor axes, with forward exactly the
    # axis the wrist rolls about. Overrides orient_forward / orient_up (which then show the nearest
    # sensor axes); picking those by hand clears it.
    orient_matrix: list[list[float]] | None = None
    axis_x: Axis = "+x"                      # Rotation that moves the pointer right.
    axis_y: Axis = "+y"                      # Rotation that moves the pointer down.
    axis_yaw: Axis | Literal["off"] = "-z"   # Extra rotation added to horizontal motion.
    pointer_speed: float = Field(1.0, ge=0.1, le=5.0)
    x_speed: float = Field(1.0, ge=0.1, le=5.0)  # Per sensor axis, on top of pointer_speed.
    y_speed: float = Field(1.0, ge=0.1, le=5.0)
    z_speed: float = Field(1.0, ge=0.1, le=5.0)
    acceleration: float = Field(1.0, ge=0.0, le=1.0)  # 1 = fast flicks go further, 0 = none.
    follow_gravity: bool = True  # Rolled: pitch and twist blend so up / down stays world up / down.
    scroll_axis_y: Axis | Literal["off"] = "+y"       # Ring held: rotation that scrolls down ...
    scroll_axis_x: Axis | Literal["off"] = "+x"       # ... and right.
    scroll_distance: float = Field(1.0, ge=0.1, le=5.0)  # 1x = SCROLL_BASE scroll px per pointer point.
    scroll_smoothing: float = Field(0.08, ge=0.0, le=0.3)  # Seconds the scroll motion is averaged over.
    buttons: dict[ButtonName, Role] = Field(default_factory=lambda: dict(DEFAULT_BUTTONS))
    auto_arm: bool = False

    @field_validator("buttons")
    @classmethod
    def _every_button(cls, value: dict[str, str]) -> dict[str, str]:
        return {**DEFAULT_BUTTONS, **value}

    @field_validator("pins")
    @classmethod
    def _every_pin(cls, value: dict[str, str]) -> dict[str, str]:
        return {**DEFAULT_PINS, **value}

    @model_validator(mode="after")
    def _orientation_is_possible(self) -> ControllerSettings:
        if self.orient_forward[1] == self.orient_up[1]:
            raise ValueError("Forward and up must be different sensor axes")
        m = self.orient_matrix
        if m is not None:
            if len(m) != 3 or any(len(row) != 3 for row in m):
                raise ValueError("orient_matrix must be 3 x 3")
            if not all(math.isfinite(value) for row in m for value in row):
                raise ValueError("orient_matrix must be finite")
            for i in range(3):
                for j in range(3):
                    dot = sum(m[i][k] * m[j][k] for k in range(3))
                    if abs(dot - (1.0 if i == j else 0.0)) > 0.02:
                        raise ValueError("orient_matrix rows must be perpendicular unit vectors")
            det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                   - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                   + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
            if det < 0:
                raise ValueError("orient_matrix must be right-handed (left = up x forward)")
        return self

    def mouse_settings(self) -> MouseSettings:
        return MouseSettings(
            pins=dict(self.pins),
            orient_forward=self.orient_forward,
            orient_up=self.orient_up,
            orient_matrix=[list(row) for row in self.orient_matrix] if self.orient_matrix else None,
            axis_x=self.axis_x,
            axis_y=self.axis_y,
            axis_yaw=self.axis_yaw,
            gain_slow=MouseSettings.gain_slow * self.pointer_speed,
            gain_fast=MouseSettings.gain_fast * self.pointer_speed,
            gain_flat=MouseSettings.gain_flat * self.pointer_speed,
            acceleration=self.acceleration,
            follow_gravity=self.follow_gravity,
            axis_gain_x=self.x_speed,
            axis_gain_y=self.y_speed,
            axis_gain_z=self.z_speed,
            scroll_axis_x=self.scroll_axis_x,
            scroll_axis_y=self.scroll_axis_y,
            scroll_scale=self.scroll_distance * SCROLL_BASE,
            scroll_smoothing_s=self.scroll_smoothing,
        )


def load(path: Path, defaults: ControllerSettings) -> tuple[ControllerSettings, str | None]:
    """Saved settings, or ``defaults`` with a message when the file is missing or unreadable."""
    if not path.is_file():
        return defaults, None
    try:
        return ControllerSettings.model_validate(json.loads(path.read_text(encoding="utf-8"))), None
    except (OSError, ValueError, ValidationError) as error:
        return defaults, f"Could not read {path}, using defaults: {error}"


def save(path: Path, settings: ControllerSettings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(settings.model_dump_json(indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
