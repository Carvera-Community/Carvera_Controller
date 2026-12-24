"""Tooltip layout stays tight when live text changes."""

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.properties import BooleanProperty, NumericProperty, ObjectProperty
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.widget import Widget

from carveracontroller.addons.tooltips.Tooltips import (
    TOOLTIP_MIN_WIDTH,
    ToolTipButton,
    ToolTipContentLabel,
    ToolTipDropDown,
    ToolTipLabel,
    ToolTipSwitch,
    ToolTipTextInput,
    _compute_tooltip_box_size,
    _sync_tooltip_spacing,
    _TooltipHoverDispatcher,
    set_tooltips_suppressed,
    unbind_tooltip_mouse,
)
from carveracontroller.ui.file_browser.file_list import FileBrowserThumb
from carveracontroller.ui.theme import Theme

KV_PATH = Path(__file__).resolve().parents[2] / "carveracontroller" / "addons" / "tooltips" / "Tooltips.kv"
PAD = 20


class _TooltipTestApp(App):
    show_tooltips = BooleanProperty(True)
    tooltip_delay = NumericProperty(0)

    def load_kv(self, filename=None):
        return False

    def build(self):
        return Widget()


@pytest.fixture
def tooltip_kv():
    app = App.get_running_app()
    if app is None:
        app = _TooltipTestApp()
    # Tooltips.kv reads app.theme.* color tokens; mirror test_theme.py and
    # give the test app a real theme.
    if getattr(app, "theme", None) is None:
        if "theme" not in app.properties():
            app.apply_property(theme=ObjectProperty(None, rebind=True))
        app.theme = Theme()
    path = str(KV_PATH)
    if path not in Builder.files:
        Builder.load_file(path)
    return app


@contextmanager
def tooltip_button(**kwargs):
    kwargs.setdefault("text", "")
    kwargs.setdefault("show_tooltips", True)
    btn = ToolTipButton(**kwargs)
    # Pin the content label to a fixed pixel size: the default "15sp" scales
    # with the display DPI, so on a Retina screen the text renders at 2x and
    # grows past TOOLTIP_MIN_WIDTH, breaking the minimum-width assumptions
    # below. At 15px the layout metrics are deterministic everywhere. The
    # texture must be re-rendered for the new size to take effect.
    label = btn._tooltip.ids.tooltip_label
    label.font_size = 15
    label.texture_update()
    try:
        yield btn
    finally:
        Clock.unschedule(btn.display_tooltip)
        btn.close_tooltip()
        unbind_tooltip_mouse(btn)


def test_sync_spacing_only_when_both_contents_present():
    tip = SimpleNamespace(spacing=15)
    _sync_tooltip_spacing(tip, has_text=True, has_image=False)
    assert tip.spacing == 0
    _sync_tooltip_spacing(tip, has_text=False, has_image=True)
    assert tip.spacing == 0
    _sync_tooltip_spacing(tip, has_text=True, has_image=True)
    assert tip.spacing == 15
    _sync_tooltip_spacing(None, has_text=True, has_image=True)


def test_text_only_box_size_uses_min_width_and_ignores_spacing():
    width, height = _compute_tooltip_box_size(
        50, 18, 0, 0, has_text=True, has_image=False, horizontal=False, spacing=15
    )
    assert (width, height) == (TOOLTIP_MIN_WIDTH + PAD, 18 + PAD)


def test_vertical_image_and_text_box_size_unchanged():
    width, height = _compute_tooltip_box_size(
        80, 18, 40, 60, has_text=True, has_image=True, horizontal=False, spacing=15
    )
    assert width == max(80 + PAD, 40 + PAD, TOOLTIP_MIN_WIDTH + PAD)
    assert height == 18 + 60 + PAD


def test_horizontal_image_and_text_includes_spacing():
    width, height = _compute_tooltip_box_size(
        80, 18, 40, 32, has_text=True, has_image=True, horizontal=True, spacing=15
    )
    assert width == max(80 + 40 + PAD + 15, TOOLTIP_MIN_WIDTH + PAD)
    assert height == max(18, 32) + PAD


def test_content_label_text_change_stays_one_line():
    label = ToolTipContentLabel(text="Hide simulation")
    label.refresh_text_size()
    first_height = label.texture_size[1]
    label.text = "Show simulation"
    assert label.texture_size[1] == first_height
    assert first_height > 0
    assert label.text_size[1] is None


def test_live_text_change_does_not_add_top_gap(tooltip_kv):
    with tooltip_button(tooltip_txt="Hide simulation") as btn:
        tip = btn._tooltip
        label = tip.ids.tooltip_label
        tip.do_layout()
        height_before = tip.height
        gap_before = tip.top - label.top
        width_before = tip.width

        btn.tooltip_txt = "Show simulation"
        tip.do_layout()

        assert tip.spacing == 0
        assert tip.height == height_before
        assert tip.width == width_before == TOOLTIP_MIN_WIDTH + PAD
        assert tip.top - label.top == gap_before
        assert gap_before == pytest.approx(tip.padding[1], abs=1)


