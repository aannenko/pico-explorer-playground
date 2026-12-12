"""The Sensors view's layout, which only composition runs: it hands the view values and runtime objects alone, as
``app.release_boot_modules`` unloads it once the app is composed."""

from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays import sensors
from displays.shared import clock_badge, icons_p4
from displays.shared.typography import DESCENDER_ROWS, LARGE_TEXT_SCALE, MARGIN_PX, SMALL_TEXT_SCALE

_HISTORY_MS = const(24 * 3600 * 1000)
_GUTTER_PX = const(3)
_ICON_ROW_PX = const(28)
# Its width is the budget every value string must fit: 63 px at bitmap8 scale 3.
# "-99.9", the widest sensors._format_value emits, also measures 63; its integer limits "9999"
# and "-999" measure 57 and 54.
_WIDEST_VALUE_TEXT = "-88.8"


def build_layout(
    pico_graphics: PicoGraphics,
    font: str,
    font_height: int,
    ui_scale: int,
    tick_period_ms: int,
    badge: clock_badge.Geometry,
) -> tuple[sensors.Geometry, tuple[sensors.QuadrantLayout, ...]]:
    """Return the Sensors view's geometry, and its quadrants' layouts in ``sensors.METRICS`` order.

    The panel splits into four quadrants around ``badge``.  From the gutter outward a quadrant stacks its band icon
    and unit, its value, its range and its graph; a right-hand quadrant aligns them to the panel's right edge.  Raises
    ``RuntimeError`` if a graph or icon cannot fit, or a quadrant's elements overlap each other or the badge, or
    leave the quadrant.
    """
    layout = _Layout(pico_graphics, font, font_height, ui_scale, tick_period_ms, badge)
    return layout.geom, tuple(layout.place_quadrant(i) for i in range(len(sensors.METRICS)))


