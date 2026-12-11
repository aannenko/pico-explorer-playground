"""The Countdown view's layout, which only composition runs: it hands the view values and runtime objects alone, as
``app.release_boot_modules`` unloads it once the app is composed."""

import math

from array import array
from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.countdown import RING_SEGMENTS, Geometry
from displays.shared.typography import LARGE_TEXT_SCALE

_RING_THICKNESS_DIVISOR = const(30)
_RING_OUTER_MARGIN_PX = const(2)

# Width budgets of the lines above and below the centre for bitmap8: '0' is a widest digit and every preset has two
# printed hour digits.
SIDE_TEXTS = ("-00:00:00", "Paused", "Done!")


def build_geometry(
    pico_graphics: PicoGraphics,
    font: str,
    font_height: int,
    ui_scale: int,
    center_texts: tuple[str, ...],
    side_texts: tuple[str, ...],
) -> Geometry:
    """Return the ring and the three large-text boxes inside it.

    Raises ``RuntimeError`` unless each box fits its supplied single-line texts.
    """
    geom = Geometry()
    geom.pico_graphics = pico_graphics

    width, height = pico_graphics.get_bounds()
    geom.width = width
    geom.x_center = width // 2 + width % 2
    geom.y_center = height // 2 + height % 2

    ring_thickness = min(width, height) // _RING_THICKNESS_DIVISOR
    geom.outer_circle_r = min(geom.x_center, geom.y_center) - _RING_OUTER_MARGIN_PX * ui_scale
    geom.inner_circle_r = geom.outer_circle_r - ring_thickness
    outer_poly_r = geom.outer_circle_r + 2
    inner_poly_r = geom.inner_circle_r - 1

    geom.font = font
    text_scale = LARGE_TEXT_SCALE * ui_scale
    geom.text_scale = text_scale
    geom.text_height = font_height * text_scale
    line_spacing = geom.text_height // 2
    side_offset = geom.text_height // 2 + 2 * geom.text_height
    if geom.inner_circle_r <= side_offset or ring_thickness < 1:
        raise RuntimeError("ring geometry: no room for three lines")
    geom.max_text_center_width = int(math.sqrt(geom.inner_circle_r**2 - (geom.text_height // 2) ** 2)) * 2
    geom.max_text_above_center_width = int(math.sqrt(geom.inner_circle_r**2 - side_offset**2)) * 2
    pico_graphics.set_font(font)
    for texts, box_width in (
        (center_texts, geom.max_text_center_width), (side_texts, geom.max_text_above_center_width)
    ):
        if any(pico_graphics.measure_text(text, scale=text_scale) > box_width for text in texts):
            raise RuntimeError("ring geometry: text wider than its erase box")
    geom.text_center_rect_x = (width - geom.max_text_center_width) // 2
    geom.text_center_y = (height - geom.text_height) // 2
    geom.text_above_center_rect_x = (width - geom.max_text_above_center_width) // 2
    geom.text_above_center_y = geom.text_center_y - geom.text_height - line_spacing
    geom.text_below_center_y = geom.text_center_y + geom.text_height + line_spacing

    coordinate_bound = max(geom.x_center, geom.y_center) + outer_poly_r
    if coordinate_bound > 65535:
        raise RuntimeError("ring geometry: vertices exceed 16-bit coordinates")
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

    x_center = geom.x_center
    y_center = geom.y_center
    # Not a const: the device compiler rejects a const built from an imported name.
    segment_angle_deg = 360 // RING_SEGMENTS
    for i in range(RING_SEGMENTS):
        angle = math.radians(segment_angle_deg * i - 90)
        cos = math.cos(angle)
        sin = math.sin(angle)

        geom.x_outer_vertices[i] = int(x_center + outer_poly_r * cos)
        geom.y_outer_vertices[i] = int(y_center + outer_poly_r * sin)
        geom.x_inner_vertices[i] = int(x_center + inner_poly_r * cos)
        geom.y_inner_vertices[i] = int(y_center + inner_poly_r * sin)
    return geom
