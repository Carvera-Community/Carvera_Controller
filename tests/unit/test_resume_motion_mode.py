"""Tests for resume-at-line modal arc recovery."""

import pytest

from carveracontroller.Controller import Controller


def _controller_at(position):
    controller = Controller.__new__(Controller)
    controller._get_line_position_from_gcode_viewer = lambda _line: position
    return controller


def test_modal_g2_is_restored_after_positioning_moves():
    controller = _controller_at((10.0, 0.0, -1.0, None))
    lines = [
        "G17\n",
        "G1 Z-1 F200\n",
        "G2 X10 Y0 I5 J0\n",
        "X20 Y0 I5 J0\n",
        "X10 Y0 I-5 J0\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 4, preview=True, lines=lines)

    assert commands[-2] == "buffer G2"
    assert "buffer G17" in commands
    assert commands.index("buffer G1 F200") < commands.index("buffer G1 Z-1.000") < commands.index("buffer G2")


def test_modal_g3_uses_last_plane():
    controller = _controller_at((10.0, 0.0, 0.0, None))
    lines = [
        "G17\n",
        "G18\n",
        "G1 X0 F100\n",
        "G3 X10 Z0 I5 K0\n",
        "X0 Z0 I-5 K0\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 5, preview=True, lines=lines)

    assert "buffer G18" in commands
    assert "buffer G17" not in commands
    assert commands[-2] == "buffer G3"


def test_g2_word_on_the_resume_line_is_left_to_that_line():
    controller = _controller_at((0.0, 0.0, -1.0, None))
    lines = [
        "G1 Z-1 F200\n",
        "G2 X10 Y0 I5 J0\n",
        "X20 Y0 I5 J0\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=lines)

    assert "buffer G2" not in commands
    assert "buffer G3" not in commands


def test_later_g0_cancels_arc_mode():
    controller = _controller_at((0.0, 0.0, -1.0, None))
    lines = [
        "G2 X10 Y0 I5 J0 F100\n",
        "G0 X0 Y0\n",
        "X5\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert "buffer G2" not in commands
    assert commands[-2] == "buffer G0"


def test_standalone_feed_changes_motion_mode_to_g1():
    controller = _controller_at((0.0, 0.0, -1.0, None))
    lines = ["G2 X10 Y0 I5 J0 F100\n", "F200\n", "X5\n"]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert "buffer G2" not in commands
    assert commands[-3:-1] == ["buffer G1 F200", "buffer G1 Z-1.000"]


def test_modal_g1_is_restored_after_rapid_positioning():
    controller = _controller_at((1.0, 2.0, None, None))
    lines = ["G1 X0\n", "X1 Y2\n", "X3\n"]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert commands.index("buffer G0 X1.000 Y2.000") < len(commands) - 2
    assert commands[-2] == "buffer G1"
    assert "feed" in controller.resume_playback_warnings(commands)


def test_inverse_time_g1_recovery_includes_feed():
    controller = _controller_at((1.0, 2.0, None, None))
    lines = ["G93\n", "G1 X1 Y2 F0.5\n", "X3 F0.25\n"]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert commands[-2] == "buffer G1 F0.5"


def test_inverse_time_g0_recovery_has_no_feed():
    controller = _controller_at((1.0, 2.0, None, None))
    lines = ["G93\n", "G1 X0 F0.5\n", "G0 X1 Y2\n", "X3\n"]

    commands = controller.playStartLineCommand("job.nc", 4, preview=True, lines=lines)

    assert commands[-2] == "buffer G0"


def test_missing_feed_blocks_inverse_time_linear_recovery():
    controller = _controller_at((1.0, 2.0, None, None))
    lines = ["G93\n", "G1 X1 Y2\n", "X3 F1\n"]

    with pytest.raises(ValueError, match="no valid feed rate"):
        controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)


def test_last_motion_word_on_a_shared_line_wins():
    controller = _controller_at((1.0, 0.0, 0.0, None))
    lines = [
        "G1 X0 F100\n",
        "G1 X1 G3 X2 Y0 I1 J0\n",
        "X3 Y0 I1 J0\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert commands[-2] == "buffer G3"


def test_g20_is_not_treated_as_g2():
    controller = _controller_at((1.0, 0.0, 0.0, None))
    lines = [
        "G20\n",
        "G1 X0 F100\n",
        "X1\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert "buffer G20" in commands
    assert "buffer G2" not in commands
    assert commands[-2] == "buffer G1 Z0.000"


def test_missing_feed_still_restores_modal_arc_with_a_warning():
    controller = _controller_at((10.0, 0.0, 0.0, None))
    lines = [
        "G2 X10 Y0 I5 J0\n",
        "X0 Y0 I-5 J0 F100\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=lines)

    assert commands[-2] == "buffer G2"
    assert "feed" in controller.resume_playback_warnings(commands)


def test_missing_feed_blocks_inverse_time_arc_recovery():
    controller = _controller_at((10.0, 0.0, None, None))
    lines = [
        "G93\n",
        "G2 X10 Y0 I5 J0\n",
        "X0 Y0 I-5 J0 F1\n",
    ]

    with pytest.raises(ValueError, match="no valid feed rate"):
        controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)


@pytest.mark.parametrize(
    ("word", "expected"),
    (
        ("G02", "buffer G2"),
        ("G03", "buffer G3"),
    ),
)
def test_zero_padded_arc_words_restore_canonical_mode(word, expected):
    controller = _controller_at((10.0, 0.0, 0.0, None))
    lines = [
        f"{word} X10 Y0 I5 J0 F100\n",
        "X0 Y0 I-5 J0\n",
    ]

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=lines)

    assert commands[-2] == expected


@pytest.mark.parametrize(
    ("position", "lines"),
    (
        # Rapid positioning ends in G0
        ((1.0, 2.0, None, None), ["G0 X1 Y2\n", "X3\n"]),
        # Restoring the feed ends in G1, even without a Z move
        ((1.0, 2.0, None, None), ["G1 X1 Y2 F100\n", "X3\n"]),
        # Restoring Z ends in G1, even without a feed
        ((1.0, 2.0, -3.0, None), ["G1 X1 Y2\n", "X3\n"]),
    ),
)
def test_motion_mode_is_not_repeated_when_positioning_already_set_it(position, lines):
    controller = _controller_at(position)

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=lines)

    assert not {"buffer G0", "buffer G1"} & set(commands)


@pytest.mark.parametrize(
    ("remaining", "restored"),
    (
        # The next move sets its own mode
        (["G3 X0 Y0 I-5 J0\n"], False),
        (["G01 X0\n"], False),
        (["G90 G1 X0\n"], False),
        (["G53 G0 Z-2\n"], False),
        (["F200\n", "X0\n"], False),
        (["; X1\n", "\n", "(X1)\n", "M8\n", "S1000 M3\n", "G0 X0\n", "X1\n"], False),
        # No move left to play
        (["M5\n", "M30\n"], False),
        # The next move relies on the active mode
        (["X0 Y0 I-5 J0\n", "G1 X1\n"], True),
        (["; G1 X1\n", "M8\n", "X0 Y0 I-5 J0\n"], True),
        (["X0Y0I-5J0G1F425\n"], True),
        (["G17 X0 Y0 I-5 J0\n"], True),
        (["G53 X0 Y0\n"], True),
        # The next line played is not necessarily the next one in the file
        (["O100 endwhile\n", "G1 X1\n"], True),
        (["M98 P1000\n", "G1 X1\n"], True),
    ),
)
def test_motion_mode_is_only_restored_when_the_next_move_relies_on_it(remaining, restored):
    controller = _controller_at((10.0, 0.0, -1.0, None))
    lines = ["G2 X10 Y0 I5 J0 F100\n", *remaining]

    commands = controller.playStartLineCommand("job.nc", 2, preview=True, lines=lines)

    assert ("buffer G2" in commands) is restored


def test_missing_feed_does_not_block_inverse_time_recovery_when_the_next_move_sets_its_mode():
    controller = _controller_at((1.0, 2.0, None, None))
    lines = ["G93\n", "G1 X1 Y2\n", "G1 X3 F1\n"]

    commands = controller.playStartLineCommand("job.nc", 3, preview=True, lines=lines)

    assert commands[-2] == "buffer G93"
