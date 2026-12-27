"""Work Origin lists the WCS a file uses."""

from carveracontroller.ui.config_run.CoordPopup import wcs_legend_items


def test_legend_lists_program_wcs_in_order_and_marks_the_start():
    items = wcs_legend_items(
        [("G55", [0, 1, 0, 1]), ("G54", [2, 3, 2, 3])],
        "G55",
        set(),
        False,
    )
    assert items == [("G55", True, False), ("G54", False, False)]


def test_legend_keeps_the_start_wcs_when_the_file_has_not_moved_yet():
    items = wcs_legend_items([], "G54", set(), False)
    assert items == [("G54", True, False)]


def test_legend_marks_wcs_whose_origin_the_job_still_sets():
    items = wcs_legend_items(
        [("G58", None), ("G54", [10, 10, 10, 10])],
        "G58",
        {"G54"},
        False,
    )
    assert items == [("G58", True, False), ("G54", False, True)]


def test_rotary_jobs_list_only_the_start_wcs():
    items = wcs_legend_items([("G54", None), ("G55", [0, 1, 0, 1])], "G54", set(), True)
    assert items == [("G54", True, False)]
