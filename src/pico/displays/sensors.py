import math
from array import array

import micropython
from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.base import ALIGN_LEFT, ALIGN_RIGHT, Display as _Display, TextCell
from displays.shared.clock_badge import ClockBadge
from displays.shared.palette import (
    BLACK,
    DARK_GRAY,
    GREEN,
    GREEN_SHADE,
    ORANGE,
    ORANGE_SHADE,
    PINK,
    PINK_SHADE,
    SKY,
    SKY_SHADE,
)
from displays.shared import _icons_data, icons_p4
from services.sample_history import MAX_SAMPLE, MISSING, SampleHistory


_GRAPH_PAD_PCT = const(8)
_TYPICAL_INDOOR_BAND_INDEX = const(1)
# How finely the history stores a reading: a fifth of its last shown digit (0.02 °C, 0.2 hPa). Keep it odd, so a
# range end usually rounds like its reading.
_SAMPLES_PER_DIGIT = const(5)

# How finely the history stores gas: 3500 steps per natural log, so 16 bits reach past 9999, the largest value shown.
_LOG_UNITS = const(3500)

RANGE_SEPARATOR = ".."
PLACEHOLDER_TEXT = "--"
WARMING_TEXT = "warming..."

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
    in-range value can be wider than the value cell.
    """
    # Range-check the rounded value: -99.99 formats as "-100.0", which overflows.  Rounding moves a value by under 1,
    # so only 99 <= |value| < 100 needs round(), which allocates a float.
    if decimals > 0 and -100 < value < 100 and (-99 < value < 99 or -100 < round(value, decimals) < 100):
        return f"{value:.{decimals}f}"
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


class Geometry:
    """Pixel layout shared by the Sensors view's quadrants, and the shape of their history, as
    ``sensors_boot.build_layout`` builds it.

    Each graph column shows one history sample in ``column_width`` px, under a graph line ``line_thickness`` px thick.
    ``graph_columns`` is the widest graph's count of columns, and ``ticks_per_commit`` makes the narrowest graph's
    whole columns stand for at least 24 h.
    """

    pico_graphics: PicoGraphics
    value_text_scale: int
    label_text_scale: int
    icon_scale: int
    column_width: int
    line_thickness: int
    graph_height: int
    graph_columns: int
    ticks_per_commit: int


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

        align = ALIGN_RIGHT if layout.align_right else ALIGN_LEFT
        self._value_cell = TextCell(self._gfx, layout.value_rect, geom.value_text_scale, align, self._field)
        self._range_cell = TextCell(self._gfx, layout.range_rect, geom.label_text_scale, align, self._field)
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
            text = PLACEHOLDER_TEXT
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
        # One f-string allocates one string, where joining with + allocates one per join.
        text = f"{_format_value(lo, self._decimals)}{RANGE_SEPARATOR}{_format_value(hi, self._decimals)}"
        return self._range_cell.write(text, DARK_GRAY)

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
    the layouts.  ``clock_badge`` must be built on the badge geometry the layout was given.
    ``history`` must encode its readings with ``encode_reading``.  ``band_edges`` holds each metric's three ascending
    band edges, in reading order.  Raises ``ValueError`` if ``history`` holds fewer than ``geometry.graph_columns``
    samples per metric.
    """

    def __init__(
        self,
        geometry: Geometry,
        quadrant_layouts: tuple[QuadrantLayout, ...],
        clock_badge: ClockBadge,
        history: SampleHistory,
        band_edges: tuple[tuple[float, float, float], ...],
    ) -> None:
        self._geom = geometry
        self._gfx = geometry.pico_graphics
        self._clock_badge = clock_badge
        self._history = history
        self._quadrants = tuple(
            _Quadrant(geometry, quadrant_layouts[i], i, band_edges[i], history.samples[i]) for i in range(len(METRICS))
        )
        self._active = False
        self._screen_reset_due = True
        self._last_reading: tuple[float, float, float, float, str] | None = None
        self._commit_count = -1

    def initialize(self) -> None:
        if self._active:
            return
        self._active = True
        self._screen_reset_due = True
        self.render()

    def deinitialize(self) -> None:
        self._active = False

    def render(self) -> None:
        try:
            screen_reset = self._screen_reset_due
            if screen_reset:
                self._reset_screen()
            if self._draw_changes() or screen_reset:
                self._gfx.update()
        except Exception:
            # A frame cut short, by a MemoryError say, leaves the panel and what the quadrants and cells last drew
            # unknown, so the next render resets the screen, as re-entering the view does.
            self._screen_reset_due = True
            raise

    def _reset_screen(self) -> None:
        """Clear the screen, paint each quadrant's field and unit and the badge, and make the next ``_draw_changes``
        draw every reading."""
        gfx = self._gfx
        gfx.set_pen(BLACK)
        gfx.clear()
        for quadrant in self._quadrants:
            quadrant.draw_static()
        self._last_reading = None
        self._commit_count = -1
        self._clock_badge.draw()
        self._screen_reset_due = False

    def _draw_changes(self) -> bool:
        """Draw what changed since the last call; return whether anything was drawn."""
        drew = self._clock_badge.write_clock()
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
