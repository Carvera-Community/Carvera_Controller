"""Tests for resume-at-line work coordinate system recovery."""

import pytest

from carveracontroller.Controller import Controller


@pytest.mark.parametrize(
    ("mode_line", "expected", "unexpected"),
    (
        ("G21 G20\n", "buffer G20", "buffer G21"),
        ("G91 G090\n", "buffer G90", "buffer G91"),
        ("G55 G54\n", "buffer G54", "buffer G55"),
        ("G59 G59.2\n", "buffer G59.2", "buffer G59"),
        ("M7 M9\n", None, "buffer M7"),
    ),
)
def test_last_modal_word_on_a_shared_line_is_restored(mode_line, expected, unexpected):
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (None, None, None, None)

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=[mode_line, "G1 X1 F100\n", "X2\n"])

    if expected:
        assert expected in commands
    assert unexpected not in commands


def test_incremental_mode_is_restored_after_absolute_positioning():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)
    lines = ["G90\n", "G1 X0 Y0 Z-3 F100\n", "G91\n", "G1 X1 Y2\n", "X1\n"]

    commands = controller.playStartLineCommand("job.nc", 5, preview=True, lines=lines)

    assert (
        commands.index("buffer G90")
        < commands.index("buffer G0 X1.000 Y2.000")
        < commands.index("buffer G1 Z-3.000")
        < commands.index("buffer G91")
        < commands.index("buffer G1")
    )


def test_absolute_mode_is_forced_without_a_distance_word():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, None, None)

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=["G1 X1 Y2 F100\n", "X3\n"])

    assert commands.index("buffer G90") < commands.index("buffer G0 X1.000 Y2.000")
    assert "buffer G91" not in commands


def test_g53_does_not_replace_active_work_coordinate_system():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (None, None, None, None)
    lines = [
        "G55\n",
        "G53 G0 Z-2\n",
        "G1 X10 F100\n",
        "G1 X20\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 4, preview=True, lines=lines)

    assert "buffer G55" in commands
    assert "buffer G53" not in commands
    assert "buffer G53 G0 Z-2" in commands
