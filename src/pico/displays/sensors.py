import math
import time
from array import array

import micropython
from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.base import Display as _Display
from displays.palette import (
    BLACK,
    DARK_GRAY,
    GRAY,
    GREEN,
    GREEN_SHADE,
    ORANGE,
    ORANGE_SHADE,
    PINK,
    PINK_SHADE,
    SKY,
    SKY_SHADE,
    WHITE,
)
from displays.shared import _icons_data, icons_p4
from displays.shared.header import MONTH_NAMES, WEEKDAY_NAMES
from services.sample_history import MAX_SAMPLE, MISSING, SampleHistory


_GRAPH_PAD_PCT = const(8)
_TYPICAL_INDOOR_BAND_INDEX = const(1)
# A linear metric's history samples count fifths of its last displayed digit (0.02 °C, 0.2 hPa), finer than a
# graph's pixels.  Keep the count odd: then every display rounding boundary lies halfway between two samples, so a
# range end read back from them shows what its reading showed.  On a log scale, samples count 3500ths of a natural
# log, so a 16-bit sample reaches past 9999, the largest value shown; a range end's last digit may then differ from
# its reading's.
_SAMPLES_PER_DIGIT = const(5)
_LOG_UNITS = const(3500)

# _TextCell alignments: how many halves of the spare width go left of the text.
_ALIGN_LEFT = const(0)
_ALIGN_CENTER = const(1)
_ALIGN_RIGHT = const(2)

RANGE_SEPARATOR = ".."
_PLACEHOLDER_TEXT = "--"
WARMING_TEXT = "warming..."
# Weekday, time and date, top to bottom.
_BADGE_PENS = (GRAY, WHITE, GRAY)

# Per metric in ``PimoroniBME690.read()`` order, which also places the quadrants left to right, then top to
# bottom: (unit, band icons from low to high, decimals, field pen, graph fill pen, minimum graph span, log scale).
# A metric's band icons must share one size: its quadrant places and erases each one in the first one's box.
# On a log scale the span is a natural-log ratio: the gas graph spans at least a doubling.
METRICS = (
    (
        _icons_data.UNIT_CELSIUS,
        (
            _icons_data.ICON_THERMO_BLUE,
            _icons_data.ICON_THERMO_GREEN,
            _icons_data.ICON_THERMO_ORANGE,
            _icons_data.ICON_THERMO_RED,
        ),
        1,
        ORANGE,
        ORANGE_SHADE,
        4.0,
        False,
    ),
    (
        _icons_data.UNIT_MBAR,
        (
            _icons_data.ICON_GAUGE_MIN,
            _icons_data.ICON_GAUGE_LOW,
            _icons_data.ICON_GAUGE_HIGH,
            _icons_data.ICON_GAUGE_MAX,
        ),
        0,
        PINK,
        PINK_SHADE,
        10.0,
        False,
    ),
    (
        _icons_data.UNIT_PERCENT,
        (
            _icons_data.ICON_DROP_LOW,
            _icons_data.ICON_DROP_MED,
            _icons_data.ICON_DROP_HIGH,
            _icons_data.ICON_DROP_MAX,
        ),
        1,
        SKY,
        SKY_SHADE,
        20.0,
        False,
    ),
    (
        _icons_data.UNIT_KOHM,
        (
            _icons_data.ICON_MASK_RED,
            _icons_data.ICON_MASK_ORANGE,
            _icons_data.ICON_MASK_GREEN,
            _icons_data.ICON_MASK_BLUE,
        ),
        1,
        GREEN,
        GREEN_SHADE,
        math.log(2),
        True,
    ),
)
# The table holds the handles it needs, so drop the module: the release after boot then reclaims it.
del _icons_data


def _format_value(value: float, decimals: int) -> str:
    """Show ``decimals`` places while the rounded value is within (-100, 100), else
    the nearest integer, clamped to -999..9999.

    ``value`` must not be NaN.  ``decimals`` must be at most 1, or an
    in-range value can be wider than the value cell: ``PicoGraphics.text()``
    doesn't clip to it, so an overflow would overdraw its neighbours.
    """
    # Range-check the rounded value: -99.99 formats as "-100.0", which overflows.
    if decimals > 0 and -100 < round(value, decimals) < 100:
        return "{:.{}f}".format(value, decimals)
    # Clamped before rounding, which raises for an infinity.
    if value > 9999:
        return "9999"
    if value < -999:
        return "-999"
    return str(round(value))


