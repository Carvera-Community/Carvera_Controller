"""G-code and MDI rows wrap or shorten according to the G-Code Viewer setting."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from kivy.base import EventLoop
from kivy.config import Config
from kivy.metrics import dp
from kivy.uix.label import Label

from carveracontroller.main import (
    CODE_LIST_LINE_MODE_KEY,
    CODE_LIST_LINE_SHORTEN,
    CODE_LIST_LINE_WRAP,
    GCodeRow,
    MachineSession,
    Row,
    code_list_row_min_height,
    configured_code_list_line_mode,
    normalize_code_list_line_mode,
    store_code_list_row_height,
)

LONG_LINE = "G1 " + "X123.456 Y654.321 " * 12
_GCODE_CONFIG = Path(__file__).resolve().parents[2] / "carveracontroller" / "gcode_viewer_config.json"
_CONTROLLER_CONFIG = Path(__file__).resolve().parents[2] / "carveracontroller" / "controller_config.json"


@pytest.fixture
def line_mode_config():
    """Restore the G-code line-mode key after each test that writes it."""
    had_section = Config.has_section("carvera")
    if not had_section:
        Config.add_section("carvera")
    had_option = Config.has_option("carvera", CODE_LIST_LINE_MODE_KEY)
    previous = Config.get("carvera", CODE_LIST_LINE_MODE_KEY) if had_option else None
    try:
        yield
    finally:
        if had_option:
            Config.set("carvera", CODE_LIST_LINE_MODE_KEY, previous)
        elif Config.has_option("carvera", CODE_LIST_LINE_MODE_KEY):
            Config.remove_option("carvera", CODE_LIST_LINE_MODE_KEY)
        if not had_section and Config.has_section("carvera"):
            Config.remove_section("carvera")


def _set_line_mode(mode):
    if not Config.has_section("carvera"):
        Config.add_section("carvera")
    Config.set("carvera", CODE_LIST_LINE_MODE_KEY, mode)


def test_gcode_viewer_config_defaults_to_wrap():
    definition = json.loads(_GCODE_CONFIG.read_text(encoding="utf-8"))
    option = next(item for item in definition if item.get("key") == CODE_LIST_LINE_MODE_KEY)
    assert option["type"] == "options"
    assert option["section"] == "carvera"
    assert option["default"] == CODE_LIST_LINE_WRAP
    assert option["options"] == [CODE_LIST_LINE_WRAP, CODE_LIST_LINE_SHORTEN]
    controller = json.loads(_CONTROLLER_CONFIG.read_text(encoding="utf-8"))
    assert all(item.get("key") != CODE_LIST_LINE_MODE_KEY for item in controller)


def test_missing_or_unknown_line_mode_defaults_to_wrap(line_mode_config):
    if Config.has_option("carvera", CODE_LIST_LINE_MODE_KEY):
        Config.remove_option("carvera", CODE_LIST_LINE_MODE_KEY)
    assert configured_code_list_line_mode() == CODE_LIST_LINE_WRAP
    assert normalize_code_list_line_mode("shorten") == CODE_LIST_LINE_SHORTEN
    assert normalize_code_list_line_mode("wrap") == CODE_LIST_LINE_WRAP
    assert normalize_code_list_line_mode("truncate") == CODE_LIST_LINE_WRAP


def test_wrapped_label_is_taller_than_one_line():
    EventLoop.ensure_window()
    short = Label(text="G1 X1", text_size=(120, None), shorten=False, size_hint_y=None)
    long = Label(text=LONG_LINE, text_size=(120, None), shorten=False, size_hint_y=None)
    short.texture_update()
    long.texture_update()

    assert short.texture_size[1] > 0
    assert long.texture_size[1] > short.texture_size[1]


def test_mdi_row_grows_for_wrapped_text(line_mode_config):
    EventLoop.ensure_window()
    _set_line_mode(CODE_LIST_LINE_WRAP)
    row = Row()
    row.width = 120
    row.apply_code_list_line_mode()
    row.text = LONG_LINE
    row.texture_update()
    row._sync_wrapped_height()

    assert row.shorten is False
    assert row.height > code_list_row_min_height()
    assert row.height == max(dp(20), row.texture_size[1])


def test_mdi_row_stays_single_line_when_shortened(line_mode_config):
    EventLoop.ensure_window()
    _set_line_mode(CODE_LIST_LINE_SHORTEN)
    row = Row()
    row.width = 120
    row.height = code_list_row_min_height()
    row.apply_code_list_line_mode()
    row.text = LONG_LINE
    row.texture_update()
    row._sync_wrapped_height()

    assert row.shorten is True
    assert row.shorten_from == "right"
    assert row.height == code_list_row_min_height()


def test_store_code_list_row_height_writes_recycle_data():
    rv = SimpleNamespace(data=[{"text": "G1 X1"}])
    row = SimpleNamespace(_recycle_view=rv, index=0)

    store_code_list_row_height(row, 48)

    assert rv.data[0]["height"] == 48


def test_gcode_row_sync_uses_minimum_without_kv_label():
    EventLoop.ensure_window()
    row = GCodeRow()
    row._sync_wrapped_height()
    assert row.height == code_list_row_min_height()


def test_applying_line_mode_updates_session_and_lists():
    gcode_rv = SimpleNamespace(data=[{"text": "G1 X1", "height": 48}], view_adapter=SimpleNamespace(views={}))
    gcode_rv._apply_code_list_reflow = lambda _dt: None
    manual_rv = SimpleNamespace(data=[{"text": "G0 X0", "height": 36}], view_adapter=SimpleNamespace(views={}))
    manual_rv._apply_code_list_reflow = lambda _dt: None
    root = SimpleNamespace(
        controller_setting_change_list={CODE_LIST_LINE_MODE_KEY: CODE_LIST_LINE_SHORTEN},
        code_list_line_mode=CODE_LIST_LINE_WRAP,
        gcode_rv=gcode_rv,
        manual_rv=manual_rv,
        _update_macro_button_text=lambda: None,
        _apply_file_browser_setting_changes=lambda: None,
        config_popup=SimpleNamespace(btn_apply=SimpleNamespace(disabled=False)),
    )
    root._refresh_code_list_line_mode = lambda: MachineSession._refresh_code_list_line_mode(root)

    with patch("carveracontroller.main.App.get_running_app", return_value=None):
        MachineSession.apply_controller_setting_changes(root)

    assert root.code_list_line_mode == CODE_LIST_LINE_SHORTEN
    assert root.controller_setting_change_list == {}