def test_image_tooltips_keep_spacing(tooltip_kv):
    with tooltip_button(tooltip_txt="Probe diameter") as btn:
        tip = btn._tooltip
        tip.ids.tooltip_image.size = (80, 80)
        btn._update_tooltip_size()
        assert tip.spacing == 15

        btn.tooltip_horizontal = True
        tip.ids.tooltip_image.size = (32, 32)
        btn._update_tooltip_size()
        assert tip.spacing == 15
        assert tip.orientation == "horizontal"


def test_markup_text_change_does_not_add_spacing(tooltip_kv):
    with tooltip_button(tooltip_txt="[b]Hide simulation[/b]", tooltip_markup=True) as btn:
        tip = btn._tooltip
        label = tip.ids.tooltip_label
        tip.do_layout()
        height_before = tip.height
        gap_before = tip.top - label.top

        btn.tooltip_txt = "[b]Show simulation[/b]"
        tip.do_layout()

        assert tip.spacing == 0
        assert tip.height == height_before
        assert tip.top - label.top == gap_before
        assert gap_before == pytest.approx(tip.padding[1], abs=1)


# --- Hover dispatch (on_mouse_pos fast path, pending flag, teardown) ---

HOVER_CLASSES = [ToolTipButton, ToolTipLabel, ToolTipSwitch, ToolTipDropDown, ToolTipTextInput]
# The test widget sits at (200, 200) with a 50x50 box; these are safely
# outside / inside that box in window coordinates. The host is a FloatLayout
# on the Window, so to_widget() is the identity.
FAR_POS = (10, 10)
OVER_POS = (210, 210)


@contextmanager
def tooltip_widget(cls, **kwargs):
    kwargs.setdefault("tooltip_txt", "Hover tip")
    w = cls(**kwargs)
    w.size_hint = (None, None)
    # Tooltips.kv binds show_tooltips and tooltip_delay to the running app,
    # and kv rules are applied after constructor kwargs. In a full-suite run
    # the app is the real MakeraApp, so the bindings would override any
    # values passed in above with user-config ones (tooltip_delay in
    # particular would outlast the two Clock.tick() calls below). Pin the
    # values the hover tests rely on instead.
    w.show_tooltips = True
    w.tooltip_delay = 0
    # on_mouse_pos needs get_root_window() and ToolTipButton.display_tooltip
    # refuses detached widgets, so attach a host to the Window like the real
    # tree does.
    host = FloatLayout()
    Window.add_widget(host)
    host.add_widget(w)
    w.pos = (200, 200)
    w.size = (50, 50)
    try:
        yield w
    finally:
        Clock.unschedule(w.display_tooltip)
        w.close_tooltip()
        unbind_tooltip_mouse(w)
        host.remove_widget(w)
        Window.remove_widget(host)


def _display_scheduled(widget):
    # ClockEvent exposes the stored callback via get_callback(); bound
    # methods compare equal when they share function and instance.
    return any(event.get_callback() == widget.display_tooltip for event in Clock.get_events())


@pytest.mark.parametrize("cls", HOVER_CLASSES)
def test_far_pointer_is_a_noop(tooltip_kv, cls):
    with tooltip_widget(cls) as w:
        w.on_mouse_pos(Window, FAR_POS)
        assert w._display_pending is False
        assert w._tooltip.parent is None
        assert not _display_scheduled(w)


@pytest.mark.parametrize("cls", HOVER_CLASSES)
def test_hover_schedules_then_displays(tooltip_kv, cls):
    with tooltip_widget(cls) as w:
        w.on_mouse_pos(Window, OVER_POS)
        assert w._display_pending is True
        assert _display_scheduled(w)
        assert w._tooltip.parent is None  # not shown before the delay elapses

        Clock.tick()
        Clock.tick()

        assert w._tooltip.parent is Window
        assert w._display_pending is False


@pytest.mark.parametrize("cls", HOVER_CLASSES)
def test_leave_during_pending_never_displays(tooltip_kv, cls):
    with tooltip_widget(cls) as w:
        w.on_mouse_pos(Window, OVER_POS)
        assert w._display_pending is True

        # Pointer leaves before the delay elapses: the scheduled display
        # must be cancelled instead of flashing a stray tooltip later.
        w.on_mouse_pos(Window, FAR_POS)

        assert w._display_pending is False
        assert not _display_scheduled(w)
        Clock.tick()
        Clock.tick()
        assert w._tooltip.parent is None