def _band_index(value: float, edges: tuple[float, float, float]) -> int:
    """Return ``value``'s band, 0..3, as split by ``edges``; a value on an edge falls in the band above it."""
    if value < edges[0]:
        return 0
    if value < edges[1]:
        return 1
    if value < edges[2]:
        return 2
    return 3


def _graph_bounds(lo: int, hi: int, min_span: int) -> tuple[int, int]:
    """Return the plotted bounds for samples spanning ``lo``..``hi``.

    A span under ``min_span`` widens about its middle to ``min_span``, so a steady reading plots as a level
    line rather than magnified noise; then each end gains ``_GRAPH_PAD_PCT`` % of the span, rounded down.
    ``min_span`` must be positive.
    """
    span = hi - lo
    if span < min_span:
        lo -= (min_span - span) // 2
        span = min_span
    pad = span * _GRAPH_PAD_PCT // 100
    return lo - pad, lo + span + pad


def _graph_axis(lo: int, hi: int, min_span: int, height: int) -> tuple[int, int, int]:
    """Return the lower bound, span and sample shift for signed 32-bit plotting at ``height`` pixels."""
    lo, hi = _graph_bounds(lo, hi, min_span)
    shift = 0
    # The largest numerator is at most span * (height - 1) + span // 2, including rounding.
    limit = 0x7fffffff // height
    while hi - lo > limit:
        lo >>= 1
        hi >>= 1
        shift += 1
    return lo, hi - lo, shift


def _units(decimals: int, log_scale: bool) -> int:
    """Return how many sample steps make one unit of a metric shown with ``decimals`` places, or one natural log on a
    log scale."""
    if log_scale:
        return _LOG_UNITS
    return _SAMPLES_PER_DIGIT * 10**decimals


def _encode(value: float, decimals: int, log_scale: bool) -> int:
    """Return ``value``, a reading shown with ``decimals`` places, as a history sample: ``MISSING`` for NaN, and on a
    log scale for a non-positive value; a sample past ``-MAX_SAMPLE``..``MAX_SAMPLE`` clamps to it."""
    if log_scale:
        if not value > 0:
            return MISSING
        value = math.log(value)
    elif value != value:
        return MISSING
    # Clamped before rounding, which raises for an infinity.
    scaled = value * _units(decimals, log_scale)
    if scaled >= MAX_SAMPLE:
        return MAX_SAMPLE
    if scaled <= -MAX_SAMPLE:
        return -MAX_SAMPLE
    return round(scaled)


def _decode(sample: int, decimals: int, log_scale: bool) -> float:
    """Return the reading ``sample`` stands for, which ``_encode`` made with the same ``decimals`` and ``log_scale``;
    ``sample`` must not be ``MISSING``."""
    value = sample / _units(decimals, log_scale)
    if log_scale:
        return math.exp(value)
    return value


def encode_reading(reading: tuple[float, float, float, float, str]) -> tuple[int, int, int, int]:
    """Return ``reading``'s metrics as the samples ``Display`` plots from its ``SampleHistory``."""
    return tuple(_encode(reading[i], METRICS[i][2], METRICS[i][-1]) for i in range(len(METRICS)))


def _format_badge(local_epoch: int) -> tuple[str, str, str]:
    """Return the badge's weekday, time and date for ``local_epoch``, e.g. ``("Mon", "13:08", "2 Nov")``."""
    fields = time.gmtime(local_epoch)
    month, mday, hour, minute = fields[1:5]
    weekday_start = 3 * fields[6]
    month_start = 3 * (month - 1)
    return (
        WEEKDAY_NAMES[weekday_start:weekday_start + 3],
        f"{hour:02}:{minute:02}",
        str(mday) + " " + MONTH_NAMES[month_start:month_start + 3],
    )


class Geometry:
    """Pixel layout shared by the Sensors view's quadrants and badge, and the shape of their history, as
    ``sensors_boot.build_layout`` builds it.

    Each graph column shows one history sample in ``column_width`` px, under a graph line ``line_thickness`` px thick.
    ``graph_columns`` is the widest graph's count of columns, and ``ticks_per_commit`` makes the narrowest graph's
    whole columns stand for at least 24 h.
    """

    pico_graphics: PicoGraphics
    font: str
    value_text_scale: int
    label_text_scale: int
    icon_scale: int
    column_width: int
    line_thickness: int
    graph_height: int
    graph_columns: int
    ticks_per_commit: int
    x_center: int
    y_center: int
    badge_r: int
    badge_ring_width: int
    badge_border_width: int
    # The weekday's, time's and date's text cells, as (x, y, width, height), and their text scales.
    badge_rects: tuple[tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int]]
    badge_scales: tuple[int, int, int]


