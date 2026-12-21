"""G-code and MDI rows wrap or shorten according to the G-Code Viewer setting."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from kivy.app import App
from kivy.base import EventLoop
from kivy.clock import Clock
from kivy.config import Config
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import ObjectProperty
from kivy.uix.label import Label

from carveracontroller.main import (
    CODE_LIST_LINE_MODE_KEY,
    CODE_LIST_LINE_SHORTEN,
    CODE_LIST_LINE_WRAP,
    GCodeRow,
    GCodeRV,
    MachineSession,
    Row,
    code_list_row_min_height,
    configured_code_list_line_mode,
    measure_code_list_text_height,
    normalize_code_list_line_mode,
    stamp_code_list_row_heights,
)
from carveracontroller.ui.theme import Theme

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


def test_measure_code_list_text_height_grows_only_for_wrapped_lines(line_mode_config):
    EventLoop.ensure_window()
    _set_line_mode(CODE_LIST_LINE_WRAP)
    short = measure_code_list_text_height("G1 X1", 200)
    long = measure_code_list_text_height(LONG_LINE, 80)

    min_height = code_list_row_min_height()
    assert min_height <= short <= min_height + 2
    assert long > short


def test_stamp_code_list_row_heights_writes_cached_heights(line_mode_config):
    EventLoop.ensure_window()
    _set_line_mode(CODE_LIST_LINE_WRAP)
    rv = SimpleNamespace(width=420)
    rows = [{"text": "G1 X1"}, {"text": LONG_LINE}]

    stamp_code_list_row_heights(rv, rows, gcode=True)

    min_height = code_list_row_min_height()
    assert min_height <= rows[0]["height"] <= min_height + 2
    assert rows[1]["height"] > rows[0]["height"]


def test_width_change_reflows_after_flush(line_mode_config):
    EventLoop.ensure_window()
    _set_line_mode(CODE_LIST_LINE_WRAP)
    rv = GCodeRV()
    rv.width = 420
    rv.data = [{"line_no": 1, "text": LONG_LINE, "color": [1, 1, 1, 1], "height": 41}]

    rv.width = 220
    assert rv._code_list_reflow_pending is True
    assert rv.data[0]["height"] == 41

    rv._flush_code_list_reflow()
    assert rv._code_list_reflow_pending is False
    assert rv.data[0]["height"] > 41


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


_GCODE_ROW_KV = """
<GCodeRow>:
    orientation: 'horizontal'
    size_hint_y: None
    height: max(dp(20), code_label.texture_size[1])
    spacing: dp(4)
    padding: dp(2), 0
    Label:
        size_hint_x: None
        width: dp(72)
        text: str(int(root.line_no))
        font_name: app.theme.font_code_list
        color: root.color
        halign: 'left'
        valign: 'middle'
        text_size: self.size
    Image:
        size_hint_x: None
        width: dp(16) if root.is_resume_line else 0
        opacity: 1 if root.is_resume_line else 0
        source: 'data/open_iconic_UI/flag-8x.png'
    Label:
        id: code_label
        text: root.highlighted_text or root.text
        font_name: app.theme.font_code_list
        markup: True
        color: root.color
        halign: 'left'
        valign: 'top'
        size_hint_y: None
        height: self.texture_size[1]
        text_size: self.width, None
        shorten: False

<GCodeRV>:
    viewclass: 'GCodeRow'
    SelectableRecycleBoxLayout:
        default_size: None, dp(20)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
        spacing: dp(0.5)
"""


class _CodeListApp(App):
    theme = ObjectProperty(None, rebind=True)
    session = ObjectProperty(None, rebind=True)

    def load_kv(self, filename=None):
        return False


def _pump_frames(count=25):
    for _ in range(count):
        EventLoop.idle()
        Clock.tick()
        Clock.tick_draw()


def test_gcode_row_uses_cached_height(line_mode_config):
    _set_line_mode(CODE_LIST_LINE_WRAP)
    EventLoop.ensure_window()
    created = App.get_running_app() is None
    app = App.get_running_app() or _CodeListApp()
    if created:
        App._running_app = app
    previous_theme = getattr(app, "theme", None)
    loaded_kv = False
    row = None
    try:
        if previous_theme is None:
            if "theme" not in app.properties():
                app.apply_property(theme=ObjectProperty(None, rebind=True))
            app.theme = Theme("dark")
        row = GCodeRow()
        if "code_label" not in row.ids:
            Builder.load_string(_GCODE_ROW_KV, filename="gcode-row-height-test.kv")
            loaded_kv = True
            row = GCodeRow()
        row.line_no = 121
        row.text = "G1 X9.33 Y8.56"
        row.highlighted_text = row.text
        row.width = 420
        Window.add_widget(row)
        _pump_frames(5)
        row.apply_code_list_line_mode()
        min_height = code_list_row_min_height()
        label = row.ids.code_label
        assert label.texture_size[1] <= min_height + 2

        row.height = 123
        row.refresh_view_attrs(
            SimpleNamespace(data=[{"height": min_height}]),
            0,
            {"line_no": 121, "text": "G1 X9.33 Y8.56", "color": [1, 1, 1, 1], "height": min_height},
        )

        assert row.height == min_height
        assert row.ids.code_label.texture_size[1] <= min_height + 2
    finally:
        if row is not None and row.parent is not None:
            Window.remove_widget(row)
        if loaded_kv:
            Builder.unload_file("gcode-row-height-test.kv")
        if created:
            app.dispatch("on_stop")
            App._running_app = None
