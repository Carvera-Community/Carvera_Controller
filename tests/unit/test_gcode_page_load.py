"""G-code page load assigns recycle-view data once and highlights visible rows."""

from types import SimpleNamespace

from kivy.base import EventLoop

from carveracontroller.CNC import escape_gcode_markup, highlight_gcode_line
from carveracontroller.main import GCodeRow, MachineSession, code_list_row_min_height

PAGE_SIZE = 10000


class _CountingList(list):
    def __init__(self, *args):
        super().__init__(*args)
        self.append_calls = 0

    def append(self, item):
        self.append_calls += 1
        super().append(item)


def _session(lines, curr_page=1, total_pages=1):
    root = MachineSession.__new__(MachineSession)
    root.lines = lines
    root.gcode_rv = SimpleNamespace(data=_CountingList([{"text": "old"}]), data_length=1, width=0)
    root.gcode_highlight_enabled = True
    root.curr_page = curr_page
    root.total_pages = total_pages
    root.loading_page = False
    return root


def test_load_page_assigns_plain_rows_once(monkeypatch):
    monkeypatch.setattr("carveracontroller.main.MAX_LOAD_LINES", PAGE_SIZE, raising=False)
    root = _session(["G21\n", "  G1 X1  \n", "M5"])
    previous = root.gcode_rv.data
    root.load_page(1)

    assert root.loading_page is False
    assert root.curr_page == 1
    assert root.gcode_rv.data_length == 3
    assert root.gcode_rv.data is not previous
    assert previous.append_calls == 0
    assert [row["text"] for row in root.gcode_rv.data] == ["G21", "G1 X1", "M5"]
    assert [row["line_no"] for row in root.gcode_rv.data] == [1, 2, 3]
    assert all("highlighted_text" not in row for row in root.gcode_rv.data)
    assert all("height" not in row for row in root.gcode_rv.data)


def test_load_page_stamps_row_heights_when_list_width_is_known(monkeypatch):
    monkeypatch.setattr("carveracontroller.main.MAX_LOAD_LINES", PAGE_SIZE, raising=False)
    EventLoop.ensure_window()
    root = _session(["G21\n", "G1 " + "X123.456 Y654.321 " * 12])
    root.gcode_rv.width = 420
    root.load_page(1)

    min_height = code_list_row_min_height()
    assert min_height <= root.gcode_rv.data[0]["height"] <= min_height + 2
    assert root.gcode_rv.data[1]["height"] > root.gcode_rv.data[0]["height"]


def test_load_page_uses_requested_page_slice(monkeypatch):
    lines = [f"N{i}\n" for i in range(1, PAGE_SIZE + 3)]
    monkeypatch.setattr("carveracontroller.main.MAX_LOAD_LINES", PAGE_SIZE, raising=False)
    root = _session(lines, curr_page=1, total_pages=2)
    root.load_page(2)

    assert root.curr_page == 2
    assert [row["line_no"] for row in root.gcode_rv.data] == [PAGE_SIZE + 1, PAGE_SIZE + 2]
    assert [row["text"] for row in root.gcode_rv.data] == [f"N{PAGE_SIZE + 1}", f"N{PAGE_SIZE + 2}"]


def test_visible_row_highlights_when_enabled(monkeypatch):
    app = SimpleNamespace(root=SimpleNamespace(gcode_highlight_enabled=True, coord_popup=None))
    monkeypatch.setattr("carveracontroller.main.App.get_running_app", lambda: app)
    row = GCodeRow()
    row.refresh_view_attrs(None, 0, {"line_no": 1, "text": "G1 X10"})

    assert row.text == "G1 X10"
    assert row.highlighted_text == highlight_gcode_line("G1 X10")
    assert "[color=" in row.highlighted_text


def test_visible_row_escapes_markup_when_highlight_disabled(monkeypatch):
    app = SimpleNamespace(root=SimpleNamespace(gcode_highlight_enabled=False, coord_popup=None))
    monkeypatch.setattr("carveracontroller.main.App.get_running_app", lambda: app)
    row = GCodeRow()
    row.refresh_view_attrs(None, 0, {"line_no": 1, "text": "G1 X[1]"})

    assert row.highlighted_text == escape_gcode_markup("G1 X[1]")
    assert "[1]" not in row.highlighted_text


def test_recycled_row_replaces_previous_highlight(monkeypatch):
    app = SimpleNamespace(root=SimpleNamespace(gcode_highlight_enabled=True, coord_popup=None))
    monkeypatch.setattr("carveracontroller.main.App.get_running_app", lambda: app)
    row = GCodeRow()
    row.refresh_view_attrs(None, 0, {"line_no": 1, "text": "G1 X10"})
    first = row.highlighted_text
    row.refresh_view_attrs(None, 1, {"line_no": 2, "text": "M5"})

    assert row.highlighted_text != first
    assert row.highlighted_text == highlight_gcode_line("M5")