@pytest.mark.parametrize("cls", HOVER_CLASSES)
def test_attached_tooltip_closes_when_pointer_leaves(tooltip_kv, cls):
    with tooltip_widget(cls) as w:
        w.on_mouse_pos(Window, OVER_POS)
        Clock.tick()
        Clock.tick()
        assert w._tooltip.parent is Window

        w.on_mouse_pos(Window, FAR_POS)

        assert w._tooltip.parent is None
        assert w._display_pending is False


@pytest.mark.parametrize("cls", HOVER_CLASSES)
def test_close_tooltip_cancels_pending_display(tooltip_kv, cls):
    with tooltip_widget(cls) as w:
        w.on_mouse_pos(Window, OVER_POS)
        assert w._display_pending is True
        assert _display_scheduled(w)

        # Click / teardown can close while the delay is still running.
        # Leaving afterwards must not let that leftover schedule attach a
        # stray tooltip.
        w.close_tooltip()
        assert w._display_pending is False
        assert not _display_scheduled(w)

        w.on_mouse_pos(Window, FAR_POS)
        Clock.tick()
        Clock.tick()
        assert w._tooltip.parent is None


@pytest.mark.parametrize("cls", HOVER_CLASSES)
def test_idle_handler_skips_modal_scan(tooltip_kv, cls, monkeypatch):
    calls = {"count": 0}

    def _count_modal(widget=None):
        calls["count"] += 1
        return False

    monkeypatch.setattr("carveracontroller.addons.tooltips.Tooltips.is_blocked_by_modal", _count_modal)
    with tooltip_widget(cls) as w:
        w.on_mouse_pos(Window, FAR_POS)
        assert calls["count"] == 0
        w.on_mouse_pos(Window, OVER_POS)
        assert calls["count"] >= 1


def test_dispatcher_skips_idle_hit_tests_while_hovering():
    class _FakeHoverWidget:
        def __init__(self, box):
            self.box = box
            self.hit_tests = 0
            self.mouse_calls = 0

        def to_widget(self, x, y):
            return x, y

        def collide_point(self, x, y):
            self.hit_tests += 1
            left, bottom, width, height = self.box
            return left <= x <= left + width and bottom <= y <= bottom + height

        def tooltip_hover_is_active(self):
            return False

        def on_mouse_pos(self, _window, _pos):
            self.mouse_calls += 1

    dispatcher = _TooltipHoverDispatcher()
    hovered = _FakeHoverWidget((200, 200, 50, 50))
    idle = _FakeHoverWidget((400, 400, 50, 50))
    dispatcher.register(hovered)
    dispatcher.register(idle)
    try:
        dispatcher.dispatch(Window, OVER_POS)
        idle.hit_tests = 0
        hovered.hit_tests = 0
        dispatcher.dispatch(Window, (215, 215))
        assert hovered.hit_tests == 1
        assert idle.hit_tests == 0
        assert idle.mouse_calls == 0
    finally:
        dispatcher.unregister(hovered)
        dispatcher.unregister(idle)
        if dispatcher._bound:
            Window.unbind(mouse_pos=dispatcher._on_mouse_pos)


def test_thumb_idle_handler_skips_modal_scan(tooltip_kv, monkeypatch):
    calls = {"count": 0}

    def _count_modal():
        calls["count"] += 1
        return False

    thumb = FileBrowserThumb(source="data/file-outline.png", show_tooltips=True)
    thumb.size_hint = (None, None)
    host = FloatLayout()
    Window.add_widget(host)
    host.add_widget(thumb)
    thumb.pos = (200, 200)
    thumb.size = (50, 50)
    thumb.show_tooltips = True
    monkeypatch.setattr(thumb, "_is_blocked_by_modal", _count_modal)
    try:
        thumb.on_mouse_pos(Window, FAR_POS)
        assert calls["count"] == 0
        thumb.on_mouse_pos(Window, OVER_POS)
        assert calls["count"] >= 1
    finally:
        Clock.unschedule(thumb.display_tooltip)
        thumb.close_tooltip()
        unbind_tooltip_mouse(thumb)
        host.remove_widget(thumb)
        Window.remove_widget(host)


def test_suppressed_hover_never_displays(tooltip_kv):
    set_tooltips_suppressed(True)
    try:
        with tooltip_widget(ToolTipButton) as w:
            w.on_mouse_pos(Window, OVER_POS)
            # Suppression short-circuits on_mouse_pos before scheduling, so
            # nothing is pending and the tooltip never attaches.
            assert w._display_pending is False
            assert not _display_scheduled(w)
            Clock.tick()
            Clock.tick()
            assert w._tooltip.parent is None
    finally:
        set_tooltips_suppressed(False)
