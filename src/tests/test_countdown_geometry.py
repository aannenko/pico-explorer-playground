from __future__ import annotations

import math
from array import array

import pytest

import displays.countdown_boot as countdown_boot
from _fakes import FakePicoGraphics as FakeDisplay
from displays import countdown
from displays.countdown import RING_SEGMENTS
from displays.countdown_boot import build_geometry


def test_geometry_sets_expected_dimensions_and_ring_values() -> None:
    display = FakeDisplay(240, 240)
    g = build_geometry(display, "bitmap8", 8, 1, ("2 hours",), ("Paused",))

    assert g.width == 240
    assert g.x_center == 120
    assert g.y_center == 120

    assert g.outer_circle_r == min(g.x_center, g.y_center) - countdown_boot._RING_OUTER_MARGIN_PX
    assert g.inner_circle_r == g.outer_circle_r - 8  # min(240,240)//30


def test_geometry_sets_exactly_its_declared_fields() -> None:
    g = build_geometry(FakeDisplay(240, 240), "bitmap8", 8, 1, ("2 hours",), ("Paused",))

    assert vars(g).keys() == countdown.Geometry.__annotations__.keys()


def test_geometry_center_rounds_up_for_odd_dimensions() -> None:
    display = FakeDisplay(241, 239)
    g = build_geometry(display, "bitmap8", 8, 1, ("2 hours",), ("Paused",))

    assert g.x_center == 121
    assert g.y_center == 120


def test_geometry_text_rects_are_even_and_centered() -> None:
    display = FakeDisplay(240, 240)
    g = build_geometry(display, "bitmap6", 6, 1, ("2 hours",), ("Paused",))

    assert g.text_scale == 3
    assert g.text_height == 6 * g.text_scale

    assert g.max_text_center_width % 2 == 0
    assert g.max_text_above_center_width % 2 == 0

    assert g.text_center_rect_x == (g.width - g.max_text_center_width) // 2
    assert g.text_above_center_rect_x == (g.width - g.max_text_above_center_width) // 2

    assert 0 <= g.max_text_center_width <= g.width
    assert 0 <= g.max_text_above_center_width <= g.width


def test_scaled_ring_keeps_its_margin_and_partial_erase_on_an_odd_wide_panel() -> None:
    panel = FakeDisplay(801, 480)
    geom = build_geometry(panel, "bitmap8", 8, 2, ("2 hours",), ("-00:00:00",))
    renderer = countdown.Renderer(geom, countdown.Colors(0, 9, 1, 2))
    renderer.reset()
    renderer.write_text(countdown.TEXT_BELOW_CENTER, "-00:00:00")
    renderer.clear_ring_segments(1)
    renderer.clear_text(countdown.TEXT_BELOW_CENTER)

    assert [args for op, args, _ in panel.calls if op == "circle"] == [(401, 240, 236), (401, 240, 220)]
    # Overdraw is physical +2/-1, not doubled; copied polygon keeps the original erase coordinates.
    assert [args[0] for op, args, _ in panel.calls if op == "polygon"] == [
        ((401, 2), (413, 2), (412, 21), (401, 21))
    ]
    x = (801 - panel.measure_text("-00:00:00", 6)) // 2
    assert ("text", ("-00:00:00", x, 288), {"scale": 6}) in panel.calls
    # Whole erase chord at dy=120: twice floor(sqrt(220**2-120**2)).
    assert ("rectangle", (216, 288, 368, 48), {}) in panel.calls


def test_ring_refuses_zero_chords_and_text_that_would_overrun_its_erase_box() -> None:
    def geometry(width, height, center, side):
        return build_geometry(FakeDisplay(width, height), "bitmap8", 8, 1, (center,), (side,))

    # At height 132 the inner radius equals the side-line offset. One more row gives "A" enough room.
    with pytest.raises(RuntimeError, match="ring geometry"):
        geometry(240, 132, "A", "A")
    assert geometry(240, 133, "A", "A").max_text_above_center_width == 22
    # The 195px side string would fit the *center* chord, but not its own 184px chord.
    geometry(240, 240, "W" * 12, "W" * 10)
    for center, side in (("W" * 13, "A"), ("A", "W" * 11)):
        with pytest.raises(RuntimeError, match="ring geometry"):
            geometry(240, 240, center, side)
    with pytest.raises(RuntimeError, match="ring geometry"):
        geometry(131072, 240, "A", "A")


@pytest.mark.parametrize(
    "width, height, coordinate_bound, typecode, item_bytes",
    [(240, 240, 240, "B", 1), (240, 270, 255, "B", 1), (270, 240, 255, "B", 1),
     (240, 272, 256, "H", 2), (272, 240, 256, "H", 2), (480, 320, 400, "H", 2)],
    ids=["default-panel", "tall-byte-limit", "wide-byte-limit", "tall-short-limit", "wide-short-limit", "wide-panel"],
)
def test_geometry_storage_boundary_and_binary_initializers_preserve_coordinates(
    monkeypatch, width: int, height: int, coordinate_bound: int, typecode: str, item_bytes: int
) -> None:
    initializers = []

    def make_array(code: str, initializer: bytes) -> array:
        initializers.append((code, initializer))
        return array(code, initializer)

    monkeypatch.setattr(countdown_boot, "array", make_array)

    geom = build_geometry(FakeDisplay(width, height), "bitmap8", 8, 1, ("2 hours",), ("Paused",))

    assert len(initializers) == 4
    for code, initializer in initializers:
        assert code == typecode
        assert isinstance(initializer, bytes)
        assert initializer == bytes(120 * item_bytes)

    x_center, y_center = (width + 1) // 2, (height + 1) // 2
    outer_r = min(x_center, y_center)
    inner_r = outer_r - 3 - min(width, height) // 30
    expected = [[], [], [], []]
    for index in range(120):
        angle = math.radians(index * 3 - 90)
        expected[0].append(int(x_center + outer_r * math.cos(angle)))
        expected[1].append(int(y_center + outer_r * math.sin(angle)))
        expected[2].append(int(x_center + inner_r * math.cos(angle)))
        expected[3].append(int(y_center + inner_r * math.sin(angle)))
    vertices = (geom.x_outer_vertices, geom.y_outer_vertices, geom.x_inner_vertices, geom.y_inner_vertices)
    for actual, old_coordinates in zip(vertices, expected):
        assert actual.typecode == typecode
        assert actual.itemsize == item_bytes
        assert len(actual) == RING_SEGMENTS == 120
        assert list(actual) == old_coordinates
    assert max(max(axis) for axis in vertices) == coordinate_bound
