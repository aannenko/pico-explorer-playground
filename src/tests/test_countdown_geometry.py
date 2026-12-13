from __future__ import annotations

from array import array

import pytest

import displays.countdown_boot as countdown_boot
from displays import countdown
from displays.countdown import RING_SEGMENTS
from displays.shared import clock_badge_boot

from _fakes import FakePicoGraphics, bitmap8_width


def _geometry(width: int = 240, height: int = 240, scale: int = 1) -> countdown.Geometry:
    panel = FakePicoGraphics(width, height)
    return countdown_boot.build_geometry(
        panel, scale, clock_badge_boot.build_geometry(panel, scale)
    )


def test_geometry_sets_exactly_its_declared_fields() -> None:
    assert vars(_geometry()).keys() == countdown.Geometry.__annotations__.keys()


@pytest.mark.parametrize("scale, size, outer_r", [(1, 240, 78), (2, 480, 155)])
def test_the_ring_wraps_the_badge_and_the_texts_sit_a_margin_in_from_the_corners(
    scale: int, size: int, outer_r: int
) -> None:
    geom = _geometry(size, size, scale)
    badge = clock_badge_boot.build_geometry(FakePicoGraphics(size, size), scale)
    margin = 8 * scale
    text_scale = 3 * scale
    # No corner text descends, so each cell is as tall as its ink, which ends a margin from the edge.
    cell_height = 7 * text_scale
    bottom_y = size - margin - 7 * text_scale

    assert (geom.x_center, geom.y_center, geom.text_scale) == (badge.x_center, badge.y_center, text_scale)
    assert geom.outer_r == badge.radius + 24 * scale == outer_r
    label_width = max(bitmap8_width(label, text_scale) for label in countdown.LABELS)
    status_width = bitmap8_width("Paused", text_scale)
    elapsed_width = bitmap8_width("00:00:00", text_scale)
    remaining_width = bitmap8_width("-00:00:00", text_scale)
    assert geom.label_rect == (margin, margin, label_width, cell_height)
    assert geom.status_rect == (size - margin - status_width, margin, status_width, cell_height)
    assert geom.elapsed_rect == (margin, bottom_y, elapsed_width, cell_height)
    assert geom.remaining_rect == (size - margin - remaining_width, bottom_y, remaining_width, cell_height)


def test_a_preset_past_99_hours_widens_the_time_cells_for_its_third_hour_digit(monkeypatch) -> None:
    hundred_hours_sec = 100 * 3600
    monkeypatch.setattr(countdown_boot, "DURATIONS_SEC", countdown.DURATIONS_SEC + (hundred_hours_sec,))

    geom = _geometry(480, 480)

    elapsed_text = countdown._format_hms(hundred_hours_sec, "")
    remaining_text = countdown._format_hms(hundred_hours_sec, "-")
    assert elapsed_text == "100:00:00"
    assert remaining_text == "-100:00:00"
    assert geom.elapsed_rect[2] >= bitmap8_width(elapsed_text, 3)
    assert geom.remaining_rect[2] >= bitmap8_width(remaining_text, 3)


@pytest.mark.parametrize(
    "width, height, error",
    [
        (240, 232, "corner texts overlap the ring"),
        (225, 240, "corner texts overlap the ring"),
        (400, 159, "ring larger than the panel"),
        (159, 400, "ring larger than the panel"),
    ],
    ids=["short", "narrow", "ring-taller", "ring-wider"],
)
def test_a_panel_too_small_for_the_ring_or_its_texts_is_refused(width: int, height: int, error: str) -> None:
    with pytest.raises(RuntimeError, match="countdown geometry: " + error):
        _geometry(width, height)


def test_the_smallest_panels_that_fit_keep_every_text_clear_of_the_ring() -> None:
    _geometry(240, 233)
    _geometry(226, 240)
    # Its centre on row 80, the ring's polygons just reach rows 0 and 160.
    _geometry(400, 161)


def test_vertex_coordinates_past_16_bits_are_refused() -> None:
    with pytest.raises(RuntimeError, match="16-bit"):
        _geometry(131072, 240)


@pytest.mark.parametrize(
    "width, height, typecode, item_bytes",
    [(350, 240, "B", 1), (240, 351, "B", 1), (352, 240, "H", 2), (240, 352, "H", 2)],
    ids=["wide-byte-limit", "tall-byte-limit", "wide-short-limit", "tall-short-limit"],
)
def test_vertices_take_a_byte_each_until_a_coordinate_passes_255(
    monkeypatch, width: int, height: int, typecode: str, item_bytes: int
) -> None:
    initializers = []

    def make_array(code: str, initializer: bytes) -> array:
        initializers.append((code, initializer))
        return array(code, initializer)

    monkeypatch.setattr(countdown_boot, "array", make_array)

    geom = _geometry(width, height)

    assert initializers == [(typecode, bytes(RING_SEGMENTS * item_bytes))] * 4
    vertices = (geom.x_outer_vertices, geom.y_outer_vertices, geom.x_inner_vertices, geom.y_inner_vertices)
    assert {(len(axis), axis.typecode) for axis in vertices} == {(RING_SEGMENTS, typecode)}
    # The rightmost and lowest outer vertices lie 80 px from the centre: the ring's 78 plus the polygons' overdraw.
    assert max(geom.x_outer_vertices) == geom.x_center + 80
    assert max(geom.y_outer_vertices) == geom.y_center + 80
