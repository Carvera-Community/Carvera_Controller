"""Unit tests for GCodeCodeInput: highlighting, theming, gutter, scrollbars, and large-file rendering."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from kivy.app import App
from kivy.base import EventLoop
from kivy.clock import Clock
from kivy.graphics import Rectangle
from kivy.lang import Builder
from kivy.properties import BooleanProperty, NumericProperty, ObjectProperty
from kivy.uix.behaviors.focus import FocusBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.widget import Widget

from carveracontroller.ui.code_editor.GcodeCodeInput import _MAX_LINE_TEXTURE_WIDTH, GCodeCodeInput
from carveracontroller.ui.file_browser.FileBrowserEditorPopup import FileBrowserEditorPopup
from carveracontroller.ui.theme import Theme, rgba_to_hex
from carveracontroller.ui.themes import gcode_syntax_colors

PKG_ROOT = Path(__file__).resolve().parents[2] / "carveracontroller"


class _TestApp(App):
    theme = ObjectProperty(None, allownone=True, rebind=True)
    show_tooltips = BooleanProperty(False)
    tooltip_delay = NumericProperty(0)

    def load_kv(self, filename=None):
        return False

    def build(self):
        return Widget()


class _FakeTouch:
    def __init__(self, x: float, y: float, *, button: str = "left", dx: float = 0.0, dy: float = 0.0):
        self.x = x
        self.y = y
        self.pos = (x, y)
        self.dx = dx
        self.dy = dy
        self.button = button
        self.profile = ["pos", "button"]
        self.grab_current = None
        self.is_double_tap = False
        self.is_triple_tap = False
        self.ud = {}

    def grab(self, widget):
        self.grab_current = widget

    def ungrab(self, widget):
        if self.grab_current is widget:
            self.grab_current = None

    def move_to(self, x: float, y: float):
        self.dx = x - self.x
        self.dy = y - self.y
        self.x = x
        self.y = y
        self.pos = (x, y)


def _restore_kivy_settings_rules() -> None:
    import kivy

    style_text = (Path(kivy.__file__).resolve().parent / "data" / "style.kv").read_text()
    blocks: list[str] = []
    for name in ("SettingSpacer", "SettingTitle", "SettingsPanel", "MenuSidebar", "SettingSidebarLabel", "SettingItem"):
        marker = f"<{name}>:"
        start = style_text.find(marker)
        if start < 0:
            continue
        lines = style_text[start:].splitlines(keepends=True)
        body = [lines[0].replace(marker, f"<-{name}>:", 1)]
        for line in lines[1:]:
            if line.startswith("<") or line.startswith("# ="):
                break
            body.append(line)
        blocks.append("".join(body))
    Builder.load_string("\n".join(blocks), filename="kivy-settings-restore-editor-test.kv")


@pytest.fixture
def editor_env():
    created_app = App.get_running_app() is None
    app = App.get_running_app() or _TestApp()
    for name, prop, val in (
        ("show_tooltips", BooleanProperty(False), False),
        ("tooltip_delay", NumericProperty(0), 0),
        ("theme", ObjectProperty(None, allownone=True, rebind=True), Theme()),
    ):
        if not hasattr(app, name):
            app.apply_property(**{name: prop})
            setattr(app, name, val)

    loaded_kvs: list[str] = []
    loaded_theme_kv = False
    for rel_kv in (
        "ui/theme.kv",
        "addons/tooltips/Tooltips.kv",
        "ui/common/action_button.kv",
        "ui/code_editor/GcodeCodeInput.kv",
        "ui/file_browser/FileBrowserEditorPopup.kv",
    ):
        kv_path = str(PKG_ROOT / rel_kv)
        if kv_path not in Builder.files:
            Builder.load_file(kv_path)
            loaded_kvs.append(kv_path)
            if rel_kv == "ui/theme.kv":
                loaded_theme_kv = True

    EventLoop.ensure_window()
    original_theme = app.theme
    original_root = getattr(app, "root", None)
    theme = Theme()
    app.theme = theme
    app.root = SimpleNamespace(gcode_highlight_enabled=True)
    try:
        yield app, theme
    finally:
        app.root = original_root
        app.theme = original_theme or Theme()
        for kv_path in reversed(loaded_kvs):
            Builder.unload_file(kv_path)
        if loaded_theme_kv:
            _restore_kivy_settings_rules()
        if created_app:
            app.dispatch("on_stop")
            App._running_app = None


def test_syntax_highlighting_tracks_theme_and_enable_toggle(editor_env):
    app, theme = editor_env
    editor = GCodeCodeInput(size_hint=(None, None), size=(500, 300))
    editor.text = "G0 X10.5 F1200 (rapid [bracket] & amp)"

    dark_colors = gcode_syntax_colors(theme)
    bb_dark = editor._get_bbcode("G0 X10.5 F1200 (rapid [bracket] & amp)")
    assert f"[color={dark_colors['g_command']}]G0[/color]" in bb_dark
    assert f"[color={dark_colors['coordinate']}]X10.5[/color]" in bb_dark
    assert f"[color={dark_colors['feedrate']}]F1200[/color]" in bb_dark
    assert "&bl;bracket&br;" in bb_dark
    assert "&amp;" in bb_dark
    assert bb_dark.startswith(f"[color={rgba_to_hex(theme.text, with_hash=True)}]")

    theme.apply_palette("light")
    light_colors = gcode_syntax_colors(theme)
    bb_light = editor._get_bbcode("G0 X10.5 F1200")
    assert f"[color={light_colors['g_command']}]G0[/color]" in bb_light
    assert bb_light.startswith(f"[color={rgba_to_hex(theme.text, with_hash=True)}]")

    app.root.gcode_highlight_enabled = False
    editor.refresh_highlighting()
    bb_plain = editor._get_bbcode("G0 X10.5 [test]")
    assert f"[color={light_colors['g_command']}]" not in bb_plain
    assert "&bl;test&br;" in bb_plain


def test_gutter_width_grows_and_shrinks_with_line_count(editor_env):
    _app, _theme = editor_env
    editor = GCodeCodeInput(size_hint=(None, None), size=(500, 300))
    editor.text = "G0 X0\nG1 X10"
    editor._update_overlays()
    width_2digits = editor._line_gutter_width
    pad_left_2digits = editor.padding[0]

    editor.text = "\n".join(f"G1 X{i}" for i in range(1500))
    editor._update_overlays()
    width_4digits = editor._line_gutter_width
    assert width_4digits > width_2digits
    assert editor.padding[0] > pad_left_2digits

    # Reopening a small file shrinks the gutter back down cleanly.
    editor.text = "G0 X0\nG1 X5"
    editor._update_overlays()
    assert editor._line_gutter_width == pytest.approx(width_2digits)


def test_lazy_line_rendering_only_builds_visible_lines_on_large_files(editor_env):
    _app, _theme = editor_env
    editor = GCodeCodeInput(size_hint=(None, None), size=(500, 220))
    editor.pos = (0, 0)
    editor.text = "\n".join(f"G1 X{i:.3f} Y{i * 0.5:.3f} F1000" for i in range(2000))
    editor.scroll_to_top()
    Clock.tick()
    editor._update_graphics()
    editor._update_overlays()

    rendered_count = sum(1 for lbl in editor._lines_labels if lbl is not None)
    assert 0 < rendered_count < 60

    gutter_rects = [instr for instr in editor._line_numbers_group.children if isinstance(instr, Rectangle)]
    assert 0 < len(gutter_rects) < 40
    miny = editor.y + editor.padding[3]
    maxy = editor.top - editor.padding[1]
    for rect in gutter_rects:
        assert rect.pos[1] >= miny - 0.5
        assert rect.pos[1] + rect.size[1] <= maxy + 0.5


def test_oversized_line_texture_stays_within_gl_budget(editor_env):
    _app, _theme = editor_env
    editor = GCodeCodeInput(size_hint=(None, None), size=(500, 200))
    huge_line = "G1 " + " ".join(f"X{i}.12345" for i in range(1200))
    tex = editor._create_line_label(huge_line)
    assert tex is not None
    assert 0 < tex.width <= _MAX_LINE_TEXTURE_WIDTH


def test_scrollbars_wheel_over_gutter_and_thumb_drag(editor_env):
    _app, _theme = editor_env
    editor = GCodeCodeInput(size_hint=(None, None), size=(320, 180))
    editor.pos = (10, 20)

    # Short file that fits in viewport hides both scrollbars.
    editor.text = "G0 X0\nG1 X5"
    editor.scroll_to_top()
    editor._update_overlays()
    assert tuple(editor._vbar_instr.size) == (0, 0)
    assert tuple(editor._hbar_instr.size) == (0, 0)

    # Long & wide file activates both vertical and horizontal scrollbars.
    wide_tail = " (very long comment " + ("A" * 120) + ")"
    editor.text = "\n".join(f"G1 X{i} Y{i}{wide_tail if i == 25 else ''}" for i in range(80))
    editor.scroll_to_top()
    Clock.tick()
    editor._update_overlays()

    assert editor._max_scroll_y() > 0
    assert editor._max_scroll_x() > 0
    assert editor._vbar_instr.size[1] > 0
    assert editor._hbar_instr.size[0] > 0

    # Wheel directions match ScrollView: scrollup moves down the file, scrollleft moves toward the end of the line.
    gutter_x = editor.x + editor._line_gutter_width * 0.5
    mid_y = editor.center_y
    wheel = _FakeTouch(gutter_x, mid_y, button="scrollup")
    assert editor.on_touch_down(wheel) is True
    assert editor.scroll_y > 0

    editor.scroll_x = editor._max_scroll_x() / 2
    mid_sx = editor.scroll_x
    assert editor.on_touch_down(_FakeTouch(editor.center_x, mid_y, button="scrollleft")) is True
    assert editor.scroll_x > mid_sx
    editor.scroll_x = mid_sx
    assert editor.on_touch_down(_FakeTouch(editor.center_x, mid_y, button="scrollright")) is True
    assert editor.scroll_x < mid_sx

    hx, hy = editor._hgutter_instr.pos
    hw, hh = editor._hgutter_instr.size
    editor.scroll_x = mid_sx
    held_sy = editor.scroll_y
    assert editor.on_touch_down(_FakeTouch(hx + hw * 0.5, hy + hh * 0.5, button="scrollup")) is True
    assert editor.scroll_y == pytest.approx(held_sy)
    assert editor.scroll_x < mid_sx

    # Clicking in the gutter does not move the cursor, and the release keeps focus.
    editor.cursor = (3, 2)
    editor.focus = True
    gutter_click = _FakeTouch(gutter_x, mid_y, button="left")
    assert editor.on_touch_down(gutter_click) is True
    assert editor.cursor == (3, 2)
    assert editor.focus
    FocusBehavior._handle_post_on_touch_up(gutter_click)
    assert editor.focus
    assert gutter_click not in FocusBehavior.ignored_touch

    # Grabbing the vertical thumb does not jump scroll_y on initial press, and moves smoothly on drag.
    editor.scroll_y = 0
    editor._update_overlays()
    vx, vy = editor._vbar_instr.pos
    vw, vh = editor._vbar_instr.size
    drag = _FakeTouch(vx + vw * 0.5, vy + vh * 0.8, button="left")
    assert editor.on_touch_down(drag) is True
    assert editor.scroll_y == pytest.approx(0.0)
    drag.move_to(vx + vw * 0.5, editor.y + editor.bar_margin + vh * 0.2)
    editor.on_touch_move(drag)
    assert editor.scroll_y > 0
    editor.on_touch_up(drag)
    assert drag.grab_current is None
    assert editor.focus
    FocusBehavior._handle_post_on_touch_up(drag)
    assert editor.focus
    assert drag not in FocusBehavior.ignored_touch


def test_scroll_to_top_survives_deferred_line_options_and_backspace_keeps_scroll_x(editor_env):
    _app, _theme = editor_env
    editor = GCodeCodeInput(size_hint=(None, None), size=(300, 160))
    lines = ["(header " + ("W" * 150) + ")"] + [f"G1 X{i} Y{i}" for i in range(60)]
    editor.text = "\n".join(lines)
    editor.scroll_to_top()
    Clock.tick()
    Clock.tick()
    assert editor.cursor == (0, 0)
    assert editor.scroll_y == 0
    assert editor.scroll_x == 0

    # Backspace on a short line must not jump scroll_x to the end of the wide header line.
    editor.cursor = (4, 5)
    editor.scroll_x = 0
    editor.do_backspace()
    assert editor.scroll_x == 0


def test_open_editor_resets_undo_history_and_detached_widget_stops_watching_theme(editor_env):
    _app, theme = editor_env
    popup = FileBrowserEditorPopup()
    popup.open_editor("first.nc", "G0 X0\n")
    ti = popup.ids.ti_content
    ti.insert_text("G1 X99\n")
    assert "G1 X99" in ti.text

    popup.open_editor("second.nc", "G0 Y0\n")
    ti.do_undo()
    assert ti.text == "G0 Y0\n"
    popup.dismiss()

    box = BoxLayout()
    transient = GCodeCodeInput()
    box.add_widget(transient)
    assert transient._watched_theme is theme
    box.remove_widget(transient)
    assert transient._watched_theme is None
    with patch.object(transient, "refresh_highlighting") as mock_refresh:
        theme.revision += 1
        mock_refresh.assert_not_called()
    box.add_widget(transient)
    assert transient._watched_theme is theme
