"""Compact G-code file pager for the File workspace command pane."""

from __future__ import annotations

import sys
from typing import NamedTuple

from kivy.app import App
from kivy.clock import Clock, mainthread
from kivy.factory import Factory
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout

from carveracontroller.addons.tooltips.Tooltips import ToolTipButton

DEFAULT_PAGE_SIZE = 10000


class GCodePageBarState(NamedTuple):
    visible: bool
    page_label: str
    range_label: str
    start: int
    end: int


def gcode_page_bar_state(curr_page, total_pages, line_count, page_size) -> GCodePageBarState:
    """Return pager labels and visibility for a G-code file page."""
    curr = max(1, int(curr_page or 1))
    total = max(1, int(total_pages or 1))
    size = max(1, int(page_size or 1))
    count = max(0, int(line_count or 0))
    start = (curr - 1) * size + 1
    end = min(curr * size, count) if count else 0
    range_label = f"{start}–{end}" if count and end >= start else ""
    return GCodePageBarState(
        visible=int(total_pages or 0) > 1,
        page_label=f"{curr} / {total}",
        range_label=range_label,
        start=start,
        end=end,
    )


def _max_load_lines() -> int:
    main_mod = sys.modules.get("carveracontroller.main")
    if main_mod is None:
        return DEFAULT_PAGE_SIZE
    try:
        return max(1, int(getattr(main_mod, "MAX_LOAD_LINES", DEFAULT_PAGE_SIZE) or DEFAULT_PAGE_SIZE))
    except (TypeError, ValueError):
        return DEFAULT_PAGE_SIZE


class GCodePageBarButton(BoxLayout, ToolTipButton):
    icon = StringProperty("")
    icon_size = NumericProperty(18)


class GCodePageBar(BoxLayout):
    page_label = StringProperty("1 / 1")
    range_label = StringProperty("")
    bar_visible = BooleanProperty(False)
    backward_disabled = BooleanProperty(True)
    forward_disabled = BooleanProperty(True)

    def on_kv_post(self, base_widget):
        self._line_count_owner = None
        self.bind(parent=self._bind_owner)
        self._bind_owner()
        Clock.schedule_once(lambda dt: self._bind_owner(), 0)

    def _bind_owner(self, *_args):
        if getattr(self, "_line_count_owner", None) is not None:
            return
        owner = self._owning_controller()
        if owner is None:
            return
        owner.bind(
            curr_page=self._refresh_labels,
            total_pages=self._refresh_labels,
            loading_page=self._refresh_labels,
            state=self._refresh_labels,
            selected_file_line_count=self._refresh_labels,
        )
        self._line_count_owner = owner
        self._refresh_labels()

    def _owning_controller(self):
        # A screen that is not showing has no parent. Its manager is still set,
        # and that manager sits inside the connection that owns the file.
        widget = self.parent if self.parent is not None else getattr(self, "manager", None)
        seen = set()
        while widget is not None and id(widget) not in seen:
            seen.add(id(widget))
            properties = getattr(widget, "properties", None)
            if callable(properties) and "selected_file_line_count" in properties():
                return widget
            widget = widget.parent if widget.parent is not None else getattr(widget, "manager", None)
        app = App.get_running_app()
        root = getattr(app, "root", None) if app is not None else None
        if root is not None and "selected_file_line_count" in getattr(root, "properties", lambda: {})():
            return root
        return None

    @mainthread
    def _refresh_labels(self, *_args):
        owner = getattr(self, "_line_count_owner", None) or self._owning_controller()
        if owner is None:
            return
        line_count = int(getattr(owner, "selected_file_line_count", 0) or 0)
        state = gcode_page_bar_state(owner.curr_page, owner.total_pages, line_count, _max_load_lines())
        machine_busy = owner.state not in ("Idle", "N/A")
        self.page_label = state.page_label
        self.range_label = state.range_label
        self.bar_visible = state.visible
        self.backward_disabled = bool(owner.loading_page or owner.curr_page == 1 or machine_busy)
        self.forward_disabled = bool(owner.loading_page or owner.curr_page == owner.total_pages or machine_busy)

    def go_first_page(self):
        self._call_controller("first_page")

    def go_previous_page(self):
        self._call_controller("previous_page")

    def go_next_page(self):
        self._call_controller("next_page")

    def go_last_page(self):
        self._call_controller("last_page")

    def _call_controller(self, name):
        owner = getattr(self, "_line_count_owner", None) or self._owning_controller()
        method = getattr(owner, name, None) if owner is not None else None
        if callable(method):
            method()


if "GCodePageBar" not in Factory.classes:
    Factory.register("GCodePageBar", cls=GCodePageBar)
if "GCodePageBarButton" not in Factory.classes:
    Factory.register("GCodePageBarButton", cls=GCodePageBarButton)
