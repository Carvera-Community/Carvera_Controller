"""Scrollable G-code editor input with syntax highlighting and line numbers."""

from __future__ import annotations

import heapq
import math

from kivy.app import App
from kivy.base import EventLoop
from kivy.cache import Cache
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.core.text import LabelBase
from kivy.core.text.markup import MarkupLabel
from kivy.core.window import Window
from kivy.factory import Factory
from kivy.graphics import Color, InstructionGroup, Line, Rectangle, RoundedRectangle
from kivy.graphics.texture import Texture
from kivy.metrics import dp
from kivy.properties import ColorProperty, NumericProperty
from kivy.uix.behaviors import CodeNavigationBehavior, FocusBehavior
from kivy.uix.textinput import TextInput

from carveracontroller.CNC import escape_gcode_markup, highlight_gcode_line
from carveracontroller.ui.fonts.fonts import ARIALUNI, register_arialuni
from carveracontroller.ui.theme import _kv_assigns_property, follow_theme, get_theme, rgba_to_hex
from carveracontroller.ui.themes import gcode_syntax_colors

# MarkupLabel builds one texture per line. Very long lines exceed the GL texture
# size and show up as black rectangles; keep a conservative width budget.
_MAX_LINE_TEXTURE_WIDTH = 4096
_LONGEST_LINE_SAMPLE_COUNT = 8


def _ensure_font_available(font_name: str) -> str:
    if font_name == ARIALUNI and ARIALUNI not in LabelBase._fonts:
        try:
            register_arialuni()
        except OSError:
            return "Roboto"
    return font_name


def _clamp(value: float, low: float, high: float) -> float:
    if value < low:
        return low
    if value > high:
        return high
    return value


