import json

import pytest

from gesture_game.user_settings import SETTINGS_VERSION, ControllerSettings, load, save, to_sensor_axes, upgrade


def test_old_axes_in_forward_left_up_terms_become_the_same_raw_sensor_axes(tmp_path):
    # Saved before version 2 with the sensor mounted forward = -Z, up = +X (left = up x forward = +Y).
    old = {"orient_forward": "-z", "orient_up": "+x", "axis_x": "+x", "axis_y": "+y", "axis_yaw": "-z",
           "scroll_axis_y": "-x", "scroll_axis_x": "off", "x_speed": 1.5, "y_speed": 2.0, "z_speed": 3.0,
           "follow_gravity": True}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(old))
    settings, error = load(path, ControllerSettings())
    assert error is None
    assert (settings.axis_x, settings.axis_y, settings.axis_yaw) == ("-z", "+y", "-x")
    assert (settings.scroll_axis_y, settings.scroll_axis_x) == ("+z", "off")
    assert (settings.x_speed, settings.y_speed, settings.z_speed) == (3.0, 2.0, 1.5)
    assert settings.follow_gravity_pitch and settings.follow_gravity_twist and not settings.follow_gravity_roll
    assert settings.settings_version == SETTINGS_VERSION
    save(path, settings)  # Saved again: version 2, so not converted a second time.
    assert load(path, ControllerSettings())[0] == settings


def test_new_settings_are_left_alone():
    data = {"settings_version": 2, "axis_x": "+x", "orient_forward": "-z", "orient_up": "+x"}
    assert to_sensor_axes(data) == data


def test_the_briefly_per_axis_follow_gravity_switches_load_as_roles():
    settings = ControllerSettings(follow_gravity_x=True, follow_gravity_y=False, follow_gravity_z=True)
    assert settings.mouse_settings().follow_gravity_axes == (True, False, True)


def test_scroll_speed_and_the_old_acceleration_switch(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"settings_version": 3, "scroll_mode": "speed", "scroll_speed": 2.2,
                                "scroll_acceleration": True}))
    settings, error = load(path, ControllerSettings())
    assert error is None and settings.scroll_speed == 2.2 and settings.scroll_acceleration == 0.5
    assert settings.mouse_settings().scroll_rate == pytest.approx(66.0)  # 1x = 30 px/s per degree.
    assert ControllerSettings(scroll_acceleration=False).scroll_acceleration == 0.0
    assert upgrade({"settings_version": 2, "scroll_speed": 0.1})["scroll_speed"] == 0.1
