"""The Countdown view's layout, which only composition runs: it hands the view values and runtime objects alone, as
``app.release_boot_modules`` unloads it once the app is composed."""

import math

from array import array
from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.base import ALIGN_LEFT, ALIGN_RIGHT
from displays.countdown import DONE_TEXT, DURATIONS_SEC, LABELS, PAUSED_TEXT, RING_SEGMENTS, Geometry
from displays.shared import clock_badge
from displays.shared.typography import INK_ROWS, LARGE_TEXT_SCALE, MARGIN_PX, text_rect

_RING_PX = const(24)
# How far the clearing polygons reach past the ring's outer edge, in panel pixels at any scale: circle() fills up to
# half a pixel past its radius, and a polygon's edges are chords.
_RING_OVERDRAW_PX = const(2)
_SEC_PER_HOUR = const(3600)


def build_geometry(pico_graphics: PicoGraphics, ui_scale: int, badge: clock_badge.Geometry) -> Geometry:
    """Return the ring around ``badge``, its inner edge on the badge's, and the corner text cells, ``MARGIN_PX`` in
    from the panel's edges.

    Raises ``RuntimeError`` unless the ring lies inside the panel, and the cells inside it, apart and at least
    ``MARGIN_PX`` clear of the ring, and every vertex coordinate fits 16 bits.
    """
    geom = Geometry()
    geom.pico_graphics = pico_graphics
    width, height = pico_graphics.get_bounds()
    x_center = badge.x_center
    y_center = badge.y_center
    geom.x_center = x_center
    geom.y_center = y_center
    inner_r = badge.radius
    geom.outer_r = inner_r + _RING_PX * ui_scale
    outer_poly_r = geom.outer_r + _RING_OVERDRAW_PX
    # Whole on the panel, which also keeps every vertex positive: MicroPython's arrays silently wrap a negative one.
    if min(x_center, y_center) < outer_poly_r or x_center + outer_poly_r >= width or y_center + outer_poly_r >= height:
        raise RuntimeError("countdown geometry: ring larger than the panel")

    text_scale = LARGE_TEXT_SCALE * ui_scale
    geom.text_scale = text_scale
    margin = MARGIN_PX * ui_scale
    # Elapsed and remaining time never pass the longest preset, whose hours _format_hms pads to two digits.
    hms = "#" * max(2, len(str(max(DURATIONS_SEC) // _SEC_PER_HOUR))) + ":##:##"
    # The bottom cells' ink ends a margin above the panel's edge, as the margins are measured to ink.
    bottom_y = height - margin - INK_ROWS * text_scale
    right = width - margin
    geom.label_rect = text_rect(pico_graphics, LABELS, text_scale, margin, margin, ALIGN_LEFT)
    geom.status_rect = text_rect(pico_graphics, (PAUSED_TEXT, DONE_TEXT), text_scale, right, margin, ALIGN_RIGHT)
    geom.elapsed_rect = text_rect(pico_graphics, (hms,), text_scale, margin, bottom_y, ALIGN_LEFT)
    geom.remaining_rect = text_rect(pico_graphics, ("-" + hms,), text_scale, right, bottom_y, ALIGN_RIGHT)
    _check_cells(
        (geom.label_rect, geom.status_rect, geom.elapsed_rect, geom.remaining_rect),
        width,
        height,
        x_center,
        y_center,
        outer_poly_r + margin,
    )

    coordinate_bound = max(x_center, y_center) + outer_poly_r
    if coordinate_bound > 65535:
        raise RuntimeError("countdown geometry: vertices exceed 16-bit coordinates")
    if coordinate_bound <= 255:
        typecode = "B"
        coordinate_bytes = 1
    else:
        typecode = "H"
        coordinate_bytes = 2
    zeros = bytes(RING_SEGMENTS * coordinate_bytes)
    geom.x_outer_vertices = array(typecode, zeros)
    geom.y_outer_vertices = array(typecode, zeros)
    geom.x_inner_vertices = array(typecode, zeros)
    geom.y_inner_vertices = array(typecode, zeros)
    # Not a const: the device compiler rejects a const built from an imported name.
    segment_angle_deg = 360 // RING_SEGMENTS
    for i in range(RING_SEGMENTS):
        angle = math.radians(segment_angle_deg * i - 90)
        cos = math.cos(angle)
        sin = math.sin(angle)
        # Rounded, with the inner vertices on the badge's edge: truncating them leaves ring pixels behind and can eat
        # into the badge's ring, as pulling the inner ones a pixel in does.
        geom.x_outer_vertices[i] = round(x_center + outer_poly_r * cos)
        geom.y_outer_vertices[i] = round(y_center + outer_poly_r * sin)
        geom.x_inner_vertices[i] = round(x_center + inner_r * cos)
        geom.y_inner_vertices[i] = round(y_center + inner_r * sin)
    return geom


def _check_cells(
    rects: tuple[tuple[int, int, int, int], ...],
    width: int,
    height: int,
    x_center: int,
    y_center: int,
    clear_r: int,
) -> None:
    """Raise ``RuntimeError`` unless ``rects``, as ``(x, y, width, height)``, lie inside the panel, apart and at least
    ``clear_r`` from the centre."""
    for i in range(len(rects)):
        x, y, w, h = rects[i]
        dx = max(x - x_center, x_center - (x + w - 1), 0)
        dy = max(y - y_center, y_center - (y + h - 1), 0)
        fits = 0 <= x and x + w <= width and 0 <= y and y + h <= height and dx * dx + dy * dy >= clear_r * clear_r
        for j in range(i):
            other_x, other_y, other_w, other_h = rects[j]
            if x < other_x + other_w and other_x < x + w and y < other_y + other_h and other_y < y + h:
                fits = False
        if not fits:
            raise RuntimeError("countdown geometry: corner texts overlap the ring or each other")
