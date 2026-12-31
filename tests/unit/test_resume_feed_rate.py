"""Tests for resume-at-line feed-rate recovery."""

import pytest

from carveracontroller.Controller import Controller


@pytest.mark.parametrize(
    ("lines", "expected"),
    (
        (["G1 X0 F100\n", "F275\n", "G0 X1\n", "G1 X2\n"], 275.0),
        (["G1 X0 F100\n", "X10Y10G1F425\n", "G28\n", "G1 X2\n"], 425.0),
        (["G1 X0 F100\n", "G1 X1 ; F900\n", "G0 X2\n", "G1 X3\n"], 100.0),
        (["G1 X0 F100\n", "G1 X1 (F900)\n", "G0 X2\n", "G1 X3\n"], 100.0),
        (["G1 X0 F100\n", "G0 X1 F5000\n", "G0 X2\n", "G1 X3\n"], 100.0),
        (["G1 X0 F100\n", "G53 G00 Z-2 F5000\n", "G0 X2\n", "G1 X3\n"], 100.0),
        (["G1 X0 F100\n", "G0 X1\n", "Y2 F5000\n", "G1 X3\n"], 100.0),
        (["G1 X0 F100\n", "G0 X1\n", "F200 X2\n", "X3\n"], 200.0),
        (["G0 X0\n", "G1 X1\n", "Y2 F300\n", "X3\n"], 300.0),
    ),
)
def test_recovers_feed_from_standalone_and_tightly_packed_words(lines, expected):
    controller = Controller.__new__(Controller)

    assert controller._find_last_feed_rate(lines, 4) == expected


def test_restores_feed_before_recovery_z_move():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)
    lines = [
        "G55\n",
        "G1 X0 F100\n",
        "F275\n",
        "G1 X1\n",
        "G1 X2\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 5, preview=True, lines=lines)

    feed_index = commands.index("buffer G1 F275")
    z_index = commands.index("buffer G1 Z-3.000")
    assert feed_index < z_index


@pytest.mark.parametrize(
    "lines",
    (
        ["G1 X0 F0\n", "X1\n"],
        ["G1 X0 F-1\n", "X1\n"],
        ["G1 X0\n", "X1 F100\n"],
        ["G0 X0 F5000\n", "X1\n"],
        ["G0 X0\n", "Y1 F5000\n", "X1\n"],
    ),
)
def test_missing_cutting_feed_is_reported_as_a_warning(lines):
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)

    commands = controller.playStartLineCommand("job.nc", len(lines), preview=True, lines=lines)

    assert not any(cmd.startswith("buffer G1 F") for cmd in commands)
    assert "buffer G1 Z-3.000" in commands
    assert "feed" in controller.resume_playback_warnings(commands)


def test_inverse_time_arc_recovery_includes_fractional_feed():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, None, None)
    lines = ["G93\n", "G2 X1 Y2 I1 J0 F0.125\n", "X2 Y2 I1 J0 F0.25\n"]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert (
        commands.index("buffer G94")
        < commands.index("buffer G0 X1.000 Y2.000")
        < commands.index("buffer G93")
        < commands.index("buffer G1 F0.125")
    )
    assert commands[-2] == "buffer G2 F0.125"


def test_inverse_time_is_not_active_during_tool_change():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, None, None)
    lines = ["T2 M6\n", "G93\n", "G1 X1 Y2 F0.5\n", "X3 F0.25\n", "X4 F0.25\n"]

    commands = controller.playStartLineCommand("job.nc", 4, preview=True, lines=lines)

    assert commands.index("buffer G94") < commands.index("buffer T2 M6") < commands.index("buffer G93")


def test_inverse_time_recovery_rejects_unknown_plunge_speed():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)
    lines = ["G93\n", "G2 X1 Y2 I1 J0 F0.125\n", "X2 Y2 I1 J0 F0.25\n"]

    with pytest.raises(ValueError, match="no G94 feed rate found"):
        controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)


def test_inverse_time_recovery_plunges_in_g94_then_restores_g93():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)
    lines = [
        "G94\n",
        "G1 Z-3 F500\n",
        "G93\n",
        "G2 X1 Y2 I1 J0 F0.125\n",
        "X2 Y2 I1 J0 F0.25\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 5, preview=True, lines=lines)

    assert commands.index("buffer G94") < commands.index("buffer G53 G0 Z-2")
    assert (
        commands.index("buffer G1 F500")
        < commands.index("buffer G1 Z-3.000")
        < commands.index("buffer G93")
        < commands.index("buffer G2 F0.125")
    )
    assert commands[-2] == "buffer G2 F0.125"
    assert "buffer G1 F0.125" not in commands


@pytest.mark.parametrize(
    ("lines", "expected"),
    (
        # Latest G94 section wins over an earlier one
        (
            ["G1 X0 F500\n", "G93\n", "G1 X1 A5 F0.5\n", "G94\n", "G1 X2 F300\n", "G93\n", "G1 X3 F0.5\n", "X4 F0.5\n"],
            "300",
        ),
        # F on a rapid is not a cutting feed
        (["G1 X0 F400\n", "G0 X1 F5000\n", "G93\n", "G1 X2 A5 F0.5\n", "X3 F0.5\n"], "400"),
        # F on the G93 line itself is inverse time
        (["G1 X0 F400\n", "G93 G1 X1 A5 F0.5\n", "X3 F0.5\n"], "400"),
        # A G94 line that sets F is part of the G94 section
        (["G93\n", "G1 X0 F0.5\n", "G94 G1 X1 F250\n", "G93 G1 X2 F0.5\n", "X3 F0.5\n"], "250"),
    ),
)
def test_inverse_time_plunge_uses_last_g94_cutting_feed(lines, expected):
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)

    commands = controller.playStartLineCommand("job.nc", len(lines), preview=True, lines=lines)

    # The plunge already ends in G1, and the next G93 move has to carry its own F
    assert commands[-4:-1] == [f"buffer G1 F{expected}", "buffer G1 Z-3.000", "buffer G93"]


@pytest.mark.parametrize(
    ("mode_line", "expected"),
    [("G93 G94\n", "G94"), ("G94 G93\n", "G93"), ("G094\n", "G94")],
)
def test_last_feed_mode_is_restored(mode_line, expected):
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (None, None, None, None)

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=[mode_line, "G1 F10\n", "X1\n"])

    assert f"buffer {expected}" in commands


def test_fractional_feed_is_not_rounded_to_zero():
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: (1.0, 2.0, -3.0, None)

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=["G1 X0 F0.000001\n", "X1\n"])

    assert "buffer G1 F0.000001" in commands
    assert "buffer G94" in commands
