"""Settings the user changes on the web page, saved as JSON and loaded at the next start."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .controller import PIN_NAMES
from .mouse_control import DEFAULT_BUTTONS, DEFAULT_PINS, ROLES, MouseSettings, orientation, parse_axis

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
# Edge speed 1x: pointer points/s per degree past the edge.
EDGE_SPEED_BASE = 40.0
# Scroll speed 1x (speed mode): scroll px/s per degree of tilt past the dead zone.
SCROLL_SPEED_BASE = 30.0

# Shown on the page.
BUTTON_LABELS = {"GAZE": "Top", "MOVE": "Thumb", "LEFT": "Index finger", "RIGHT": "Middle finger",
                 "SCROLL": "Ring finger"}
ROLE_LABELS = {
    "toggle_move": "Toggle pointer movement",
    "left_click": "Left click (hold to drag, double-click)",
    "right_click": "Right click (hold to drag)",
    "scroll": "Scroll: hold and rotate · tap for middle click",
    "escape_back": "Escape on tap · Back when held",
    "pause_move": "Pause pointer while held",
    "middle_click": "Middle click",
    "escape": "Escape",
    "back": "Back",
    "none": "Nothing",
}
AXIS_LABELS = {  # Raw sensor axes.
    "+x": "X", "-x": "X reversed (−X)",
    "+y": "Y", "-y": "Y reversed (−Y)",
    "+z": "Z", "-z": "Z reversed (−Z)",
    "off": "Off",
}
# 2: every axis setting is a raw sensor axis (1: in forward / left / up terms).
# 3: (briefly scroll speed 1x was a fifth; it is back, so nothing to convert.)
SETTINGS_VERSION = 3


PIN_LABELS = {
    "D0": "D0 (GPIO1)", "D1": "D1 (GPIO2)", "D2": "D2 (GPIO3)", "D3": "D3 (GPIO4)",
    "D6": "D6 (GPIO43)", "D7": "D7 (GPIO44)", "D8": "D8 (GPIO7)", "D9": "D9 (GPIO8)",
    "D10": "D10 (GPIO9)", "none": "Not connected",
}


class ControllerSettings(BaseModel):
    settings_version: int = SETTINGS_VERSION
    # Wiring: which pin each button is on, and how the motion sensor is mounted.
    pins: dict[ButtonName, Pin] = Field(default_factory=lambda: dict(DEFAULT_PINS))
    orient_forward: Axis = "+x"  # Sensor axis pointing forward (the roll axis) and up, when held
    orient_up: Axis = "+z"       # normally. Only follow gravity uses these.
    # Every axis below is a raw sensor axis.
    axis_x: Axis = "+x"                      # Rotation that moves the pointer right.
    axis_y: Axis = "+y"                      # Rotation that moves the pointer down.
    axis_yaw: Axis | Literal["off"] = "-z"   # Extra rotation added to horizontal motion.
    pointer_speed: float = Field(1.0, ge=0.1, le=5.0)
    x_speed: float = Field(1.0, ge=0.1, le=5.0)  # Per sensor axis, on top of pointer_speed.
    y_speed: float = Field(1.0, ge=0.1, le=5.0)
    z_speed: float = Field(1.0, ge=0.1, le=5.0)
    acceleration: float = Field(1.0, ge=0.0, le=1.0)  # 1 = fast flicks go further, 0 = none.
    # Follow gravity, per role: turning is measured about level, world-fixed directions instead.
    follow_gravity_roll: bool = False
    follow_gravity_pitch: bool = True
    follow_gravity_twist: bool = True
    follow_gravity_steady: bool = True  # Follow how it is held, not a quick movement's own roll.
    straighten: float = Field(0.0, ge=-30.0, le=30.0)  # Degrees moving straight up drifts right (corrected).
    # Edge turning: past an edge angle from the centre, the pointer keeps moving like a joystick.
    edge_turn: bool = False
    edge_angle: float = Field(35.0, ge=5.0, le=90.0)    # Left / right edge, degrees from the centre.
    edge_angle_y: float = Field(0.0, ge=0.0, le=90.0)   # Up / down edge (0: off).
    edge_speed: float = Field(1.0, ge=0.1, le=5.0)      # 1x = EDGE_SPEED_BASE points/s per degree past.
    edge_acceleration: float = Field(0.0, ge=0.0, le=1.0)
    scroll_axis_y: Axis | Literal["off"] = "+y"       # Ring held: rotation that scrolls down ...
    scroll_axis_x: Axis | Literal["off"] = "+x"       # ... and right.
    scroll_distance: float = Field(1.0, ge=0.1, le=5.0)  # 1x = SCROLL_BASE scroll px per pointer point.
    scroll_smoothing: float = Field(0.08, ge=0.0, le=0.3)  # Seconds the scroll motion is averaged over.
    scroll_mode: Literal["move", "speed"] = "move"  # Follow the motion, or tilt sets a speed.
    scroll_speed: float = Field(1.0, ge=0.1, le=5.0)  # Speed mode: 1x = SCROLL_SPEED_BASE px/s per degree.
    scroll_deadzone: float = Field(2.0, ge=0.0, le=15.0)  # Speed mode: degrees of tilt that do nothing.
    scroll_acceleration: float = Field(0.0, ge=0.0, le=1.0)  # Speed mode: 0 = speed in step with the
    # tilt; more makes small tilts slower and big ones faster (50% = with the square of the tilt).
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

    @model_validator(mode="before")
    @classmethod
    def _one_follow_gravity_switch(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        # Saved before follow gravity was per role: one switch for pitch and twist ...
        if "follow_gravity" in data:
            old = bool(data.pop("follow_gravity"))
            data.setdefault("follow_gravity_pitch", old)
            data.setdefault("follow_gravity_twist", old)
        # Scroll acceleration was briefly on / off: on is the square of the tilt, 50 %.
        if isinstance(data.get("scroll_acceleration"), bool):
            data["scroll_acceleration"] = 0.5 if data["scroll_acceleration"] else 0.0
        # ... or briefly per controller axis X / Y / Z.
        for axis, role in (("x", "roll"), ("y", "pitch"), ("z", "twist")):
            if "follow_gravity_" + axis in data:
                data.setdefault("follow_gravity_" + role, bool(data.pop("follow_gravity_" + axis)))
        return data

    @model_validator(mode="after")
    def _orientation_is_possible(self) -> ControllerSettings:
        if self.orient_forward[1] == self.orient_up[1]:
            raise ValueError("Forward and up must be different sensor axes")
        return self

    def mouse_settings(self) -> MouseSettings:
        return MouseSettings(
            pins=dict(self.pins),
            orient_forward=self.orient_forward,
            orient_up=self.orient_up,
            axis_x=self.axis_x,
            axis_y=self.axis_y,
            axis_yaw=self.axis_yaw,
            gain_slow=MouseSettings.gain_slow * self.pointer_speed,
            gain_fast=MouseSettings.gain_fast * self.pointer_speed,
            gain_flat=MouseSettings.gain_flat * self.pointer_speed,
            acceleration=self.acceleration,
            follow_gravity_axes=(self.follow_gravity_roll, self.follow_gravity_pitch, self.follow_gravity_twist),
            posture_settle_s=0.5 if self.follow_gravity_steady else 0.0,
            up_skew=math.tan(math.radians(self.straighten)),
            axis_gain_x=self.x_speed,
            axis_gain_y=self.y_speed,
            axis_gain_z=self.z_speed,
            edge_turn=self.edge_turn,
            edge_angle_x=self.edge_angle,
            edge_angle_y=self.edge_angle_y,
            edge_rate=self.edge_speed * EDGE_SPEED_BASE,
            edge_acceleration=self.edge_acceleration,
            scroll_axis_x=self.scroll_axis_x,
            scroll_axis_y=self.scroll_axis_y,
            scroll_scale=self.scroll_distance * SCROLL_BASE,
            scroll_smoothing_s=self.scroll_smoothing,
            scroll_mode=self.scroll_mode,
            scroll_rate=self.scroll_speed * SCROLL_SPEED_BASE,
            scroll_deadzone_deg=self.scroll_deadzone,
            scroll_acceleration=self.scroll_acceleration,
        )


_AXIS_KEYS = ("axis_x", "axis_y", "axis_yaw", "scroll_axis_y", "scroll_axis_x")


def to_sensor_axes(data: Any) -> Any:
    """Settings saved before version 2 had their axes in forward / left / up terms (through the
    sensor orientation); turn them into the same raw sensor axes, so nothing moves differently."""
    if not isinstance(data, dict) or data.get("settings_version", 1) >= 2:
        return data
    data = dict(data)
    try:
        mapping = orientation(data.get("orient_forward", "+x"), data.get("orient_up", "+z"))
    except ValueError:
        mapping = orientation("+x", "+z")
    for key in _AXIS_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value != "off":
            role, sign = parse_axis(value)
            index, mount = mapping[role]
            data[key] = ("-" if sign * mount < 0 else "+") + "xyz"[index]
    speeds = [data.get(key) for key in ("x_speed", "y_speed", "z_speed")]
    for role, speed in enumerate(speeds):
        if speed is not None:
            data["xyz"[mapping[role][0]] + "_speed"] = speed
    data["settings_version"] = 2
    return data


def upgrade(data: Any) -> Any:
    """Settings as saved by any earlier version, in today's terms, moving and scrolling the same."""
    if not isinstance(data, dict):
        return data
    data = to_sensor_axes(data)
    if data.get("settings_version", 1) < 3:
        data = dict(data)
        data["settings_version"] = 3
    return data


def load(path: Path, defaults: ControllerSettings) -> tuple[ControllerSettings, str | None]:
    """Saved settings, or ``defaults`` with a message when the file is missing or unreadable."""
    if not path.is_file():
        return defaults, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ControllerSettings.model_validate(upgrade(data)), None
    except (OSError, ValueError, ValidationError) as error:
        return defaults, f"Could not read {path}, using defaults: {error}"


def save(path: Path, settings: ControllerSettings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(settings.model_dump_json(indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
