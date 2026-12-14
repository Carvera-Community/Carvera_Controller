"""Mouse-wheel zoom direction follows the gcode_zoom_revert setting."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from kivy.clock import Clock
from kivy.config import ConfigParser

from carveracontroller.GcodeViewer import GCodeViewer


def _viewer() -> GCodeViewer:
    viewer = GCodeViewer.__new__(GCodeViewer)
    viewer.collide_point = lambda *_: True
    viewer._handle_view_cube_touch = lambda _touch: False
    viewer.m_xRot = viewer.m_yRot = viewer.m_xPan = viewer.m_yPan = 0.0
    viewer.zoom_in = MagicMock()
    viewer.zoom_out = MagicMock()
    viewer.update_proj = MagicMock()
    viewer.update_view = MagicMock()
    return viewer


def _scroll(button):
    return SimpleNamespace(
        pos=(50, 50),
        ud={},
        profile=["button"],
        button=button,
        is_mouse_scrolling=True,
        is_double_tap=False,
    )


@pytest.mark.parametrize(
    ("revert", "button", "expected"),
    [
        (False, "scrollup", "zoom_in"),
        (False, "scrolldown", "zoom_out"),
        (True, "scrollup", "zoom_out"),
        (True, "scrolldown", "zoom_in"),
    ],
)
def test_mouse_wheel_zoom_direction(revert, button, expected):
    viewer = _viewer()
    viewer._gcode_zoom_revert = revert

    with patch("carveracontroller.GcodeViewer.Config.getboolean") as getboolean:
        viewer.on_touch_down(_scroll(button))
        getboolean.assert_not_called()

    getattr(viewer, expected).assert_called_once_with()
    other = "zoom_out" if expected == "zoom_in" else "zoom_in"
    getattr(viewer, other).assert_not_called()


@contextmanager
def _viewer_with_config(config):
    with patch("carveracontroller.GcodeViewer.Config", config):
        viewer = GCodeViewer()
        try:
            viewer.collide_point = lambda *_: True
            viewer._handle_view_cube_touch = lambda _touch: False
            viewer.zoom_in = MagicMock()
            viewer.zoom_out = MagicMock()
            yield viewer
        finally:
            Clock.unschedule(viewer._on_frame_tick)
            viewer._stop_theme()


def test_mouse_wheel_zooms_in_when_reversal_setting_is_missing():
    config = ConfigParser()
    config.add_section("carvera")

    with _viewer_with_config(config) as viewer:
        viewer.on_touch_down(_scroll("scrollup"))
        viewer.zoom_in.assert_called_once_with()
        viewer.zoom_out.assert_not_called()


def test_mouse_wheel_zoom_follows_config_changes():
    config = ConfigParser()
    config.add_section("carvera")
    config.set("carvera", "gcode_zoom_revert", "1")

    with _viewer_with_config(config) as viewer:
        viewer.on_touch_down(_scroll("scrollup"))
        viewer.zoom_out.assert_called_once_with()
        viewer.zoom_in.assert_not_called()

        config.set("carvera", "gcode_zoom_revert", "0")
        viewer.on_touch_down(_scroll("scrollup"))
        viewer.zoom_out.assert_called_once_with()
        viewer.zoom_in.assert_called_once_with()

        config.set("carvera", "gcode_zoom_revert", "1")
        viewer.on_touch_down(_scroll("scrollup"))
        assert viewer.zoom_out.call_count == 2
        viewer.zoom_in.assert_called_once_with()
