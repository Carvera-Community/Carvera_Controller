"""Live monitoring-graph draws skip repeat layout and blit unchanged axes."""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from kivy.app import App
from kivy.base import EventLoop
from kivy.properties import BooleanProperty, NumericProperty, ObjectProperty
from kivy.uix.widget import Widget

from carveracontroller.ui.graph_widget_twinx import StaticMatplotFigureTwinx
from carveracontroller.ui.theme import Theme

_ROOT = Path(__file__).resolve().parents[2] / "carveracontroller"


class _GraphTestApp(App):
    show_tooltips = BooleanProperty(False)
    tooltip_delay = NumericProperty(0)
    theme = ObjectProperty(None, rebind=True)

    def load_kv(self, filename=None):
        return False

    def build(self):
        return Widget()


def _ensure_app():
    app = App.get_running_app()
    if app is None:
        app = _GraphTestApp()
    if getattr(app, "theme", None) is None:
        if "theme" not in app.properties():
            app.apply_property(theme=ObjectProperty(None, rebind=True))
        app.theme = Theme()
    EventLoop.ensure_window()
    return app


def _make_chart():
    _ensure_app()
    fig, ax1 = plt.subplots(1, 1)
    ax2 = ax1.twinx()
    (line1,) = ax1.plot([0, 1], [1, 2], linewidth=1.5)
    (line2,) = ax2.plot([0, 1], [3, 4], linewidth=1.5)
    chart = StaticMatplotFigureTwinx()
    chart._freeze_layout_after_draw = True
    chart.size_hint = (None, None)
    chart.size = (400, 240)
    chart.figure = fig
    chart.request_layout()
    chart.xmin, chart.xmax = 0, 1
    chart.ymin, chart.ymax = 0, 3
    chart.ymin2, chart.ymax2 = 0, 5
    return chart, line1, line2


def _bitmap_bytes(chart):
    return bytes(chart._bitmap)


def test_draw_series_replaces_the_previous_line():
    chart, line1, line2 = _make_chart()
    line1.set_data([0, 1], [0.2, 0.2])
    line2.set_data([0, 1], [0.3, 0.3])
    chart.draw_series()

    line1.set_data([0, 1], [2.4, 2.4])
    line2.set_data([0, 1], [4.2, 4.2])
    chart.draw_series()
    updated = np.frombuffer(_bitmap_bytes(chart), dtype=np.uint8).copy()

    chart.figcanvas.draw()
    redrawn = np.frombuffer(_bitmap_bytes(chart), dtype=np.uint8)
    height = int(chart.bt_h)
    width = int(chart.bt_w)
    updated = updated.reshape(height, width, 4)
    redrawn = redrawn.reshape(height, width, 4)
    delta = np.abs(updated.astype(int) - redrawn.astype(int))
    changed = np.any(delta > 0, axis=2)
    # Blit can differ by a few pixels where the line meets the spine.
    # A leftover previous series would disagree across the plot interior.
    assert int(changed.sum()) < 80
    axes_left = chart.figure.axes[0].bbox.x0
    axes_right = chart.figure.axes[0].bbox.x1
    xs = np.where(changed)[1]
    if xs.size:
        assert np.all((xs <= axes_left + 2) | (xs >= axes_right - 2))


def test_draw_series_skips_repeat_layout_when_limits_are_unchanged():
    chart, line1, line2 = _make_chart()
    figure_draws = {"count": 0}
    original_draw = chart.figure.draw

    def _count_draw(*args, **kwargs):
        figure_draws["count"] += 1
        return original_draw(*args, **kwargs)

    chart.figure.draw = _count_draw

    chart.draw_series()
    assert figure_draws["count"] == 1
    assert chart._layout_needed is False
    first_texture = chart._img_texture

    line1.set_data([0, 1], [1.5, 2.5])
    line2.set_data([0, 1], [3.5, 4.5])
    chart.draw_series()

    assert figure_draws["count"] == 1
    assert chart._layout_needed is False
    assert chart._img_texture is first_texture


def test_draw_series_redraws_when_axis_limits_change():
    chart, _line1, _line2 = _make_chart()
    figure_draws = {"count": 0}
    original_draw = chart.figure.draw

    def _count_draw(*args, **kwargs):
        figure_draws["count"] += 1
        return original_draw(*args, **kwargs)

    chart.figure.draw = _count_draw
    chart.draw_series()
    chart.ymax = 20
    chart.draw_series()

    assert figure_draws["count"] == 2
    assert chart._layout_needed is False


def test_resize_draws_the_figure_once():
    chart, _line1, _line2 = _make_chart()
    chart.draw_series()
    draws = {"count": 0}
    original_draw = chart.figcanvas.draw

    def _count_draw(*args, **kwargs):
        draws["count"] += 1
        return original_draw(*args, **kwargs)

    chart.figcanvas.draw = _count_draw
    chart.size = (420, 260)

    assert draws["count"] == 1
    assert chart._layout_needed is False
