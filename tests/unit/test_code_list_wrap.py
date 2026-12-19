"""G-code and MDI rows wrap long lines and grow instead of shortening."""

from types import SimpleNamespace

from kivy.base import EventLoop
from kivy.metrics import dp
from kivy.uix.label import Label

from carveracontroller.main import (
    GCodeRow,
    Row,
    code_list_row_min_height,
    store_code_list_row_height,
)

LONG_LINE = "G1 " + "X123.456 Y654.321 " * 12


def test_wrapped_label_is_taller_than_one_line():
    EventLoop.ensure_window()
    short = Label(text="G1 X1", text_size=(120, None), shorten=False, size_hint_y=None)
    long = Label(text=LONG_LINE, text_size=(120, None), shorten=False, size_hint_y=None)
    short.texture_update()
    long.texture_update()

    assert short.texture_size[1] > 0
    assert long.texture_size[1] > short.texture_size[1]


def test_mdi_row_grows_for_wrapped_text():
    EventLoop.ensure_window()
    row = Row()
    row.width = 120
    row.shorten = False
    row.text_size = (row.width, None)
    row.text = LONG_LINE
    row.texture_update()
    row._sync_wrapped_height()

    assert row.shorten is False
    assert row.height > code_list_row_min_height()
    assert row.height == max(dp(20), row.texture_size[1])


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