class GCodeCodeInput(CodeNavigationBehavior, TextInput):
    """Multiline G-code editor: no wrap, syntax colors, line gutter, overlay scrollbars."""

    bar_width = NumericProperty(dp(10))
    bar_margin = NumericProperty(dp(2))
    bar_color = ColorProperty((0, 0, 0, 0))
    bar_inactive_color = ColorProperty((0, 0, 0, 0))
    bar_gutter_color = ColorProperty((0, 0, 0, 0))

    line_gutter_padding = NumericProperty(dp(6))
    text_left_padding = NumericProperty(dp(8))
    content_vertical_padding = NumericProperty(dp(8))
    line_gutter_color = ColorProperty((0, 0, 0, 0))
    line_gutter_border_color = ColorProperty((0, 0, 0, 0))
    line_number_color = ColorProperty((0, 0, 0, 0))
    active_line_number_color = ColorProperty((0, 0, 0, 0))
    active_line_color = ColorProperty((0, 0, 0, 0))

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("do_wrap", False)
        kwargs.setdefault("multiline", True)

        self._watched_theme = None
        self._theme_app = None
        self._bar_drag_axis: str | None = None  # "v" | "h" | None
        self._bar_drag_offset = 0.0
        self._line_gutter_width = dp(36)
        self._line_number_cache: dict[tuple, Texture] = {}
        self._trigger_overlays = Clock.create_trigger(self._update_overlays, 0)
        self._updating_padding = False

        self._markup_measure_label: MarkupLabel | None = None
        self._markup_measure_sig: tuple[object, ...] | None = None
        self._hl_colors: dict[str, str] | None = None
        self._hl_enabled: bool = True
        self._hl_cache_token: tuple[object, ...] = ()

        self._max_rendered_line_width = 0
        self._longest_line_indices: list[int] = []
        self._cached_max_content_width: float | None = None
        self._max_width_dirty = True

        self._line_gutter_color_instr = None
        self._line_gutter_bg = None
        self._line_gutter_border_color_instr = None
        self._line_gutter_border = None
        self._line_numbers_group = None
        self._vbar_instr = None
        self._hbar_instr = None
        self._vgutter_instr = None
        self._hgutter_instr = None
        self._bar_color_instr = None
        self._hbar_color_instr = None
        self._vgutter_color_instr = None
        self._hgutter_color_instr = None
        self._border_color_instr = None
        self._border_line_instr = None

        super().__init__(**kwargs)

        with self.canvas.after:
            self._line_gutter_color_instr = Color(*self.line_gutter_color)
            self._line_gutter_bg = RoundedRectangle(pos=(0, 0), size=(0, 0), radius=[0, 0, 0, 0])
            self._line_gutter_border_color_instr = Color(*self.line_gutter_border_color)
            self._line_gutter_border = Rectangle(pos=(0, 0), size=(0, 0))
            self._line_numbers_group = InstructionGroup()
            self._vgutter_color_instr = Color(*self.bar_gutter_color)
            self._vgutter_instr = RoundedRectangle(pos=(0, 0), size=(0, 0), radius=[0])
            self._hgutter_color_instr = Color(*self.bar_gutter_color)
            self._hgutter_instr = RoundedRectangle(pos=(0, 0), size=(0, 0), radius=[0])
            self._bar_color_instr = Color(*self.bar_inactive_color)
            self._vbar_instr = RoundedRectangle(pos=(0, 0), size=(0, 0), radius=[0])
            self._hbar_color_instr = Color(*self.bar_inactive_color)
            self._hbar_instr = RoundedRectangle(pos=(0, 0), size=(0, 0), radius=[0])
            self._border_color_instr = Color(0, 0, 0, 0)
            self._border_line_instr = Line(width=dp(1))

        self.bind(
            size=self._schedule_update_overlays,
            pos=self._schedule_update_overlays,
            scroll_x=self._schedule_update_overlays,
            scroll_y=self._schedule_update_overlays,
            text=self._schedule_update_overlays,
            minimum_height=self._schedule_update_overlays,
            cursor=self._schedule_update_overlays,
            focus=self._on_focus_or_disabled,
            disabled=self._on_focus_or_disabled,
            field_edge=self._schedule_update_overlays,
            field_radius=self._schedule_update_overlays,
            show_field_edge=self._schedule_update_overlays,
            foreground_color=self._on_highlight_dep_change,
            hint_text_color=self._on_highlight_dep_change,
            font_size=self._on_gutter_metrics,
            font_name=self._on_gutter_metrics,
            bar_width=self._on_gutter_metrics,
            bar_margin=self._on_gutter_metrics,
            line_gutter_padding=self._on_gutter_metrics,
            text_left_padding=self._on_gutter_metrics,
            content_vertical_padding=self._on_gutter_metrics,
            padding=self._schedule_update_overlays,
            bar_color=self._schedule_update_overlays,
            bar_inactive_color=self._schedule_update_overlays,
            bar_gutter_color=self._schedule_update_overlays,
            line_gutter_color=self._schedule_update_overlays,
            line_gutter_border_color=self._schedule_update_overlays,
            line_number_color=self._on_line_number_style,
            active_line_number_color=self._on_line_number_style,
            active_line_color=self._trigger_update_graphics,
        )
        self._bind_theme()
        self._sync_theme()
        self._on_gutter_metrics()
        self._schedule_update_overlays()

    # ------------------------------------------------------------------
    # Theme & highlighting state
    # ------------------------------------------------------------------
    def _bind_theme(self) -> None:
        app = App.get_running_app()
        if app is None or self._theme_app is not None:
            return
        self._theme_app = app
        app.fbind("theme", self._on_app_theme)
        self._on_app_theme(app, getattr(app, "theme", None))

    def _unbind_theme(self) -> None:
        app, self._theme_app = self._theme_app, None
        if app is not None:
            app.funbind("theme", self._on_app_theme)
        if self._watched_theme is not None:
            self._watched_theme.unbind(revision=self._sync_theme)
            self._watched_theme = None

    def _on_app_theme(self, _app, theme) -> None:
        if self._watched_theme is not None:
            self._watched_theme.unbind(revision=self._sync_theme)
        self._watched_theme = theme
        if theme is not None:
            theme.bind(revision=self._sync_theme)
        self._sync_theme()

    def on_parent(self, _instance, parent) -> None:
        if parent is None:
            self._trigger_overlays.cancel()
            self._unbind_theme()
        else:
            self._bind_theme()
            self._sync_theme()
            self._schedule_update_overlays()

    def _on_focus_or_disabled(self, *_args) -> None:
        self._sync_theme_fallbacks()
        self._schedule_update_overlays()
        self._trigger_update_graphics()

    def _sync_theme_fallbacks(self) -> None:
        """Apply theme tokens for properties not already bound by a Kv rule."""
        theme = get_theme()
        if not _kv_assigns_property(self, "font_name"):
            applied = self.__dict__.setdefault("_theme_applied", {})
            current_font = str(getattr(self, "font_name", ARIALUNI))
            prev_font = applied.get("font_name", current_font)
            resolved_font = _ensure_font_available(theme.font_code_list)
            if current_font == prev_font:
                self.font_name = resolved_font
            applied["font_name"] = resolved_font

        bg_target = theme.control_disabled if self.disabled else theme.panel_inset
        if not _kv_assigns_property(self, "background_color"):
            follow_theme(self, "background_color", bg_target, (1, 1, 1, 1))
        if not _kv_assigns_property(self, "foreground_color"):
            follow_theme(self, "foreground_color", theme.text, TextInput.foreground_color.defaultvalue)
        if not _kv_assigns_property(self, "cursor_color"):
            follow_theme(self, "cursor_color", theme.text, TextInput.cursor_color.defaultvalue)
        if not _kv_assigns_property(self, "selection_color"):
            follow_theme(self, "selection_color", theme.selection_fill(0.45), TextInput.selection_color.defaultvalue)
        if not _kv_assigns_property(self, "bar_color"):
            follow_theme(self, "bar_color", theme.scroll_bar, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "bar_inactive_color"):
            follow_theme(self, "bar_inactive_color", theme.scroll_bar_inactive, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "bar_gutter_color"):
            track = [*theme.track[:3], 0.65]
            follow_theme(self, "bar_gutter_color", track, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "line_gutter_color"):
            follow_theme(self, "line_gutter_color", theme.panel_deep, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "line_gutter_border_color"):
            divider = [*theme.border[:3], 0.55]
            follow_theme(self, "line_gutter_border_color", divider, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "line_number_color"):
            follow_theme(self, "line_number_color", theme.text_muted, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "active_line_number_color"):
            follow_theme(self, "active_line_number_color", theme.text, (0, 0, 0, 0))
        if not _kv_assigns_property(self, "active_line_color"):
            follow_theme(self, "active_line_color", theme.selection_fill(0.08), (0, 0, 0, 0))
        if not _kv_assigns_property(self, "field_edge") and hasattr(self, "field_edge"):
            edge = (
                [0, 0, 0, 0]
                if not getattr(self, "show_field_edge", True)
                else (theme.border if self.disabled or not self.focus else theme.accent)
            )
            follow_theme(self, "field_edge", edge, (0, 0, 0, 0))

    def _sync_theme(self, *_args) -> None:
        self._sync_theme_fallbacks()
        self.refresh_highlighting()

    def _resolve_highlight_colors(self) -> tuple[bool, dict[str, str] | None]:
        app = App.get_running_app()
        root = getattr(app, "root", None) if app is not None else None
        if root is not None and not getattr(root, "gcode_highlight_enabled", True):
            return False, None
        return True, gcode_syntax_colors(get_theme())

    def _default_text_hex(self) -> str:
        color = self.disabled_foreground_color if self.disabled else self.foreground_color
        return rgba_to_hex(color, with_hash=True)

    def _hint_text_hex(self) -> str:
        return rgba_to_hex(self.hint_text_color, with_hash=True)

    def _compute_hl_state(self) -> tuple[bool, dict[str, str] | None, tuple[object, ...]]:
        enabled, colors = self._resolve_highlight_colors()
        text_hex = self._default_text_hex()
        hint_hex = self._hint_text_hex()
        token: tuple[object, ...]
        if not enabled or colors is None:
            token = (False, text_hex, hint_hex)
        else:
            token = (True, tuple(sorted(colors.items())), text_hex, hint_hex)
        return enabled, colors, token

    def _on_highlight_dep_change(self, *_args) -> None:
        self.refresh_highlighting()

    def refresh_highlighting(self) -> None:
        """Re-evaluate syntax highlight settings/colors and invalidate rendered lines if changed."""
        enabled, colors, token = self._compute_hl_state()
        if token == self._hl_cache_token:
            return
        self._hl_enabled = enabled
        self._hl_colors = colors
        self._hl_cache_token = token
        self._invalidate_rendered_lines()

    def _invalidate_rendered_lines(self) -> None:
        n_lines = len(self._lines)
        if n_lines:
            self._lines_labels = [None] * n_lines
            self._lines_rects = [None] * n_lines
        self._max_rendered_line_width = 0
        self._cached_max_content_width = None
        self._max_width_dirty = True
        if self.hint_text:
            self._refresh_hint_text()
        self._trigger_update_graphics()
        self._schedule_update_overlays()

    # ------------------------------------------------------------------
    # Line options, exact MarkupLabel width measurement, & texture build
    # ------------------------------------------------------------------
    def _get_line_options(self):
        if self._line_options is None:
            font_name = _ensure_font_available(self.font_name)
            self._line_options = kw = {
                "font_size": self.font_size,
                "font_name": font_name,
                "font_context": self.font_context,
                "font_family": self.font_family,
                "text_language": self.text_language,
                "base_direction": self.base_direction,
                "anchor_x": "left",
                "anchor_y": "top",
                "padding_x": 0,
                "padding_y": 0,
                "padding": (0, 0),
                "markup": True,
                "valign": "top",
            }
            self._label_cached = CoreLabel(**kw)
        return self._line_options

    def _get_measure_label(self, kw: dict) -> MarkupLabel:
        sig = (
            kw["font_size"],
            kw["font_name"],
            kw["font_context"],
            kw["font_family"],
            kw["text_language"],
            kw["base_direction"],
        )
        if self._markup_measure_label is None or self._markup_measure_sig != sig:
            self._markup_measure_label = MarkupLabel(text="", **kw)
            self._markup_measure_sig = sig
        return self._markup_measure_label

    def _get_bbcode(self, ntext: str, *, hint: bool = False) -> str:
        if not ntext:
            return ""
        if not self._hl_cache_token:
            self._hl_enabled, self._hl_colors, self._hl_cache_token = self._compute_hl_state()
        if hint:
            escaped = escape_gcode_markup(ntext)
            return f"[color={self._hint_text_hex()}]{escaped}[/color]".replace("\n", "")
        if not self._hl_enabled:
            highlighted = escape_gcode_markup(ntext)
        else:
            highlighted = highlight_gcode_line(ntext, self._hl_colors)
        return f"[color={self._default_text_hex()}]{highlighted}[/color]".replace("\n", "")

    def _get_text_width(self, text, tab_width, _label_cached):
        if not text:
            return 0
        kw = self._get_line_options()
        ntext = text.replace("\n", "").replace("\t", " " * tab_width)
        if self.password:
            ntext = self.password_mask * len(ntext)
        if not ntext:
            return 0
        # Highlighting only splits tokens on color spans; font/size never change,
        # so width depends on font metrics + whether highlighting is active.
        cid = (ntext, kw["font_name"], kw["font_size"], self._hl_enabled)
        width = Cache.get("textinput.width", cid)
        if width is not None:
            return width
        measure = self._get_measure_label(kw)
        measure.text = self._get_bbcode(ntext)
        width = measure.render(real=False)[0]
        measure.text = ""
        Cache.append("textinput.width", cid, width)
        return width

    def _create_line_label(self, text, hint=False):
        """Build a highlighted line texture, truncating plain text if wider than GL budget."""
        ntext = text.replace("\n", "").replace("\t", " " * self.tab_width)
        if self.password and not hint:
            ntext = self.password_mask * len(ntext)

        kw = self._get_line_options()
        if not self._hl_cache_token:
            self._hl_enabled, self._hl_colors, self._hl_cache_token = self._compute_hl_state()
        cid = (
            ntext,
            hint,
            kw["font_name"],
            kw["font_size"],
            self._hint_text_hex() if hint else self._hl_cache_token,
        )
        texture = Cache.get("textinput.label", cid)
        if texture is not None:
            return texture

        if EventLoop.window is None:
            return None

        if not ntext:
            texture = Texture.create(size=(1, 1))
            Cache.append("textinput.label", cid, texture)
            return texture

        label = None
        label_len = len(ntext)
        approx_char_w = max(1.0, float(self.font_size) * 0.55)
        soft_cap = max(32, int(_MAX_LINE_TEXTURE_WIDTH / approx_char_w))
        if label_len > soft_cap:
            label_len = soft_cap
        ld = None

        while True:
            try:
                bbcode = self._get_bbcode(ntext[:label_len], hint=hint)
                label = MarkupLabel(text=bbcode, **kw)
                label.refresh()
                tex = label.texture
                if tex is None or tex.width <= 0 or tex.height <= 0:
                    raise RuntimeError("empty line texture")
                if tex.width > _MAX_LINE_TEXTURE_WIDTH:
                    raise RuntimeError("line texture too wide")
                if ld is not None and ld > 2:
                    ld //= 2
                    label_len = min(len(ntext), label_len + ld)
                else:
                    break
            except Exception:
                if ld is None:
                    ld = label_len
                ld //= 2
                if ld < 2 and label_len:
                    label_len -= 1
                label_len = max(0, label_len - ld)
                if label_len <= 0:
                    texture = Texture.create(size=(1, 1))
                    Cache.append("textinput.label", cid, texture)
                    return texture
                continue

        texture = label.texture
        Cache.append("textinput.label", cid, texture)
        label.text = ""
        return texture

    # ------------------------------------------------------------------
    # Lazy line storage / fast viewport rendering
    # ------------------------------------------------------------------
    def _ensure_line_visual(self, line_num: int) -> tuple[Texture | None, Rectangle | None]:
        labels = self._lines_labels
        rects = self._lines_rects
        tex = labels[line_num]
        rect = rects[line_num]
        if tex is None:
            tex = self._create_line_label(self._lines[line_num])
            if tex is None:
                return None, None
            labels[line_num] = tex
            if tex.width > self._max_rendered_line_width:
                self._max_rendered_line_width = tex.width
                if self._cached_max_content_width is not None and tex.width > self._cached_max_content_width:
                    self._cached_max_content_width = float(tex.width)
        if rect is None:
            rect = Rectangle(size=tex.size)
            rects[line_num] = rect
        return tex, rect

    def _delete_line(self, idx):
        assert idx < len(self._lines)
        self._lines_flags.pop(idx)
        self._lines_labels.pop(idx)
        if idx < len(self._lines_rects):
            self._lines_rects.pop(idx)
        self._lines.pop(idx)
        self._max_width_dirty = True
        self.cursor = self.cursor

    def _set_line_text(self, line_num, text):
        self._lines_labels[line_num] = None
        if line_num < len(self._lines_rects):
            self._lines_rects[line_num] = None
        self._lines[line_num] = text
        self._max_width_dirty = True

    def _refresh_text(self, text, *largs):
        """Populate line arrays lazily so opening/editing large G-code files stays O(visible)."""
        mode = "all"
        if len(largs) > 1:
            mode, start, finish, _lines, _lines_flags, len_lines = largs
            cursor = None
        else:
            cursor = self.cursor_index()
            _lines, self._lines_flags = self._split_smart(text)

        _lines_labels = [None] * len(_lines)
        _line_rects = [None] * len(_lines)

        if mode == "all":
            self._lines_labels = _lines_labels
            self._lines_rects = _line_rects
            self._lines[:] = _lines
            self._max_rendered_line_width = 0
        elif mode == "del":
            if finish > start:
                self._insert_lines(start, finish + 1, len_lines, _lines_flags, _lines, _lines_labels, _line_rects)
        elif mode == "insert":
            self._insert_lines(start, finish + 1, len_lines, _lines_flags, _lines, _lines_labels, _line_rects)

        self._max_width_dirty = True
        self._cached_max_content_width = None

        self._get_line_options()
        min_line_ht = self._label_cached.get_extents("_")[1]
        self.line_height = max(1, min_line_ht)

        row = self.cursor_row
        self.cursor = self.get_cursor_from_index(self.cursor_index() if cursor is None else cursor)
        if self.cursor_row != row:
            self.scroll_x = 0
        self._trigger_update_graphics()
        self._schedule_update_overlays()

    def _refresh_hint_text(self):
        if EventLoop.window is None or not self.hint_text:
            self._hint_text_lines[:] = []
            self._hint_text_labels = []
            self._hint_text_rects = []
            self._trigger_update_graphics()
            return
        super()._refresh_hint_text()

    def _get_row_width(self, row):
        labels = self._lines_labels
        if 0 <= row < len(labels):
            lbl = labels[row]
            if lbl is not None:
                return lbl.width
            width = self._get_text_width(self._lines[row], self.tab_width, self._label_cached)
            return min(int(width), _MAX_LINE_TEXTURE_WIDTH)
        return 0

    def get_cursor_from_xy(self, x, y):
        """Binary-search column lookup on the target row instead of O(line_len) linear scans."""
        padding_left, padding_top, padding_right, _padding_bottom = self.padding
        lines = self._lines
        if not lines:
            return 0, 0

        dy = self.line_height + self.line_spacing
        if dy <= 0:
            return 0, 0
        cursor_x = x - self.x
        scroll_y = self.scroll_y
        scroll_x = self.scroll_x
        cursor_y_raw = (self.top - padding_top + scroll_y) - y
        cursor_row = int(_clamp(round(cursor_y_raw / dy - 0.5), 0, len(lines) - 1))

        line_str = lines[cursor_row]
        if not line_str:
            return 0, cursor_row

        xoff = 0
        halign = self.halign
        base_dir = self.base_direction or self._resolved_base_dir
        auto_halign_r = halign == "auto" and base_dir and "rtl" in base_dir
        if halign == "center":
            viewport_width = self.width - padding_left - padding_right
            xoff = max(0, int((viewport_width - self._get_row_width(cursor_row)) / 2))
        elif halign == "right" or auto_halign_r:
            viewport_width = self.width - padding_left - padding_right
            xoff = max(0, int(viewport_width - self._get_row_width(cursor_row)))

        target_px = cursor_x + scroll_x - padding_left - xoff
        if target_px <= 0:
            return 0, cursor_row

        get_text_width = self._get_text_width
        tab_width = self.tab_width
        label_cached = self._label_cached
        n = len(line_str)

        low = 0
        high = n
        while low < high:
            mid = (low + high) // 2
            prefix_w = get_text_width(line_str[:mid], tab_width, label_cached)
            char_w = get_text_width(line_str[mid], tab_width, label_cached)
            if target_px < prefix_w + char_w * 0.6:
                high = mid
            else:
                low = mid + 1
        return low, cursor_row

    def _update_graphics(self, *largs):
        if EventLoop.window is None:
            return

        self.canvas.clear()

        line_height = self.line_height
        dy = line_height + self.line_spacing
        if dy <= 0:
            return

        scroll_x = self.scroll_x
        scroll_y = self.scroll_y

        showing_hint = not self._lines or (not self._lines[0] and len(self._lines) == 1)
        if showing_hint and not self.hint_text:
            self._visible_lines_range = 0, 0
            return

        padding_left, padding_top, padding_right, padding_bottom = self.padding
        x = self.x + padding_left
        y_top0 = self.top - padding_top + scroll_y
        miny = self.y + padding_bottom
        maxy = self.top - padding_top
        halign = self.halign
        base_dir = self.base_direction
        auto_halign_r = halign == "auto" and base_dir and "rtl" in base_dir
        viewport_pos = scroll_x, 0

        if showing_hint:
            if self.hint_text and not self._hint_text_labels:
                super()._refresh_hint_text()
            rects = self._hint_text_rects
            labels = self._hint_text_labels
            lines = self._hint_text_lines
        else:
            rects = self._lines_rects
            labels = self._lines_labels
            lines = self._lines

            # Highlight active cursor row subtly when focused without an active selection.
            if self.focus and not self._selection and self.active_line_color[3] > 0:
                active_y_top = y_top0 - self.cursor_row * dy
                active_bottom = max(miny, active_y_top - line_height)
                active_top = min(maxy, active_y_top)
                active_w = max(0.0, self.width - padding_left - padding_right)
                if active_top > active_bottom and active_w > 0:
                    self.canvas.add(Color(*self.active_line_color))
                    self.canvas.add(Rectangle(pos=(x, active_bottom), size=(active_w, active_top - active_bottom)))

        # MarkupLabel textures bake in their own syntax & foreground colors; draw untinted.
        tex_tint = Color(1, 1, 1, 1)
        if self.disabled:
            tex_tint.a = 0.5
        self.canvas.add(tex_tint)

        n_lines = len(lines)
        first_line = max(0, int((y_top0 - (maxy + dy)) // dy)) if y_top0 > maxy + dy else 0
        y = y_top0 - first_line * dy
        fst_visible_ln = None
        last_line = first_line

        for line_num in range(first_line, n_lines):
            if y <= miny:
                break
            if miny < y < maxy + dy:
                if showing_hint:
                    tex = labels[line_num]
                else:
                    tex, _rect = self._ensure_line_visual(line_num)
                if tex is not None:
                    if fst_visible_ln is None:
                        fst_visible_ln = line_num
                    last_line = line_num
                    y = self._draw_line(
                        lines[line_num],
                        line_num,
                        tex,
                        viewport_pos,
                        line_height,
                        miny,
                        maxy,
                        x,
                        y,
                        base_dir,
                        halign,
                        rects,
                        auto_halign_r,
                    )
            y -= dy

        if fst_visible_ln is not None:
            self._visible_lines_range = (fst_visible_ln, last_line + 1)
        else:
            self._visible_lines_range = (0, 0)

        self._update_graphics_selection()

    def _update_graphics_selection(self):
        if not self._selection or EventLoop.window is None:
            return
        dy = self.line_height + self.line_spacing
        if dy <= 0:
            return
        padding_top = self.padding[1]
        padding_bottom = self.padding[3]
        miny = self.y + padding_bottom
        maxy = self.top - padding_top + dy
        first_visible_line = max(0, math.floor(self.scroll_y / dy))
        last_visible_line = min(len(self._lines), math.ceil((self.scroll_y + maxy - miny) / dy))
        a, b = sorted((self._selection_from, self._selection_to))
        sel_start_row = self.get_cursor_from_index(a)[1]
        sel_end_row = self.get_cursor_from_index(b)[1]
        for line_num in range(
            max(sel_start_row, first_visible_line),
            min(sel_end_row + 1, max(0, last_visible_line - 1)),
        ):
            self._ensure_line_visual(line_num)
        super()._update_graphics_selection()

    # ------------------------------------------------------------------
    # Preserving scroll & cursor across Kivy TextInput quirks
    # ------------------------------------------------------------------
    def _refresh_line_options(self, *largs):
        """Preserve cursor and scroll position when font or line options refresh."""
        prev_cursor = self.cursor
        prev_sx = self.scroll_x
        prev_sy = self.scroll_y
        had_lines = bool(self._lines and (len(self._lines) > 1 or self._lines[0]))

        self._line_options = None
        self._get_line_options()
        self._refresh_text_from_property()
        self._refresh_hint_text()

        if had_lines and self._lines:
            max_row = len(self._lines) - 1
            row = int(_clamp(prev_cursor[1], 0, max_row))
            col = int(_clamp(prev_cursor[0], 0, len(self._lines[row])))
            self._cursor = (col, row)
            self.scroll_x = _clamp(prev_sx, 0.0, self._max_scroll_x())
            self.scroll_y = _clamp(prev_sy, 0.0, self._max_scroll_y())
            self._trigger_update_graphics()
            self._schedule_update_overlays()

    def on_size(self, instance, value):
        if self.do_wrap:
            super().on_size(instance, value)
            return
        prev_sx = self.scroll_x
        prev_sy = self.scroll_y
        if self.hint_text:
            self._refresh_hint_text()
        self.scroll_x = _clamp(prev_sx, 0.0, self._max_scroll_x())
        self.scroll_y = _clamp(prev_sy, 0.0, self._max_scroll_y())
        self._trigger_update_graphics()
        self._schedule_update_overlays()

    def do_backspace(self, from_undo=False, mode="bkspc"):
        """Prevent stock TextInput.do_backspace from jumping scroll_x to get_max_scroll_x()."""
        prev_sx = self.scroll_x
        super().do_backspace(from_undo=from_undo, mode=mode)
        self.scroll_x = _clamp(prev_sx, 0.0, self._max_scroll_x())
        self._adjust_viewport(*self.cursor)
        self._trigger_update_graphics()

    def do_undo(self):
        """Prevent stock TextInput.do_undo from jumping scroll_x to get_max_scroll_x()."""
        prev_sx = self.scroll_x
        super().do_undo()
        self.scroll_x = _clamp(prev_sx, 0.0, self._max_scroll_x())
        self._adjust_viewport(*self.cursor)
        self._trigger_update_graphics()

    def scroll_to_top(self) -> None:
        """Place caret at (0, 0) and scroll viewport to the top-left origin."""
        if self._lines:
            self._cursor = (0, 0)
            self.cursor = (0, 0)
        self.scroll_x = 0.0
        self.scroll_y = 0.0
        if hasattr(self._adjust_viewport, "cancel"):
            self._adjust_viewport.cancel()
        self._trigger_update_graphics()
        self._schedule_update_overlays()

    # ------------------------------------------------------------------
    # Gutter metrics, max scroll calculations, & canvas.after overlays
    # ------------------------------------------------------------------
    def _line_count(self) -> int:
        lines = getattr(self, "_lines", None) or []
        return max(1, len(lines))

    def _measure_line_gutter_width(self) -> float:
        digits = max(2, len(str(self._line_count())))
        sample = "0" * digits
        self._get_line_options()
        ext_w = self._label_cached.get_extents(sample)[0]
        return float(ext_w) + float(self.line_gutter_padding) * 2

    def _on_line_number_style(self, *_args) -> None:
        self._line_number_cache.clear()
        self._schedule_update_overlays()

    def _compute_wanted_padding(self, *, has_hbar: bool | None = None) -> tuple[float, float, float, float]:
        left = float(self._line_gutter_width) + float(self.text_left_padding)
        vpad = float(self.content_vertical_padding)
        right = float(self.bar_width) + float(self.bar_margin) * 2 + dp(4)
        if has_hbar is None:
            has_hbar = self._max_scroll_x_for_hpad(left + right) > 0
        bottom = max(vpad, float(self.bar_width) + float(self.bar_margin) * 2 + dp(4)) if has_hbar else vpad
        return (left, vpad, right, bottom)

    def _apply_wanted_padding(self) -> bool:
        if self._updating_padding:
            return False
        wanted = self._compute_wanted_padding()
        cur = list(getattr(self, "padding", ()))
        if len(cur) == 4 and all(abs(float(cur[i]) - wanted[i]) <= 0.5 for i in range(4)):
            return False
        self._updating_padding = True
        try:
            self.padding = wanted
        finally:
            self._updating_padding = False
        return True

    def _on_gutter_metrics(self, *_args) -> None:
        self._line_number_cache.clear()
        self._max_width_dirty = True
        self._cached_max_content_width = None
        self._line_gutter_width = self._measure_line_gutter_width()
        self._apply_wanted_padding()
        self._schedule_update_overlays()

    def _schedule_update_overlays(self, *_args) -> None:
        self._trigger_overlays()

    def _update_overlays(self, *_args) -> None:
        wanted_gutter = self._measure_line_gutter_width()
        if abs(wanted_gutter - float(self._line_gutter_width)) > 0.5:
            self._line_gutter_width = wanted_gutter
        self._apply_wanted_padding()
        self._update_line_gutter()
        self._update_bars()
        self._update_border_outline()

    def _max_content_width(self) -> float:
        if not self._max_width_dirty and self._cached_max_content_width is not None:
            return max(float(self._max_rendered_line_width), self._cached_max_content_width)

        lines = self._lines
        if not lines:
            self._max_width_dirty = False
            self._cached_max_content_width = 0.0
            return 0.0

        tab_extra = max(0, int(self.tab_width) - 1)
        if tab_extra:
            candidate_indices = heapq.nlargest(
                _LONGEST_LINE_SAMPLE_COUNT,
                range(len(lines)),
                key=lambda idx: len(lines[idx]) + lines[idx].count("\t") * tab_extra,
            )
        else:
            candidate_indices = heapq.nlargest(
                _LONGEST_LINE_SAMPLE_COUNT,
                range(len(lines)),
                key=lambda idx: len(lines[idx]),
            )

        self._longest_line_indices = candidate_indices
        max_w = float(self._max_rendered_line_width)
        for idx in candidate_indices:
            w = float(self._get_row_width(idx))
            if w > max_w:
                max_w = w
        self._cached_max_content_width = max_w
        self._max_width_dirty = False
        return max_w

    def _max_scroll_x_for_hpad(self, hpad: float) -> float:
        if self.width <= 0:
            return 0.0
        return max(0.0, self._max_content_width() + hpad - float(self.width))

    def _max_scroll_y(self) -> float:
        return max(0.0, float(self.minimum_height) - float(self.height))

    def get_max_scroll_x(self):
        cur_pad = list(getattr(self, "padding", (0.0, 0.0, 0.0, 0.0)))
        hpad = float(cur_pad[0]) + float(cur_pad[2])
        return self._max_scroll_x_for_hpad(hpad)

    def _max_scroll_x(self) -> float:
        try:
            return float(self.get_max_scroll_x())
        except Exception:
            return 0.0

    def _line_number_texture(self, text: str, *, active: bool = False) -> Texture | None:
        if EventLoop.window is None:
            return None
        color = tuple(self.active_line_number_color if active else self.line_number_color)
        font_name = _ensure_font_available(self.font_name)
        key = (text, float(self.font_size), font_name, color)
        cached = self._line_number_cache.get(key)
        if cached is not None:
            return cached
        label = CoreLabel(
            text=text,
            font_size=self.font_size,
            font_name=font_name,
            color=color,
            halign="right",
            valign="middle",
        )
        label.refresh()
        texture = label.texture
        self._line_number_cache[key] = texture
        return texture

    def _update_line_gutter(self) -> None:
        if (
            self._line_gutter_bg is None
            or self._line_gutter_color_instr is None
            or self._line_gutter_border_color_instr is None
            or self._line_gutter_border is None
            or self._line_numbers_group is None
        ):
            return

        gutter_w = float(self._line_gutter_width)
        show_edge = bool(getattr(self, "show_field_edge", True)) and self.background_color[3] > 0
        inset = dp(1) if show_edge else 0.0
        radius = max(0.0, dp(getattr(self, "field_radius", 0)) - inset) if self.background_color[3] > 0 else 0.0

        self._line_gutter_color_instr.rgba = self.line_gutter_color
        self._line_gutter_bg.pos = (self.x + inset, self.y + inset)
        self._line_gutter_bg.size = (max(0.0, gutter_w - inset), max(0.0, self.height - 2 * inset))
        self._line_gutter_bg.radius = [radius, 0.0, 0.0, radius] if radius > 0 else [0.0, 0.0, 0.0, 0.0]

        self._line_gutter_border_color_instr.rgba = self.line_gutter_border_color
        self._line_gutter_border.pos = (self.x + gutter_w - dp(1), self.y + inset)
        self._line_gutter_border.size = (dp(1), max(0.0, self.height - 2 * inset))

        self._line_numbers_group.clear()
        if EventLoop.window is None or self.height <= 0 or self.width <= 0:
            return

        dy = float(self.line_height) + float(self.line_spacing)
        if dy <= 0:
            return

        padding_top = float(self.padding[1])
        padding_bottom = float(self.padding[3])
        scroll_y = float(self.scroll_y)
        y_top0 = self.top - padding_top + scroll_y
        miny = self.y + padding_bottom
        maxy = self.top - padding_top
        if maxy <= miny:
            return

        right_pad = float(self.line_gutter_padding)
        n_lines = self._line_count()
        active_row = self.cursor_row if self.focus else -1

        first_line = max(0, int((y_top0 - (maxy + dy)) // dy)) if y_top0 > maxy + dy else 0
        y = y_top0 - first_line * dy

        gutter_tint = Color(1, 1, 1, 1)
        if self.disabled:
            gutter_tint.a = 0.5
        self._line_numbers_group.add(gutter_tint)
        for line_num in range(first_line, n_lines):
            if y <= miny:
                break
            if miny < y < maxy + dy:
                texture = self._line_number_texture(str(line_num + 1), active=line_num == active_row)
                if texture is not None and texture.height > 0 and texture.width > 0:
                    tex_w, tex_h = float(texture.width), float(texture.height)
                    tx = self.x + gutter_w - right_pad - tex_w
                    by = y - self.line_height + (self.line_height - tex_h) * 0.5
                    top_y = by + tex_h
                    crop_top = max(0.0, top_y - maxy)
                    crop_bottom = max(0.0, miny - by)
                    draw_h = tex_h - crop_top - crop_bottom
                    if draw_h > 0:
                        orig_h, orig_w = texture.tex_coords[1], texture.tex_coords[2]
                        v0 = orig_h * (1.0 - crop_bottom / tex_h)
                        v1 = orig_h * (crop_top / tex_h)
                        tex_coords = (0.0, v0, orig_w, v0, orig_w, v1, 0.0, v1)
                        self._line_numbers_group.add(
                            Rectangle(
                                texture=texture,
                                pos=(int(tx), by + crop_bottom),
                                size=(tex_w, draw_h),
                                tex_coords=tex_coords,
                            )
                        )
            y -= dy

    def _vbar_geometry(self) -> tuple[float, float, float, float]:
        bw = float(self.bar_width)
        margin = float(self.bar_margin)
        x = self.x + self.width - bw - margin
        y = self.y + margin
        h = max(0.0, self.height - 2 * margin)
        if self._max_scroll_x() > 0:
            h = max(0.0, h - bw - margin)
        return x, y, bw, h

    def _hbar_geometry(self) -> tuple[float, float, float, float]:
        bw = float(self.bar_width)
        margin = float(self.bar_margin)
        x = self.x + float(self._line_gutter_width) + margin
        y = self.y + margin
        right_reserve = (bw + margin) if self._max_scroll_y() > 0 else 0.0
        w = max(0.0, self.width - float(self._line_gutter_width) - 2 * margin - right_reserve)
        return x, y, w, bw

    def _update_bars(self) -> None:
        if (
            self._vbar_instr is None
            or self._hbar_instr is None
            or self._vgutter_instr is None
            or self._hgutter_instr is None
            or self._bar_color_instr is None
            or self._hbar_color_instr is None
            or self._vgutter_color_instr is None
            or self._hgutter_color_instr is None
        ):
            return

        max_sy = self._max_scroll_y()
        max_sx = self._max_scroll_x()
        pill_r = [max(dp(2), float(self.bar_width) * 0.5)]

        vx, vy, vw, vh = self._vbar_geometry()
        if max_sy > 0 and vh > 0:
            self._vgutter_color_instr.rgba = self.bar_gutter_color
            self._vgutter_instr.pos = (vx, vy)
            self._vgutter_instr.size = (vw, vh)
            self._vgutter_instr.radius = pill_r

            thumb_h = max(dp(18), vh * (self.height / max(float(self.minimum_height), 1.0)))
            thumb_h = min(thumb_h, vh)
            travel = max(0.0, vh - thumb_h)
            ratio = _clamp(float(self.scroll_y) / max_sy, 0.0, 1.0)
            thumb_y = vy + travel * (1.0 - ratio)
            self._bar_color_instr.rgba = self.bar_color if self._bar_drag_axis == "v" else self.bar_inactive_color
            self._vbar_instr.pos = (vx, thumb_y)
            self._vbar_instr.size = (vw, thumb_h)
            self._vbar_instr.radius = pill_r
        else:
            self._vgutter_instr.size = (0, 0)
            self._vbar_instr.size = (0, 0)

        hx, hy, hw, hh = self._hbar_geometry()
        if max_sx > 0 and hw > 0:
            self._hgutter_color_instr.rgba = self.bar_gutter_color
            self._hgutter_instr.pos = (hx, hy)
            self._hgutter_instr.size = (hw, hh)
            self._hgutter_instr.radius = pill_r

            viewport_w = max(1.0, float(self.width) - float(self.padding[0]) - float(self.padding[2]))
            thumb_w = max(dp(18), hw * (viewport_w / max(viewport_w + max_sx, 1.0)))
            thumb_w = min(thumb_w, hw)
            travel = max(0.0, hw - thumb_w)
            ratio = _clamp(float(self.scroll_x) / max_sx, 0.0, 1.0)
            thumb_x = hx + travel * ratio
            self._hbar_color_instr.rgba = self.bar_color if self._bar_drag_axis == "h" else self.bar_inactive_color
            self._hbar_instr.pos = (thumb_x, hy)
            self._hbar_instr.size = (thumb_w, hh)
            self._hbar_instr.radius = pill_r
        else:
            self._hgutter_instr.size = (0, 0)
            self._hbar_instr.size = (0, 0)

    def _update_border_outline(self) -> None:
        if self._border_color_instr is None or self._border_line_instr is None:
            return
        if not getattr(self, "show_field_edge", True) or self.background_color[3] <= 0:
            self._border_color_instr.rgba = (0, 0, 0, 0)
            self._border_line_instr.rounded_rectangle = (0, 0, 0, 0, 0)
            return
        edge = list(getattr(self, "field_edge", [0, 0, 0, 0]))
        if len(edge) == 3:
            edge.append(1.0)
        if self.width <= 0 or self.height <= 0 or edge[3] <= 0:
            self._border_color_instr.rgba = (0, 0, 0, 0)
            self._border_line_instr.rounded_rectangle = (0, 0, 0, 0, 0)
            return
        self._border_color_instr.rgba = edge
        r = max(0.0, dp(getattr(self, "field_radius", 0)) - dp(0.5))
        self._border_line_instr.rounded_rectangle = (
            self.x + dp(0.5),
            self.y + dp(0.5),
            max(0.0, self.width - dp(1)),
            max(0.0, self.height - dp(1)),
            r,
        )

    # ------------------------------------------------------------------
    # Touch, scrollbar drag, mouse wheel, & 2D swipe scrolling
    # ------------------------------------------------------------------
    @staticmethod
    def _point_in_rect(x: float, y: float, rect_pos, rect_size) -> bool:
        rx, ry = rect_pos
        rw, rh = rect_size
        return rw > 0 and rh > 0 and rx <= x <= rx + rw and ry <= y <= ry + rh

    def _apply_scroll(self, *, scroll_x: float | None = None, scroll_y: float | None = None) -> None:
        changed = False
        if scroll_y is not None and self.scroll_y != scroll_y:
            self.scroll_y = scroll_y
            changed = True
        if scroll_x is not None and self.scroll_x != scroll_x:
            self.scroll_x = scroll_x
            changed = True
        if changed:
            self._trigger_update_graphics()
            self._schedule_update_overlays()

    def _scroll_from_vbar_touch(self, y: float) -> None:
        max_sy = self._max_scroll_y()
        if max_sy <= 0 or self._vbar_instr is None:
            return
        _vx, vy, _vw, vh = self._vbar_geometry()
        thumb_h = self._vbar_instr.size[1]
        travel = max(1.0, vh - thumb_h)
        local = (y - self._bar_drag_offset) - vy
        ratio = 1.0 - (local / travel)
        self._apply_scroll(scroll_y=_clamp(ratio * max_sy, 0.0, max_sy))

    def _scroll_from_hbar_touch(self, x: float) -> None:
        max_sx = self._max_scroll_x()
        if max_sx <= 0 or self._hbar_instr is None:
            return
        hx, _hy, hw, _hh = self._hbar_geometry()
        thumb_w = self._hbar_instr.size[0]
        travel = max(1.0, hw - thumb_w)
        local = (x - self._bar_drag_offset) - hx
        ratio = local / travel
        self._apply_scroll(scroll_x=_clamp(ratio * max_sx, 0.0, max_sx))

    def _handle_wheel_touch(self, touch) -> bool:
        scroll_type = touch.button[6:]
        step = max(dp(16), float(self.line_height) * float(self.lines_to_scroll))
        modifiers = set(getattr(Window, "modifiers", ()) or ())
        over_hbar = (
            self._hgutter_instr is not None
            and self._max_scroll_x() > 0
            and self._point_in_rect(touch.x, touch.y, self._hgutter_instr.pos, self._hgutter_instr.size)
        )

        if scroll_type in ("left", "right") or ("shift" in modifiers and scroll_type in ("up", "down")) or over_hbar:
            max_sx = self._max_scroll_x()
            if max_sx > 0:
                if scroll_type in ("left", "down"):
                    self._apply_scroll(scroll_x=min(max_sx, float(self.scroll_x) + step))
                else:
                    self._apply_scroll(scroll_x=max(0.0, float(self.scroll_x) - step))
            return True

        max_sy = self._max_scroll_y()
        if scroll_type == "down":
            if self.scroll_y > 0:
                self._apply_scroll(scroll_y=max(0.0, float(self.scroll_y) - step))
        elif scroll_type == "up" and max_sy > 0 and self.scroll_y < max_sy:
            self._apply_scroll(scroll_y=min(max_sy, float(self.scroll_y) + step))
        return True

    def _retain_focus(self, touch) -> None:
        """Keep keyboard focus for clicks that never reach FocusBehavior.

        Gutter and scrollbar hits are consumed here. Without registering the
        touch, the window's post-touch handler treats the release as a click
        outside the field and clears focus.
        """
        if not self.is_focusable:
            return
        self.focus = True
        ignored = FocusBehavior.ignored_touch
        if touch not in ignored:
            ignored.append(touch)

    def on_touch_down(self, touch):
        if self.disabled:
            return False
        if not self.collide_point(*touch.pos):
            return super().on_touch_down(touch)

        # Handle scroll wheel everywhere inside the widget (including over gutter & bars).
        if "button" in touch.profile and touch.button.startswith("scroll"):
            return self._handle_wheel_touch(touch)

        if self._max_scroll_y() > 0 and (
            self._point_in_rect(touch.x, touch.y, self._vbar_instr.pos, self._vbar_instr.size)
            or self._point_in_rect(touch.x, touch.y, self._vgutter_instr.pos, self._vgutter_instr.size)
        ):
            touch.grab(self)
            self._bar_drag_axis = "v"
            if self._point_in_rect(touch.x, touch.y, self._vbar_instr.pos, self._vbar_instr.size):
                self._bar_drag_offset = touch.y - self._vbar_instr.pos[1]
            else:
                self._bar_drag_offset = self._vbar_instr.size[1] * 0.5
                self._scroll_from_vbar_touch(touch.y)
            self._update_bars()
            self._retain_focus(touch)
            return True

        if self._max_scroll_x() > 0 and (
            self._point_in_rect(touch.x, touch.y, self._hbar_instr.pos, self._hbar_instr.size)
            or self._point_in_rect(touch.x, touch.y, self._hgutter_instr.pos, self._hgutter_instr.size)
        ):
            touch.grab(self)
            self._bar_drag_axis = "h"
            if self._point_in_rect(touch.x, touch.y, self._hbar_instr.pos, self._hbar_instr.size):
                self._bar_drag_offset = touch.x - self._hbar_instr.pos[0]
            else:
                self._bar_drag_offset = self._hbar_instr.size[0] * 0.5
                self._scroll_from_hbar_touch(touch.x)
            self._update_bars()
            self._retain_focus(touch)
            return True

        # Ignore clicks in the line-number gutter so they don't move the caret into line 0/col 0.
        if self.x <= touch.x <= self.x + float(self._line_gutter_width):
            self._retain_focus(touch)
            return True

        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self and self._bar_drag_axis:
            if self._bar_drag_axis == "v":
                self._scroll_from_vbar_touch(touch.y)
            else:
                self._scroll_from_hbar_touch(touch.x)
            self._update_bars()
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self and self._bar_drag_axis:
            touch.ungrab(self)
            self._bar_drag_axis = None
            self._bar_drag_offset = 0.0
            self._update_bars()
            return True
        return super().on_touch_up(touch)

    def scroll_text_from_swipe(self, touch):
        scrolled = super().scroll_text_from_swipe(touch)
        if scrolled and not self.do_wrap:
            max_sx = self._max_scroll_x()
            if max_sx > 0 and touch.dx:
                self.scroll_x = _clamp(float(self.scroll_x) - float(touch.dx), 0.0, max_sx)
                self._trigger_update_graphics()
                self._schedule_update_overlays()
        return scrolled


if "GCodeCodeInput" not in Factory.classes:
    Factory.register("GCodeCodeInput", cls=GCodeCodeInput)
