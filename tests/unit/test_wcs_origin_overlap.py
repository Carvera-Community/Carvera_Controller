"""Overlapping WCS origin markers cycle which one is drawn on top."""

from carveracontroller.main import origin_dot_draw_order, origin_dots_overlap, overlapping_origin_groups


def _dot(name, x, y, radius=6):
    return {"name": name, "x": x, "y": y, "radius": radius}


def test_origin_dots_overlap_when_circles_touch_or_share_area():
    assert origin_dots_overlap(_dot("G54", 0, 0), _dot("G55", 10, 0))
    assert origin_dots_overlap(_dot("G54", 0, 0), _dot("G55", 12, 0))
    assert not origin_dots_overlap(_dot("G54", 0, 0), _dot("G55", 13, 0))


def test_overlap_groups_join_markers_that_overlap_through_a_neighbour():
    dots = [_dot("G54", 0, 0), _dot("G55", 10, 0), _dot("G56", 20, 0), _dot("G57", 80, 0)]
    assert overlapping_origin_groups(dots) == [[0, 1, 2]]


def test_draw_order_cycles_the_top_dot_in_an_overlapping_group():
    dots = [_dot("G54", 0, 0), _dot("G55", 4, 0), _dot("G56", 80, 0)]
    assert [dot["name"] for dot in origin_dot_draw_order(dots, 0)] == ["G56", "G55", "G54"]
    assert [dot["name"] for dot in origin_dot_draw_order(dots, 1)] == ["G56", "G54", "G55"]
    assert [dot["name"] for dot in origin_dot_draw_order(dots, 2)] == ["G56", "G55", "G54"]