class QuadrantLayout:
    """Where a quadrant's elements lie, as ``sensors_boot.build_layout`` places them: the quadrant's own rectangle,
    its value and range text cells as ``(x, y, width, height)``, its band icon's box, its unit's top-left corner and
    its graph's top; ``align_right`` right-aligns its texts."""

    x: int
    y: int
    width: int
    height: int
    align_right: bool
    value_rect: tuple[int, int, int, int]
    range_rect: tuple[int, int, int, int]
    icon_x: int
    icon_y: int
    icon_width: int
    icon_height: int
    unit_x: int
    unit_y: int
    graph_y: int


class _TextCell:
    """A text slot that erases its rectangle to ``background`` and redraws only when its text changes.

    ``rect`` is ``(x, y, width, height)``.  Only the text is remembered, so a new pen alone doesn't redraw.
    Text wider than the rectangle overdraws its neighbours: ``PicoGraphics.text()`` doesn't clip.
    """

    def __init__(
        self,
        gfx: PicoGraphics,
        rect: tuple[int, int, int, int],
        scale: int,
        align: int,
        background: int,
    ) -> None:
        self._gfx = gfx
        self._x, self._y, self._width, self._height = rect
        self._scale = scale
        self._align = align
        self._background = background
        self._text: str | None = None

    def forget(self) -> None:
        """Make the next ``write`` draw; call after the screen is cleared."""
        self._text = None

    def write(self, text: str, pen: int) -> bool:
        """Show ``text`` in ``pen`` unless it is already shown; return whether anything was drawn."""
        if text == self._text:
            return False
        self._text = text
        gfx = self._gfx
        gfx.set_pen(self._background)
        gfx.rectangle(self._x, self._y, self._width, self._height)
        if text:
            x = self._x
            if self._align != _ALIGN_LEFT:
                spare = self._width - gfx.measure_text(text, scale=self._scale)
                x += spare * self._align // 2
            gfx.set_pen(pen)
            gfx.text(text, x, self._y, scale=self._scale)
        return True


