"""The clock badge's layout, which only composition runs: it hands the badge values alone, as
``app.release_boot_modules`` unloads it once the app is composed."""

from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.shared.clock_badge import Geometry
from displays.shared.header import MONTH_NAMES, WEEKDAY_NAMES
from displays.shared.header_boot import WIDEST_MDAY_TEXT, WIDEST_TIME_TEXT, widest_name
from displays.shared.typography import DESCENDER_ROWS, LARGE_TEXT_SCALE, MARGIN_PX, SMALL_TEXT_SCALE

# Black space between the smallest disc that holds every badge line and the ring.
_PADDING_PX = const(5)
# The badge is a 2-px DARK_GRAY ring with a 2-px black border outside it.
_RING_PX = const(2)
_BORDER_PX = const(2)


def build_geometry(pico_graphics: PicoGraphics, font: str, font_height: int, ui_scale: int) -> Geometry:
    """Return the badge at the panel centre: the weekday and date in small text above and below the time in large
    text, ``MARGIN_PX`` apart in ink, inside the ring."""
    geom = Geometry()
    geom.pico_graphics = pico_graphics
    width, height = pico_graphics.get_bounds()
    x_center = width // 2
    y_center = height // 2
    geom.x_center = x_center
    geom.y_center = y_center
    geom.ring_width = _RING_PX * ui_scale
    geom.border_width = _BORDER_PX * ui_scale

    label_scale = SMALL_TEXT_SCALE * ui_scale
    time_scale = LARGE_TEXT_SCALE * ui_scale
    margin = MARGIN_PX * ui_scale
    ink_rows = font_height - DESCENDER_ROWS
    label_ink_height = ink_rows * label_scale
    time_height = ink_rows * time_scale
    pico_graphics.set_font(font)
    weekday_width = pico_graphics.measure_text(
        widest_name(pico_graphics, WEEKDAY_NAMES, label_scale), scale=label_scale
    )
    date_width = pico_graphics.measure_text(
        WIDEST_MDAY_TEXT + " " + widest_name(pico_graphics, MONTH_NAMES, label_scale), scale=label_scale
    )
    time_width = pico_graphics.measure_text(WIDEST_TIME_TEXT, scale=time_scale)

    # Centres the lines' ink plus the date's descenders.
    block_height = 2 * label_ink_height + time_height + 2 * margin + DESCENDER_ROWS * label_scale
    weekday_y = y_center - block_height // 2
    time_y = weekday_y + label_ink_height + margin
    date_y = time_y + time_height + margin
    # Each line's text is centred in the rectangle its widest text needs; only the date descends.
    geom.cell_rects = (
        (x_center - weekday_width // 2, weekday_y, weekday_width, label_ink_height),
        (x_center - time_width // 2, time_y, time_width, time_height),
        (x_center - date_width // 2, date_y, date_width, font_height * label_scale),
    )
    geom.cell_scales = (label_scale, time_scale, label_scale)

    # The smallest circle() holding every rectangle plus a 1-px margin, so erasing one never touches the ring.
    # PicoGraphics' circle(r) fills exactly the pixels with dx * dx + dy * dy < r * (r + 1), for any r >= 1.
    reach_sq = 0
    for x, y, w, h in geom.cell_rects:
        dx = max(x_center - x + 1, x + w - x_center)
        dy = max(y_center - y + 1, y + h - y_center)
        reach_sq = max(reach_sq, dx * dx + dy * dy)
    inner_r = 0
    while inner_r * (inner_r + 1) <= reach_sq:
        inner_r += 1
    geom.radius = inner_r + _PADDING_PX * ui_scale + geom.ring_width + geom.border_width
    return geom
