import pytest

from gesture_game.head_map import HeadMap, display_index, snap_to_displays

MAIN = (0.0, 0.0, 1512.0, 982.0)
LEFT_TOP = (-1768.0, -1080.0, 1920.0, 1080.0)
RIGHT_TOP = (152.0, -1080.0, 1920.0, 1080.0)


def test_default_map_centres_neutral_on_main_display():
    head_map = HeadMap.default(MAIN, (5.0, -2.0), yaw_range=22, pitch_range=14)
    assert head_map.apply((5.0, -2.0)) == pytest.approx((756.0, 491.0))
    assert head_map.apply((27.0, -2.0))[0] == pytest.approx(1512.0)  # 22 deg reaches the edge.


def test_snap_and_display_index():
    displays = [MAIN, LEFT_TOP, RIGHT_TOP]
    assert snap_to_displays((-3000.0, 500.0), displays) == (-1768.0, -1.0)
    assert snap_to_displays((100.0, 100.0), displays) == (100.0, 100.0)
    assert display_index((-100.0, -10.0), displays) == 1
    assert display_index((-100.0, 10.0), displays) is None
