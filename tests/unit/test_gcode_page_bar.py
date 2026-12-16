"""Tests for G-code file pager label and visibility helpers."""

from kivy.clock import Clock
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.relativelayout import RelativeLayout
from kivy.uix.screenmanager import Screen, ScreenManager

from carveracontroller.ui.GCodePageBar import GCodePageBar, gcode_page_bar_state


def test_hidden_when_file_fits_on_one_page():
    state = gcode_page_bar_state(1, 1, 41, 10000)
    assert state.visible is False
    assert state.page_label == "1 / 1"
    assert state.range_label == "1–41"


def test_hidden_when_file_is_empty():
    state = gcode_page_bar_state(1, 1, 0, 10000)
    assert state.visible is False
    assert state.page_label == "1 / 1"
    assert state.range_label == ""


def test_first_page_of_multipage_file():
    state = gcode_page_bar_state(1, 3, 25000, 10000)
    assert state.visible is True
    assert state.page_label == "1 / 3"
    assert state.range_label == "1–10000"
    assert state.start == 1
    assert state.end == 10000


def test_middle_page_range():
    state = gcode_page_bar_state(2, 3, 25000, 10000)
    assert state.visible is True
    assert state.page_label == "2 / 3"
    assert state.range_label == "10001–20000"


def test_last_partial_page_range():
    state = gcode_page_bar_state(3, 3, 25000, 10000)
    assert state.visible is True
    assert state.page_label == "3 / 3"
    assert state.range_label == "20001–25000"


def test_exact_page_size_multiple():
    state = gcode_page_bar_state(2, 2, 20000, 10000)
    assert state.visible is True
    assert state.range_label == "10001–20000"


def test_zero_total_pages_is_treated_as_single_page():
    state = gcode_page_bar_state(1, 0, 0, 10000)
    assert state.visible is False
    assert state.page_label == "1 / 1"


def test_page_bar_follows_a_screen_that_is_not_showing():
    """The File screen is unparented while Control is current. The pager still binds."""

    class _Owner(RelativeLayout):
        selected_file_line_count = NumericProperty(0)
        curr_page = NumericProperty(1)
        total_pages = NumericProperty(1)
        loading_page = BooleanProperty(False)
        state = StringProperty("Idle")

    owner = _Owner()
    screens = ScreenManager()
    shown = Screen(name="Control")
    hidden = Screen(name="File")
    bar = GCodePageBar()
    hidden.add_widget(bar)
    screens.add_widget(shown)
    screens.add_widget(hidden)
    owner.add_widget(screens)
    for _ in range(3):
        Clock.tick()

    owner.selected_file_line_count = 25000
    owner.curr_page = 2
    owner.total_pages = 3
    for _ in range(3):
        Clock.tick()

    assert bar.bar_visible is True
    assert bar.page_label == "2 / 3"
    assert bar.range_label == "10001–20000"