class _Quadrant:
    """One metric's quadrant: field, band icon, unit, value, range and graph, where ``layout`` places them, and what
    it last drew.

    It plots the newest samples of ``samples``, its metric's ``SampleHistory`` array of ``encode_reading`` samples.
    Raises ``ValueError`` if ``samples`` holds fewer samples than the graph has columns.
    """

    def __init__(
        self,
        geom: Geometry,
        layout: QuadrantLayout,
        metric_index: int,
        band_edges: tuple[float, float, float],
        samples: array,
    ) -> None:
        (
            self._unit,
            self._icons,
            self._decimals,
            self._field,
            self._shade,
            min_span,
            self._log_scale,
        ) = METRICS[metric_index]
        self._min_span = round(min_span * _units(self._decimals, self._log_scale))
        self._geom = geom
        self._gfx = geom.pico_graphics
        self._band_edges = band_edges
        self._samples = samples
        self._x = layout.x
        self._y = layout.y
        self._width = layout.width
        self._height = layout.height
        self._columns = layout.width // geom.column_width
        if len(samples) < self._columns:
            raise ValueError("sensors: the history holds fewer samples than a graph has columns")
        self._icon_x = layout.icon_x
        self._icon_y = layout.icon_y
        self._icon_width = layout.icon_width
        self._icon_height = layout.icon_height
        self._unit_x = layout.unit_x
        self._unit_y = layout.unit_y
        self._graph_y = layout.graph_y

        align = _ALIGN_RIGHT if layout.align_right else _ALIGN_LEFT
        self._value_cell = _TextCell(self._gfx, layout.value_rect, geom.value_text_scale, align, self._field)
        self._range_cell = _TextCell(self._gfx, layout.range_rect, geom.label_text_scale, align, self._field)
        self._icon: int | None = None
        self._valid: bool | None = None
        self._range_lo: float | None = None
        self._range_hi: float | None = None

    def draw_static(self) -> None:
        """Paint the field and unit, and forget everything else drawn; call after the screen is cleared."""
        gfx = self._gfx
        gfx.set_pen(self._field)
        gfx.rectangle(self._x, self._y, self._width, self._height)
        icons_p4.draw_icon(gfx, self._unit, self._unit_x, self._unit_y, self._geom.label_text_scale)
        self._value_cell.forget()
        self._range_cell.forget()
        self._icon = None
        self._valid = None
        self._range_lo = None
        self._range_hi = None

    def show(self, value: float, history_changed: bool) -> bool:
        """Draw what changed for the live ``value``, and for the history if ``history_changed``; return whether
        anything was drawn.

        A NaN ``value`` means the sensor is warming up: the quadrant then shows a placeholder, keeps its icon,
        hides its graph and says so in its range.
        """
        valid = value == value
        drew = False
        if valid != self._valid:
            self._valid = valid
            drew = True
            if valid:
                # Backfill the newest sample once the value turns valid rather than at the next commit.
                # Entering the view also gets here and must keep a valid committed sample.
                samples = self._samples
                if samples[-1] == MISSING:
                    samples[-1] = _encode(value, self._decimals, self._log_scale)
                self._replace_graph()
            else:
                self._clear_graph()
                self._range_lo = None
                self._range_hi = None
                self._range_cell.write(WARMING_TEXT, DARK_GRAY)
        elif valid and history_changed:
            self._replace_graph()
            drew = True

        if valid:
            icon = self._icons[_band_index(value, self._band_edges)]
            text = _format_value(value, self._decimals)
            pen = BLACK
        else:
            icon = self._icon if self._icon is not None else self._icons[_TYPICAL_INDOOR_BAND_INDEX]
            text = _PLACEHOLDER_TEXT
            pen = DARK_GRAY
        if icon != self._icon:
            gfx = self._gfx
            gfx.set_pen(self._field)
            gfx.rectangle(self._icon_x, self._icon_y, self._icon_width, self._icon_height)
            icons_p4.draw_icon(gfx, icon, self._icon_x, self._icon_y, self._geom.icon_scale)
            self._icon = icon
            drew = True
        if self._value_cell.write(text, pen):
            drew = True

        if valid:
            # Widen the range to take in the reading: a live reading can lead the history by a commit period.
            lo = self._range_lo
            hi = self._range_hi
            if lo is None or value < lo or value > hi:
                if lo is None or value < lo:
                    lo = value
                if hi is None or value > hi:
                    hi = value
                if self._write_range(lo, hi):
                    drew = True
        return drew

    def _write_range(self, lo: float, hi: float) -> bool:
        self._range_lo = lo
        self._range_hi = hi
        return self._range_cell.write(
            _format_value(lo, self._decimals) + RANGE_SEPARATOR + _format_value(hi, self._decimals), DARK_GRAY
        )

    def _write_history_range(self, lo: int, hi: int) -> None:
        """Show the range of history samples ``lo``..``hi``, or a blank range when ``hi`` is ``MISSING``."""
        if hi == MISSING:
            self._range_lo = None
            self._range_hi = None
            self._range_cell.write("", DARK_GRAY)
        else:
            decimals = self._decimals
            log_scale = self._log_scale
            self._write_range(_decode(lo, decimals, log_scale), _decode(hi, decimals, log_scale))

    def _clear_graph(self) -> None:
        self._gfx.set_pen(self._field)
        self._gfx.rectangle(self._x, self._graph_y, self._width, self._geom.graph_height)

    # Viper: the per-column work is integer-only, so it runs as machine code and allocates nothing.
    @micropython.viper
    def _replace_graph(self):  # -> None
        """Plot the newest samples, one per column with the newest at the right edge, and show their range.

        A ``MISSING`` sample leaves its column empty and breaks the line.
        """
        self._clear_graph()
        samples = self._samples
        missing = int(MISSING)
        end = int(len(samples))
        first = end - int(self._columns)
        lo = missing
        hi = missing
        for i in range(first, end):
            sample = int(samples[i])
            if sample != missing:
                if lo == missing or sample < lo:
                    lo = sample
                if sample > hi:
                    hi = sample
        self._write_history_range(lo, hi)
        if hi == missing:
            return

        column_width = int(self._geom.column_width)
        line_thickness = int(self._geom.line_thickness)
        height = int(self._geom.graph_height)
        bounds = _graph_axis(lo, hi, self._min_span, height)
        lo = int(bounds[0])
        span = int(bounds[1])
        shift = int(bounds[2])
        travel = height - line_thickness
        bottom_y = int(self._graph_y) + travel
        x = int(self._x) + int(self._width) - end * column_width
        gfx = self._gfx
        # All fills, then the whole line, so each pen is set once.
        gfx.set_pen(self._shade)
        for i in range(first, end):
            sample = int(samples[i])
            if sample != missing:
                y = bottom_y - (((sample >> shift) - lo) * travel + (span >> 1)) // span
                gfx.rectangle(x + i * column_width, y, column_width, bottom_y - y + line_thickness)
        gfx.set_pen(DARK_GRAY)
        prev_y = -1
        # Oldest first, so each column's line reaches back to the previous column's point.
        for i in range(first, end):
            sample = int(samples[i])
            if sample == missing:
                prev_y = -1
            else:
                y = bottom_y - (((sample >> shift) - lo) * travel + (span >> 1)) // span
                line_top_y = y
                line_bottom_y = y
                if prev_y >= 0:
                    if prev_y < y:
                        line_top_y = prev_y
                    else:
                        line_bottom_y = prev_y
                gfx.rectangle(
                    x + i * column_width, line_top_y, column_width, line_bottom_y - line_top_y + line_thickness
                )
                prev_y = y