def _split(size: int, gutter: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """Return the ``(start, length)`` spans either side of the central gutter; the first takes the odd pixel."""
    first = (size - gutter + 1) // 2
    return ((0, first), (first + gutter, size - first - gutter))


def _place(start: int, length: int, from_end: bool, offset: int, size: int) -> int:
    """Return where a ``size``-px element starts that lies ``offset`` px in from its span's start, or end."""
    if from_end:
        return start + length - offset - size
    return start + offset


class _Layout:
    """The Sensors view's ``geom``, the spans, sizes and offsets its quadrants are placed by, and the ``badge`` they
    keep clear of."""

    def __init__(
        self,
        pico_graphics: PicoGraphics,
        font: str,
        font_height: int,
        ui_scale: int,
        tick_period_ms: int,
        badge: clock_badge.Geometry,
    ) -> None:
        geom = sensors.Geometry()
        self.geom = geom
        self.badge = badge
        geom.pico_graphics = pico_graphics
        geom.font = font
        value_text_scale = LARGE_TEXT_SCALE * ui_scale
        label_text_scale = SMALL_TEXT_SCALE * ui_scale
        geom.value_text_scale = value_text_scale
        geom.label_text_scale = label_text_scale
        width, height = pico_graphics.get_bounds()
        pico_graphics.set_font(font)
        self.col_spans = _split(width, _GUTTER_PX * ui_scale)
        self.row_spans = _split(height, _GUTTER_PX * ui_scale)
        self.margin = MARGIN_PX * ui_scale
        geom.column_width = ui_scale
        geom.line_thickness = ui_scale

        ink_rows = font_height - DESCENDER_ROWS
        self.value_width = pico_graphics.measure_text(_WIDEST_VALUE_TEXT, scale=value_text_scale)
        self.value_height = ink_rows * value_text_scale
        self.range_width = max(
            pico_graphics.measure_text(
                _WIDEST_VALUE_TEXT + sensors.RANGE_SEPARATOR + _WIDEST_VALUE_TEXT,
                scale=label_text_scale,
            ),
            pico_graphics.measure_text(sensors.WARMING_TEXT, scale=label_text_scale),
        )
        self.label_ink_height = ink_rows * label_text_scale
        # The whole cell, since "warming..." descends.
        self.range_height = font_height * label_text_scale
        self.icon_row_height = _ICON_ROW_PX * ui_scale
        geom.icon_scale = self.icon_row_height // max(
            icons_p4.icon_height(metric[1][0]) for metric in sensors.METRICS
        )
        if geom.icon_scale < 1:
            raise RuntimeError("sensors geometry: band icon taller than its row")

        # Offsets from a quadrant's gutter edge; the margins are measured to ink.  The graph takes the height left over.
        self.value_offset = self.icon_row_height + 2 * self.margin
        self.range_offset = self.value_offset + self.value_height + self.margin
        self.graph_offset = self.range_offset + self.label_ink_height + self.margin
        geom.graph_height = min(self.row_spans[0][1], self.row_spans[1][1]) - self.graph_offset
        narrowest = min(self.col_spans[0][1], self.col_spans[1][1]) // geom.column_width
        if geom.graph_height < geom.line_thickness or narrowest < 1:
            raise RuntimeError("sensors geometry: no room for graph (font/scale too large)")

        geom.graph_columns = max(self.col_spans[0][1], self.col_spans[1][1]) // geom.column_width
        geom.ticks_per_commit = -(-_HISTORY_MS // (tick_period_ms * narrowest))

    def place_quadrant(self, metric_index: int) -> sensors.QuadrantLayout:
        """Return the layout of the quadrant that shows ``sensors.METRICS[metric_index]``.

        Raises ``RuntimeError`` if its elements overlap each other or the badge, or leave the quadrant.
        """
        geom = self.geom
        unit, icons = sensors.METRICS[metric_index][:2]
        col = metric_index & 1
        row = metric_index >> 1
        x, width = self.col_spans[col]
        y, height = self.row_spans[row]
        right = col == 1
        # Offsets run from the gutter, which is a top quadrant's bottom edge.
        top = row == 0
        margin = self.margin
        value_rect = (
            _place(x, width, right, margin, self.value_width),
            _place(y, height, top, self.value_offset, self.value_height),
            self.value_width,
            self.value_height,
        )
        range_rect = (
            _place(x, width, right, margin, self.range_width),
            _place(y, height, top, self.range_offset, self.label_ink_height),
            self.range_width,
            self.range_height,
        )
        icon_width = icons_p4.icon_width(icons[0]) * geom.icon_scale
        icon_height = icons_p4.icon_height(icons[0]) * geom.icon_scale
        unit_width = icons_p4.icon_width(unit) * geom.label_text_scale
        unit_height = icons_p4.icon_height(unit) * geom.label_text_scale
        icon_x = _place(x, width, right, margin, icon_width)
        icon_y = _place(y, height, top, margin + (self.icon_row_height - icon_height) // 2, icon_height)
        unit_x = _place(x, width, right, 2 * margin + icon_width, unit_width)
        unit_y = icon_y + (icon_height - unit_height) // 2
        graph_y = _place(y, height, top, self.graph_offset, geom.graph_height)
        _check_layout(
            (
                value_rect,
                range_rect,
                (icon_x, icon_y, icon_width, icon_height),
                (unit_x, unit_y, unit_width, unit_height),
                (x, graph_y, width, geom.graph_height),
            ),
            (x, y, width, height),
            self.badge,
        )

        layout = sensors.QuadrantLayout()
        layout.x = x
        layout.y = y
        layout.width = width
        layout.height = height
        layout.align_right = right
        layout.value_rect = value_rect
        layout.range_rect = range_rect
        layout.icon_x = icon_x
        layout.icon_y = icon_y
        layout.icon_width = icon_width
        layout.icon_height = icon_height
        layout.unit_x = unit_x
        layout.unit_y = unit_y
        layout.graph_y = graph_y
        return layout


def _check_layout(
    rects: tuple[tuple[int, int, int, int], ...], bounds: tuple[int, int, int, int], badge: clock_badge.Geometry
) -> None:
    """Raise ``RuntimeError`` unless ``rects`` lie inside ``bounds``, clear of ``badge`` and of each other.

    Rectangles are ``(x, y, width, height)``.  Each is erased and redrawn on its own, so an overlap would
    corrupt its neighbour.
    """
    x0, y0, width, height = bounds
    # PicoGraphics' circle() reaches up to half a pixel past its radius.
    clear_r = badge.radius + 1
    for i in range(len(rects)):
        x, y, w, h = rects[i]
        dx = max(x - badge.x_center, badge.x_center - (x + w - 1), 0)
        dy = max(y - badge.y_center, badge.y_center - (y + h - 1), 0)
        fits = (
            x0 <= x
            and x + w <= x0 + width
            and y0 <= y
            and y + h <= y0 + height
            and dx * dx + dy * dy > clear_r * clear_r
        )
        for j in range(i):
            other_x, other_y, other_w, other_h = rects[j]
            if x < other_x + other_w and other_x < x + w and y < other_y + other_h and other_y < y + h:
                fits = False
        if not fits:
            raise RuntimeError(
                "sensors geometry: a quadrant's elements overlap or leave it (font/scale too large)"
            )