class Display(_Display):
    """Sensors view: each BME690 reading in a colour quadrant with its band icon, 24 h range and graph, around a
    date and time badge.

    ``geometry`` and ``quadrant_layouts`` are as ``sensors_boot.build_layout`` returns them; the view keeps none of
    the layouts.  ``history`` must encode its readings with ``encode_reading``.  ``band_edges`` holds each metric's
    three ascending band edges, in reading order.  Raises ``ValueError`` if ``history`` holds fewer than
    ``geometry.graph_columns`` samples per metric.
    """

    def __init__(
        self,
        geometry: Geometry,
        quadrant_layouts: tuple[QuadrantLayout, ...],
        get_local_time,  # () -> int
        history: SampleHistory,
        band_edges: tuple[tuple[float, float, float], ...],
    ) -> None:
        gfx = geometry.pico_graphics
        self._geom = geometry
        self._gfx = gfx
        self._get_local_time = get_local_time
        self._history = history
        self._quadrants = tuple(
            _Quadrant(geometry, quadrant_layouts[i], i, band_edges[i], history.samples[i]) for i in range(len(METRICS))
        )
        self._badge_cells = tuple(
            _TextCell(gfx, geometry.badge_rects[i], geometry.badge_scales[i], _ALIGN_CENTER, BLACK)
            for i in range(len(_BADGE_PENS))
        )
        self._active = False
        self._last_reading: tuple[float, float, float, float, str] | None = None
        self._commit_count = -1
        self._next_clock_check_ms = 0

    def initialize(self) -> None:
        if self._active:
            return
        self._active = True
        gfx = self._gfx
        geom = self._geom
        gfx.set_font(geom.font)
        gfx.set_pen(BLACK)
        gfx.clear()
        for quadrant in self._quadrants:
            quadrant.draw_static()
        r = geom.badge_r
        gfx.set_pen(BLACK)
        gfx.circle(geom.x_center, geom.y_center, r)
        r -= geom.badge_border_width
        gfx.set_pen(DARK_GRAY)
        gfx.circle(geom.x_center, geom.y_center, r)
        gfx.set_pen(BLACK)
        gfx.circle(geom.x_center, geom.y_center, r - geom.badge_ring_width)
        for cell in self._badge_cells:
            cell.forget()
        self._last_reading = None
        self._commit_count = -1
        self._next_clock_check_ms = time.ticks_ms()
        self._draw_changes()
        gfx.update()

    def deinitialize(self) -> None:
        self._active = False

    def render(self) -> None:
        if self._draw_changes():
            self._gfx.update()

    def _draw_changes(self) -> bool:
        """Draw what changed since the last call; return whether anything was drawn."""
        drew = self._write_clock()
        reading = self._history.get_live_reading()
        commit_count = self._history.commit_count
        history_changed = commit_count != self._commit_count
        if history_changed or reading is not self._last_reading:
            self._last_reading = reading
            self._commit_count = commit_count
            quadrants = self._quadrants
            for i in range(len(quadrants)):
                if quadrants[i].show(reading[i], history_changed):
                    drew = True
        return drew

    def _write_clock(self) -> bool:
        # The wall-clock read allocates, so do it only once a minute boundary is due.
        now_ms = time.ticks_ms()
        if time.ticks_diff(now_ms, self._next_clock_check_ms) < 0:
            return False
        now = self._get_local_time()
        # No slack: an early read just recomputes a ~1 s deadline, while slack
        # can delay catching the minute rollover by a render.
        self._next_clock_check_ms = time.ticks_add(now_ms, (60 - now % 60) * 1000)
        texts = _format_badge(now)
        drew = False
        cells = self._badge_cells
        for i in range(len(cells)):
            if cells[i].write(texts[i], _BADGE_PENS[i]):
                drew = True
        return drew
