from __future__ import annotations

import math

import pytest

import displays.sensors as sensors
import displays.sensors_boot as sensors_boot
from displays.shared import clock_badge_boot
from displays.shared.clock_badge import ClockBadge
from displays.shared.palette import (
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
from displays.shared import _icons_data as icons
from displays.shared.icons_p4 import icon_height, icon_width
from services.sample_history import MISSING, SampleHistory

from _fakes import (
    FakePicoGraphics,
    add_icon,
    assert_first_frame,
    bitmap8_ink_box,
    bitmap8_width,
    circle_pixels,
    fail_once,
    last_frame,
    rect_contains,
    texts_outside_their_erase,
)
from conftest import utc_epoch

_NAN = float("nan")
_BANDS = ((18.0, 25.0, 29.0), (1000.0, 1013.0, 1025.0), (30.0, 50.0, 70.0), (100.0, 200.0, 350.0))
_MONDAY_1308 = utc_epoch(2026, 11, 2, 13, 8, 0)
_READING = (20.1, 1013.0, 47.0, 312.0, "Stable")
_WARMING = (20.1, 1013.0, 47.0, _NAN, "Unstable")
_FIELDS = (ORANGE, PINK, SKY, GREEN)
_SHADES = (ORANGE_SHADE, PINK_SHADE, SKY_SHADE, GREEN_SHADE)
# (x, y, width, height) per quadrant, in metric order.
_QUADRANTS = ((0, 0, 119, 119), (122, 0, 118, 119), (0, 122, 119, 118), (122, 122, 118, 118))
_GRAPH_ROWS = ((1, 23), (1, 23), (217, 239), (217, 239))
_GRAPH_COLUMNS = 119


class _Reader:
    def __init__(self, reading: tuple[float, float, float, float, str]) -> None:
        self.reading = reading

    def read(self) -> tuple[float, float, float, float, str]:
        return self.reading


class _Clock:
    def __init__(self, now: int) -> None:
        self.now_sec = now
        self.reads = 0
        self.failures: list[Exception] = []

    def now(self) -> int:
        self.reads += 1
        if self.failures:
            raise self.failures.pop()
        return self.now_sec


def _gas_sample(kohm: float) -> int:
    return sensors.encode_reading((20.0, 1013.0, 47.0, kohm, "Stable"))[3]


def _history(
    reader: _Reader,
    temp: list[float] | None = None,
    press: list[float] | None = None,
    hum: list[float] | None = None,
    gas: list[float] | None = None,
    capacity: int = _GRAPH_COLUMNS,
) -> SampleHistory:
    """A history of ``reader`` committed from per-metric samples given newest first; a shorter list's older samples
    are NaN.  ``reader`` is left at the newest."""
    metrics = (
        temp if temp is not None else [20.1, 19.0, 21.5],
        press if press is not None else [1013.0, 1011.0, 1012.0],
        hum if hum is not None else [47.0, 45.0, 49.0],
        gas if gas is not None else [312.0, 250.0, 280.0],
    )
    count = max(len(metric) for metric in metrics)
    readings = [
        tuple(metric[age] if age < len(metric) else _NAN for metric in metrics) + ("Stable",)
        for age in range(count - 1, -1, -1)
    ]
    reader.reading = readings[0]
    history = SampleHistory(reader.read, sensors.encode_reading, capacity=capacity, ticks_per_commit=1)
    for reading in readings[1:]:
        reader.reading = reading
        history.tick()
    return history


def _layout(
    gfx: FakePicoGraphics, scale: int = 1
) -> tuple[sensors.Geometry, tuple[sensors.QuadrantLayout, ...]]:
    badge_geom = clock_badge_boot.build_geometry(gfx, scale)
    return sensors_boot.build_layout(gfx, scale, 500, badge_geom)


class _Rig:
    """A Sensors view of a history committed from the per-metric samples, whose live reading is ``reading``."""

    def __init__(
        self,
        reading: tuple[float, float, float, float, str] = _READING,
        temp: list[float] | None = None,
        press: list[float] | None = None,
        hum: list[float] | None = None,
        gas: list[float] | None = None,
        now: int = _MONDAY_1308,
        size: tuple[int, int] = (240, 240),
        scale: int = 1,
    ) -> None:
        self.gfx = FakePicoGraphics(*size)
        self.badge_geom = clock_badge_boot.build_geometry(self.gfx, scale)
        self.geom, quadrant_layouts = sensors_boot.build_layout(self.gfx, scale, 500, self.badge_geom)
        self.reader = _Reader(reading)
        self.history = _history(self.reader, temp, press, hum, gas, capacity=self.geom.graph_columns)
        self.reader.reading = reading
        self.clock = _Clock(now)
        self.display = sensors.Display(
            self.geom, quadrant_layouts, ClockBadge(self.badge_geom, self.clock.now), self.history, _BANDS
        )
        self.gfx.calls.clear()

    def entered(self) -> _Rig:
        self.display.initialize()
        self.gfx.calls.clear()
        return self


def _draws(gfx: FakePicoGraphics) -> list[tuple[str, tuple, int | None]]:
    """Each draw call as ``(name, args, pen)``; a text's args end with its scale."""
    pen = None
    draws: list[tuple[str, tuple, int | None]] = []
    for name, args, kwargs in gfx.calls:
        if name == "set_pen":
            pen = args[0]
        elif name == "text":
            draws.append((name, args + (kwargs["scale"],), pen))
        elif name in ("rectangle", "circle", "clear"):
            draws.append((name, args, pen))
    return draws


def _texts(gfx: FakePicoGraphics) -> list[tuple[str, int, int, int, int]]:
    return [(*args, pen) for name, args, pen in _draws(gfx) if name == "text"]


def _rects(gfx: FakePicoGraphics) -> list[tuple[int, int, int, int, int]]:
    return [(*args, pen) for name, args, pen in _draws(gfx) if name == "rectangle"]



def _columns(
    gfx: FakePicoGraphics, pen: int, rows: tuple[int, int] = (0, 239)
) -> dict[int, tuple[int, int]]:
    """Each 1-px column drawn in ``pen`` within ``rows`` as ``x: (top_y, bottom_y)``."""
    return {
        x: (y, y + h - 1)
        for x, y, w, h, rect_pen in _rects(gfx)
        if w == 1 and rect_pen == pen and rows[0] <= y and y + h - 1 <= rows[1]
    }


@pytest.fixture
def blits(monkeypatch) -> list[tuple[int, int, int, int]]:
    calls: list[tuple[int, int, int, int]] = []
    monkeypatch.setattr(
        sensors.icons_p4, "draw_icon", lambda gfx, icon, x, y, scale=1: calls.append((icon, x, y, scale))
    )
    return calls


# Pure helpers


def test_format_value_boundaries() -> None:
    fn = sensors._format_value
    assert [fn(v, 1) for v in (22.4, -9.9, 99.9, -99.9, 0.0)] == ["22.4", "-9.9", "99.9", "-99.9", "0.0"]
    assert [fn(v, 0) for v in (963.0, 1010.0, -50.0)] == ["963", "1010", "-50"]
    # -99.99 would format as "-100.0", 75 px against the 63 px "-88.8" budget.
    assert [fn(v, 1) for v in (100.0, -100.0, -99.99, 99.99)] == ["100", "-100", "-100", "100"]
    assert [fn(v, 1) for v in (99.96, -99.96)] == ["100", "-100"]
    assert [fn(v, 1) for v in (250.7, 999.9, -100.7, 1234.7)] == ["251", "1000", "-101", "1235"]
    assert [fn(v, 1) for v in (9999.0, 10000.0, 99999.0, -999.0, -1000.0, -99999.5)] == [
        "9999",
        "9999",
        "9999",
        "-999",
        "-999",
        "-999",
    ]
    assert [fn(v, 1) for v in (9999.4, 9999.5, -999.4, -999.5)] == ["9999", "9999", "-999", "-999"]
    inf = float("inf")
    assert [fn(inf, 1), fn(-inf, 1), fn(inf, 0), fn(-inf, 0)] == ["9999", "-999", "9999", "-999"]


def test_format_value_rounds_to_decimals_only_near_100(monkeypatch) -> None:
    rounded_values: list[float] = []

    def recording_round(value: float, *decimals: int) -> float:
        if decimals:
            rounded_values.append(value)
        return round(value, *decimals)

    monkeypatch.setattr(sensors, "round", recording_round, raising=False)
    for value in (22.4, 98.99, -98.99, 100.0, -100.0, 250.7, -1234.5):
        sensors._format_value(value, 1)
    assert rounded_values == []


def test_band_index_puts_a_value_on_an_edge_in_the_band_above() -> None:
    edges = (18.0, 25.0, 29.0)
    values = (-5.0, 17.99, 18.0, 24.99, 25.0, 28.99, 29.0, 45.0)
    assert [sensors._band_index(v, edges) for v in values] == [0, 0, 1, 1, 2, 2, 3, 3]


def test_graph_bounds_pad_a_wide_span() -> None:
    bounds = sensors._graph_bounds(100, 200, 40)
    assert bounds == (92, 208)
    assert all(type(bound) is int for bound in bounds)


def test_graph_bounds_widen_a_narrow_span_about_its_middle() -> None:
    assert sensors._graph_bounds(200, 210, 40) == (182, 228)


def test_encode_reading_scales_each_metric_and_gives_missing_for_nan_or_non_positive_gas() -> None:
    samples = sensors.encode_reading((-5.26, 1013.24, 47.0, 312.0, "Stable"))
    assert samples == (-263, 5066, 2350, round(math.log(312.0) * 3500))
    assert all(type(sample) is int for sample in samples)
    assert sensors.encode_reading((_NAN, 1013.0, 47.0, _NAN, "Unstable"))[::3] == (MISSING, MISSING)
    assert sensors.encode_reading((20.0, 1013.0, 47.0, 0.0, "Stable"))[3] == MISSING


def test_encode_reading_clamps_a_sample_past_16_bits_short_of_missing() -> None:
    inf = float("inf")
    assert sensors.encode_reading((1e6, -inf, 655.4, inf, "Stable")) == (32767, -32767, 32767, 32767)
    # 1e-6, unlike a smaller value, stays positive in the device's single-precision floats.
    lowest = sensors.encode_reading((-1e6, 6553.4, -inf, 1e-6, "Stable"))
    assert lowest == (-32767, 32767, -32767, -32767)
    assert MISSING not in lowest


def test_the_largest_gas_sample_stands_for_more_than_any_value_shown() -> None:
    # 9999 is the largest value _format_value shows.
    assert sensors._decode(32767, 1, True) >= 9999.5


# Layout


def test_geometry_matches_the_approved_design() -> None:
    geom, layouts = _layout(FakePicoGraphics())
    assert geom.graph_height == 23
    placements = [
        ((layout.x, layout.y, layout.width, layout.height), layout.align_right, layout.value_rect, layout.range_rect,
         (layout.icon_x, layout.icon_y, layout.icon_width, layout.icon_height), (layout.unit_x, layout.unit_y),
         layout.graph_y)
        for layout in (layouts[0], layouts[3])
    ]
    assert placements == [
        ((0, 0, 119, 119), False, (8, 54, 63, 21), (8, 32, 98, 16), (8, 83, 20, 28), (36, 90), 1),
        ((122, 122, 118, 118), True, (169, 166, 63, 21), (134, 195, 98, 16), (206, 130, 26, 28), (182, 137), 217),
    ]


def test_layout_sets_exactly_the_declared_fields() -> None:
    geom, layouts = _layout(FakePicoGraphics())
    assert vars(geom).keys() == sensors.Geometry.__annotations__.keys()
    assert [vars(layout).keys() for layout in layouts] == [sensors.QuadrantLayout.__annotations__.keys()] * 4


def test_sensors_first_frame_matches_explorer() -> None:
    rig = _Rig()
    rig.display.initialize()
    assert_first_frame(rig.gfx, "3e28108e4e4df3b022e1", "fbac03f6cdd44f382713", "9986cde7164eec06559f")


def test_scaled_quadrants_badge_icons_and_partial_value_erase(blits) -> None:
    rig = _Rig(size=(480, 480), scale=2)
    rig.display.initialize()
    # Unlike doubling the old 119/118 spans, a 6px gutter splits 480 into two equal spans.
    fields = [(x, y, w, h, pen) for x, y, w, h, pen in _rects(rig.gfx) if (w, h) == (237, 237)]
    assert fields == [(0, 0, 237, 237, ORANGE), (243, 0, 237, 237, PINK),
                      (0, 243, 237, 237, SKY), (243, 243, 237, 237, GREEN)]
    assert rig.badge_geom.cell_rects == ((210, 173, 60, 28), (177, 217, 126, 42), (182, 275, 116, 32))
    circles = [(args, pen) for op, args, pen in _draws(rig.gfx) if op == "circle"]
    # The minimal integer circle, inclusive raster margin, and 10px padding give 99, not 2*50.
    assert circles == [((240, 240, 107), BLACK), ((240, 240, 103), DARK_GRAY), ((240, 240, 99), BLACK)]
    assert (icons.ICON_THERMO_GREEN, 16, 165, 4) in blits
    assert (icons.UNIT_CELSIUS, 72, 179, 4) in blits
    assert (icons.ICON_MASK_GREEN, 412, 259, 4) in blits
    assert ("1013", 464 - bitmap8_width("1013", 6), 107, 6, BLACK) in _texts(rig.gfx)
    assert ("45.0..49.0", 16, 389, 4, DARK_GRAY) in _texts(rig.gfx)

    rig.gfx.calls.clear()
    blits.clear()
    rig.reader.reading = (20.2, *_READING[1:])
    rig.display.render()
    assert blits == []
    assert _rects(rig.gfx) == [(16, 107, 126, 42, ORANGE)]
    assert _texts(rig.gfx) == [("20.2", 16, 107, 6, BLACK)]
    assert rig.gfx.calls[-1] == ("update", (), {})


@pytest.mark.parametrize(
    "size, spans, graph_tops, capacity",
    [((480, 480), ((0, 237), (243, 237)), (0, 433), 118),
     ((481, 481), ((0, 238), (244, 237)), (1, 434), 119)],
    ids=["square", "unequal-column-counts"],
)
def test_scaled_graphs_anchor_whole_samples_at_right_and_break_the_trace_at_missing(
    size, spans, graph_tops, capacity, blits
) -> None:
    rig = _Rig(size=size, scale=2)
    assert (rig.geom.graph_columns, rig.geom.graph_height, rig.geom.ticks_per_commit) == (capacity, 47, 1465)
    for samples, (lo, hi) in zip(rig.history.samples, ((1000, 1500), (5000, 5500), (2000, 3000), (15000, 18000))):
        # Physical small-int samples; low/high are wider than each metric's minimum plotting span.
        for i in range(capacity):
            samples[i] = MISSING
        samples[0] = samples[1] = samples[-4] = samples[-1] = lo
        samples[-3] = hi
    rig.display.initialize()
    rects = _rects(rig.gfx)
    for i, shade in enumerate(_SHADES):
        x, width = spans[i % 2]
        top = graph_tops[i // 2]
        end = x + width
        oldest = x + width % 2  # only whole sample blocks; leave the remainder at the left
        leading = [oldest, oldest + 2] if width // 2 == capacity else [oldest]
        # With 8% padding, low/high sit 3/42 rows above the lowest mark in the 45-row travel.
        low_y, high_y = top + 42, top + 3
        fills = [(a, b, w, h) for a, b, w, h, pen in rects if pen == shade]
        assert fills == [(a, low_y, 2, 5) for a in leading + [end - 8]] + [
            (end - 6, high_y, 2, 44), (end - 2, low_y, 2, 5)]
        trace = [(a, b, w, h) for a, b, w, h, pen in rects
                 if pen == DARK_GRAY and x <= a < end and top <= b < top + 47]
        assert trace == [(a, low_y, 2, 2) for a in leading + [end - 8]] + [
            (end - 6, high_y, 2, 41), (end - 2, low_y, 2, 2)]


def test_extreme_graph_axis_fits_native_signed_products_without_losing_pixel_resolution() -> None:
    low, high, height = -1_000_000_000, 1_000_000_000, 480
    origin, span, shift = sensors._graph_axis(low, high, 200, height)
    assert shift > 0
    assert span * (height - 1) + (span >> 1) <= 2**31 - 1
    for sample in (low, low // 2, 0, high // 2, high):
        row = (((sample >> shift) - origin) * (height - 1) + (span >> 1)) // span
        # Independent ideal position for a 2e9 span padded by 8% at each end.
        ideal = (sample + 1_160_000_000) * (height - 1) / 2_320_000_000
        assert abs(row - ideal) <= 0.51
    assert sensors._graph_axis(100, 200, 40, 47) == (92, 116, 0)


def test_scaled_graph_requires_a_whole_column_and_trace_height() -> None:
    def geometry(width, height):
        return _layout(FakePicoGraphics(width, height), 2)[0]

    assert geometry(480, 390).graph_height == 2
    for width, height in ((480, 389), (8, 480)):
        with pytest.raises(RuntimeError, match="sensors geometry"):
            geometry(width, height)


def test_band_art_scale_uses_native_height_but_unit_scale_uses_text_height(monkeypatch, blits) -> None:
    original = sensors.METRICS

    def replace_bands(height):
        art = add_icon(10, height, b"\x33" * (5 * height))
        monkeypatch.setattr(sensors, "METRICS", tuple((unit, (art,) * 4, *rest) for unit, _, *rest in original))
        return art

    art = replace_bands(20)
    rig = _Rig(size=(480, 480), scale=2)
    rig.display.initialize()
    assert (art, 16, 173, 2) in blits  # 56px row: floor(56/20), 8px spare above and below
    assert (icons.UNIT_CELSIUS, 52, 179, 4) in blits
    replace_bands(57)
    with pytest.raises(RuntimeError, match="sensors geometry"):
        _Rig(size=(480, 480), scale=2)


def test_texts_and_icons_keep_8_px_from_each_other_the_edges_and_the_gutter(blits) -> None:
    rig = _Rig()
    rig.display.initialize()
    texts = {text: (x, y) for text, x, y, _scale, _pen in _texts(rig.gfx)}
    y = {text: text_y for text, (_x, text_y) in texts.items()}
    blit_xy = {icon: (x, icon_y) for icon, x, icon_y, _scale in blits}
    thermo_x, thermo_y = blit_xy[icons.ICON_THERMO_GREEN]
    thermo_width = icon_width(icons.ICON_THERMO_GREEN) * 2
    thermo_height = icon_height(icons.ICON_THERMO_GREEN) * 2
    value_ink_rows = 7 * 3
    label_ink_rows = 7 * 2

    assert {
        y["19.0..21.5"] - (_GRAPH_ROWS[0][1] + 1),
        y["20.1"] - (y["19.0..21.5"] + label_ink_rows),
        thermo_y - (y["20.1"] + value_ink_rows),
        _QUADRANTS[0][3] - (thermo_y + thermo_height),
        blit_xy[icons.UNIT_CELSIUS][0] - (thermo_x + thermo_width),
        y["13:08"] - (y["Mon"] + label_ink_rows),
        y["2 Nov"] - (y["13:08"] + value_ink_rows),
        texts["20.1"][0],
        thermo_x,
        240 - (texts["1013"][0] + bitmap8_width("1013", 3)),
    } == {8}


def test_history_holds_the_widest_graph_and_the_narrowest_spans_24_hours() -> None:
    geom = _Rig().geom
    assert geom.graph_columns == 119
    assert geom.ticks_per_commit == 1465
    assert 118 * geom.ticks_per_commit * 500 >= 24 * 3600 * 1000 > 118 * (geom.ticks_per_commit - 1) * 500


def test_circle_fills_exactly_the_pixels_whose_squared_distance_is_under_r_times_r_plus_one() -> None:
    for r in range(1, 120):
        pixels = circle_pixels(0, 0, r)
        assert pixels == {(x, y) for x in range(-r, r + 1) for y in range(-r, r + 1) if x * x + y * y < r * (r + 1)}


def test_a_value_that_reaches_the_badge_is_refused() -> None:
    class _WideValuePanel(FakePicoGraphics):
        def measure_text(self, text: str, scale: int) -> int:
            # The widest value shape, as text_size measures it, as wide as at scale 4: the range still fits, so only
            # the value can reach the badge.
            return super().measure_text(text, 4 if text == "-00.0" else scale)

    with pytest.raises(RuntimeError, match="overlap or leave"):
        _layout(_WideValuePanel())


def test_short_panel_leaves_no_room_for_a_graph() -> None:
    class _ShortPanel(FakePicoGraphics):
        def get_bounds(self) -> tuple[int, int]:
            return (240, 160)

    with pytest.raises(RuntimeError, match="no room for graph"):
        _layout(_ShortPanel())


def test_check_layout_refuses_overlap_leaving_the_quadrant_or_the_badge() -> None:
    badge_geom = _Rig().badge_geom
    quadrant = (0, 0, 119, 119)
    sensors_boot._check_layout(((4, 4, 10, 10), (14, 4, 10, 10)), quadrant, badge_geom)
    for rects in (
        ((4, 4, 10, 10), (13, 4, 10, 10)),
        ((112, 4, 10, 10),),
        ((90, 90, 10, 10),),
    ):
        with pytest.raises(RuntimeError, match="overlap or leave"):
            sensors_boot._check_layout(rects, quadrant, badge_geom)


# First frame


def test_first_frame_paints_fields_then_the_badge_ring_and_pushes_once() -> None:
    rig = _Rig()
    rig.display.initialize()

    draws = _draws(rig.gfx)
    assert draws[0] == ("clear", (), BLACK)
    fields = [(x, y, w, h) for x, y, w, h, pen in _rects(rig.gfx) if (x, y, w, h) in _QUADRANTS]
    assert fields == list(_QUADRANTS)
    assert [pen for x, y, w, h, pen in _rects(rig.gfx) if (x, y, w, h) in _QUADRANTS] == list(_FIELDS)
    circles = [(args, pen) for name, args, pen in draws if name == "circle"]
    assert circles == [((120, 120, 54), BLACK), ((120, 120, 52), DARK_GRAY), ((120, 120, 50), BLACK)]
    assert draws.index(("circle", (120, 120, 54), BLACK)) > max(
        draws.index(("rectangle", quadrant, field)) for quadrant, field in zip(_QUADRANTS, _FIELDS)
    )
    assert [c for c in rig.gfx.calls if c[0] == "update"] == [("update", (), {})]


def test_first_frame_texts_align_to_their_quadrants_outer_margins() -> None:
    rig = _Rig()
    rig.display.initialize()

    def right(text: str, scale: int) -> int:
        return 232 - bitmap8_width(text, scale)

    assert set(_texts(rig.gfx)) == {
        ("Mon", 105, 87, 2, GRAY),
        ("13:08", 90, 109, 3, WHITE),
        ("2 Nov", 97, 138, 2, GRAY),
        ("20.1", 8, 54, 3, BLACK),
        ("19.0..21.5", 8, 32, 2, DARK_GRAY),
        ("1013", right("1013", 3), 54, 3, BLACK),
        ("1011..1013", right("1011..1013", 2), 32, 2, DARK_GRAY),
        ("47.0", 8, 166, 3, BLACK),
        ("45.0..49.0", 8, 195, 2, DARK_GRAY),
        ("312", right("312", 3), 166, 3, BLACK),
        ("250..312", right("250..312", 2), 195, 2, DARK_GRAY),
    }


def test_first_frame_icons_sit_on_the_outer_margin_and_units_inside_them(blits) -> None:
    _Rig().display.initialize()

    assert blits == [
        (icons.UNIT_CELSIUS, 36, 90, 2),
        (icons.UNIT_MBAR, 180, 90, 2),
        (icons.UNIT_PERCENT, 38, 138, 2),
        (icons.UNIT_KOHM, 182, 137, 2),
        (icons.ICON_THERMO_GREEN, 8, 83, 2),
        (icons.ICON_GAUGE_HIGH, 204, 83, 2),
        (icons.ICON_DROP_MED, 8, 130, 2),
        (icons.ICON_MASK_GREEN, 206, 130, 2),
    ]


def test_first_frame_graphs_end_at_each_quadrants_right_edge_and_fill_to_its_graph_bottom() -> None:
    rig = _Rig()
    rig.display.initialize()

    for (x, _y, width, _height), (top_y, bottom_y), shade in zip(_QUADRANTS, _GRAPH_ROWS, _SHADES):
        columns = _columns(rig.gfx, shade)
        right_x = x + width - 1
        assert sorted(columns) == [right_x - 2, right_x - 1, right_x]
        assert all(top_y <= y0 and y1 == bottom_y for y0, y1 in columns.values())


# Updates


def test_render_without_changes_draws_and_pushes_nothing(monkeypatch) -> None:
    rig = _Rig().entered()

    def float_math(*_args):
        raise AssertionError("an unchanged render converted a sample")

    monkeypatch.setattr(sensors, "_encode", float_math)
    monkeypatch.setattr(sensors, "_decode", float_math)
    rig.display.render()
    rig.reader.reading = tuple(list(_READING))
    rig.display.render()
    assert rig.gfx.calls == []


def test_changed_value_redraws_only_its_cell() -> None:
    rig = _Rig().entered()
    rig.reader.reading = (20.2, 1013.0, 47.0, 312.0, "Stable")
    rig.display.render()

    assert _rects(rig.gfx) == [(8, 54, 63, 21, ORANGE)]
    assert _texts(rig.gfx) == [("20.2", 8, 54, 3, BLACK)]
    assert rig.gfx.calls[-1] == ("update", (), {})


def test_band_crossing_swaps_only_that_quadrants_icon(blits) -> None:
    rig = _Rig().entered()
    blits.clear()

    rig.reader.reading = (25.0, 1013.0, 47.0, 312.0, "Stable")
    rig.display.render()
    assert blits == [(icons.ICON_THERMO_ORANGE, 8, 83, 2)]
    assert (8, 83, 20, 28, ORANGE) in _rects(rig.gfx)

    blits.clear()
    rig.reader.reading = (25.5, 1030.0, 75.0, 400.0, "Stable")
    rig.display.render()
    assert blits == [
        (icons.ICON_GAUGE_MAX, 204, 83, 2),
        (icons.ICON_DROP_MAX, 8, 130, 2),
        (icons.ICON_MASK_BLUE, 206, 130, 2),
    ]


def test_commit_redraws_every_graph_once() -> None:
    rig = _Rig().entered()
    rig.history.commit_count += 1
    rig.display.render()
    graph_clears = [(x, y, w, h) for x, y, w, h, pen in _rects(rig.gfx) if w > 1 and h == 23]
    assert graph_clears == [(0, 1, 119, 23), (122, 1, 118, 23), (0, 217, 119, 23), (122, 217, 118, 23)]

    rig.gfx.calls.clear()
    rig.display.render()
    assert rig.gfx.calls == []


# Graphs


def test_nan_sample_leaves_its_column_empty_and_breaks_the_line() -> None:
    rig = _Rig(temp=[20.0, _NAN, 22.0])
    rig.display.initialize()

    fills = _columns(rig.gfx, ORANGE_SHADE)
    assert sorted(fills) == [116, 118]
    lines = _columns(rig.gfx, DARK_GRAY, _GRAPH_ROWS[0])
    assert 117 not in lines
    assert lines[116] == (fills[116][0], fills[116][0])
    assert lines[118] == (fills[118][0], fills[118][0])


def test_line_joins_each_point_to_the_previous_column() -> None:
    rig = _Rig(temp=[20.0, 22.0])
    rig.display.initialize()

    fills = _columns(rig.gfx, ORANGE_SHADE)
    lines = _columns(rig.gfx, DARK_GRAY, _GRAPH_ROWS[0])
    assert lines[117] == (fills[117][0], fills[117][0])
    assert lines[118] == (fills[117][0], fills[118][0])


def test_steady_history_plots_mid_height() -> None:
    rig = _Rig(temp=[21.0, 21.0, 21.0])
    rig.display.initialize()
    assert {top for top, _bottom in _columns(rig.gfx, ORANGE_SHADE).values()} == {12}


def test_gas_plots_on_a_log_scale() -> None:
    rig = _Rig(gas=[400.0, 200.0, 100.0])
    rig.display.initialize()
    fills = _columns(rig.gfx, GREEN_SHADE)
    y400, y200, y100 = fills[239][0], fills[238][0], fills[237][0]
    assert abs(y200 - (y400 + y100) / 2) <= 1


def test_right_quadrant_ignores_the_oldest_sample_its_narrower_graph_drops() -> None:
    rig = _Rig(temp=[20.0] * 118 + [30.0], press=[1010.0] * 118 + [1100.0])
    rig.display.initialize()

    assert 0 in _columns(rig.gfx, ORANGE_SHADE)
    assert min(_columns(rig.gfx, PINK_SHADE)) == 122
    ranges = [text for text, _x, y, _scale, _pen in _texts(rig.gfx) if y == 32]
    assert "20.0..30.0" in ranges
    assert not any("1100" in text for text in ranges)


def test_log_scale_window_without_positive_samples_draws_no_graph() -> None:
    rig = _Rig(reading=(20.1, 1013.0, 47.0, 0.0, "Stable"), gas=[0.0, -1.0])
    rig.display.initialize()

    assert _columns(rig.gfx, GREEN_SHADE) == {}
    assert [text for text, x, y, _scale, _pen in _texts(rig.gfx) if x > 120 and y == 195] == ["0.0..0.0"]


def test_points_land_within_half_a_row_of_their_exact_height() -> None:
    temps = [-5.26, -0.04, _NAN, 3.15, -2.71, 0.0, 1.99, _NAN, -4.44]
    rig = _Rig(temp=temps)
    rig.display.initialize()

    samples = [sensors.encode_reading((t, 1013.0, 47.0, 312.0, "Stable"))[0] for t in reversed(temps)]
    min_span = rig.display._quadrants[0]._min_span
    lo, hi = sensors._graph_bounds(min(s for s in samples if s != MISSING), max(samples), min_span)
    top_y, bottom_y = _GRAPH_ROWS[0]
    fills = _columns(rig.gfx, ORANGE_SHADE)
    first_x = 119 - len(samples)
    assert sorted(fills) == [first_x + i for i, s in enumerate(samples) if s != MISSING]
    for x, (y, _bottom) in fills.items():
        exact_y = bottom_y - (samples[x - first_x] - lo) * (bottom_y - top_y) / (hi - lo)
        assert abs(y - exact_y) <= 0.5


def test_any_metric_turning_valid_backfills_a_nan_newest_sample() -> None:
    rig = _Rig(temp=[_NAN, 21.0])
    rig.display.initialize()
    assert rig.history.samples[0][-1] == sensors.encode_reading(_READING)[0]


# Ranges


def test_range_widens_to_a_live_reading_beyond_the_history_and_no_further() -> None:
    rig = _Rig().entered()
    rig.reader.reading = (23.4, 1013.0, 47.0, 312.0, "Stable")
    rig.display.render()
    assert ("19.0..23.4", 8, 32, 2, DARK_GRAY) in _texts(rig.gfx)

    rig.gfx.calls.clear()
    rig.reader.reading = (21.0, 1013.0, 47.0, 312.0, "Stable")
    rig.display.render()
    assert _texts(rig.gfx) == [("21.0", 8, 54, 3, BLACK)]


def test_a_range_end_shows_what_its_reading_showed() -> None:
    rig = _Rig(press=[1013.0, 1014.53, 1012.0])
    rig.display.initialize()
    assert [text for text, x, y, _scale, _pen in _texts(rig.gfx) if x > 120 and y == 32] == ["1012..1015"]


# Gas warm-up


def test_warming_gas_shows_placeholders_keeps_the_default_icon_and_hides_its_graph(blits) -> None:
    rig = _Rig(reading=_WARMING, gas=[_NAN])
    rig.display.initialize()

    texts = _texts(rig.gfx)
    assert ("--", 211, 166, 3, DARK_GRAY) in texts
    assert ("warming...", 144, 195, 2, DARK_GRAY) in texts
    assert (icons.ICON_MASK_ORANGE, 206, 130, 2) in blits
    assert _columns(rig.gfx, GREEN_SHADE) == {}


def test_gas_icon_holds_while_warming_then_catches_up(blits) -> None:
    rig = _Rig().entered()
    blits.clear()

    rig.reader.reading = _WARMING
    rig.display.render()
    assert blits == []

    rig.reader.reading = (20.1, 1013.0, 47.0, 400.0, "Stable")
    rig.display.render()
    assert blits == [(icons.ICON_MASK_BLUE, 206, 130, 2)]


def test_gas_turning_invalid_clears_its_graph_once() -> None:
    rig = _Rig().entered()
    rig.reader.reading = _WARMING
    rig.display.render()

    assert (122, 217, 118, 23, GREEN) in _rects(rig.gfx)
    assert ("warming...", 144, 195, 2, DARK_GRAY) in _texts(rig.gfx)

    rig.gfx.calls.clear()
    rig.history.commit_count += 1
    rig.reader.reading = tuple(list(_WARMING))
    rig.display.render()
    assert [r for r in _rects(rig.gfx) if r[0] >= 122 and r[1] >= 122] == []


def test_gas_turning_valid_redraws_its_graph_without_waiting_for_a_commit() -> None:
    rig = _Rig(reading=_WARMING).entered()
    rig.reader.reading = _READING
    rig.display.render()

    assert sorted(_columns(rig.gfx, GREEN_SHADE)) == [237, 238, 239]
    assert ("250..312", 232 - bitmap8_width("250..312", 2), 195, 2, DARK_GRAY) in _texts(rig.gfx)


def test_gas_turning_valid_backfills_a_nan_newest_sample_once() -> None:
    rig = _Rig(reading=_WARMING, gas=[_NAN]).entered()
    assert rig.history.samples[3][-1] == MISSING

    rig.reader.reading = (20.1, 1013.0, 47.0, 250.0, "Stable")
    rig.display.render()
    rig.reader.reading = (20.1, 1013.0, 47.0, 260.0, "Stable")
    rig.display.render()
    assert rig.history.samples[3][-1] == _gas_sample(250.0)


def test_entering_while_valid_keeps_the_committed_sample() -> None:
    rig = _Rig(reading=(20.1, 1013.0, 47.0, 250.0, "Stable"), gas=[180.0, 170.0])
    rig.display.initialize()
    rig.display.deinitialize()
    rig.display.initialize()
    assert rig.history.samples[3][-1] == _gas_sample(180.0)


def test_reentry_after_turning_valid_elsewhere_backfills_a_nan_sample() -> None:
    rig = _Rig(reading=_WARMING, gas=[_NAN])
    rig.display.initialize()
    rig.display.deinitialize()

    rig.reader.reading = (20.1, 1013.0, 47.0, 250.0, "Stable")
    rig.display.initialize()
    assert rig.history.samples[3][-1] == _gas_sample(250.0)


def test_a_full_history_fed_by_the_reader_backfills_its_newest_gas_sample() -> None:
    rig = _Rig(reading=_WARMING, gas=[_NAN])
    for _ in range(_GRAPH_COLUMNS + 5):
        rig.history.tick()
    rig.entered()

    rig.reader.reading = (20.1, 1013.0, 47.0, 250.0, "Stable")
    rig.display.render()

    assert rig.history.samples[3][-1] == _gas_sample(250.0)
    assert rig.history.samples[3][-2] == MISSING
    assert sorted(_columns(rig.gfx, GREEN_SHADE)) == [239]


def test_a_history_shorter_than_a_graph_is_refused() -> None:
    gfx = FakePicoGraphics()
    badge_geom = clock_badge_boot.build_geometry(gfx, 1)
    geom, quadrant_layouts = sensors_boot.build_layout(gfx, 1, 500, badge_geom)
    history = SampleHistory(_Reader(_READING).read, sensors.encode_reading, capacity=118, ticks_per_commit=1)
    with pytest.raises(ValueError, match="fewer samples than a graph has columns"):
        sensors.Display(geom, quadrant_layouts, ClockBadge(badge_geom, lambda: 0), history, _BANDS)


# Redraw containment


def _churn(rig: _Rig, fake_ticks: list[int]) -> None:
    """Drive every kind of redraw: values, bands, ranges, commits, gas warm-up and the clock."""
    widest_samples = sensors.encode_reading((-88.8, -88.8, -88.8, -88.8, "Stable"))
    for reading in (
        (-99.9, 1100.0, 100.0, 50000.0, "Stable"),
        (-12.3, 963.0, 5.5, 75.3, "Stable"),
        _WARMING,
        (35.0, 1040.0, 99.9, 9999.0, "Stable"),
    ):
        rig.reader.reading = reading
        rig.history.commit_count += 1
        for i in range(len(widest_samples)):
            metric = rig.history.samples[i]
            metric[:-1] = metric[1:]
            metric[-1] = widest_samples[i]
        fake_ticks[0] += 60_000
        rig.clock.now_sec = utc_epoch(2027, 5, 30, 23, 59, 0)
        rig.display.render()


def test_every_text_stays_inside_the_cell_erased_for_it(fake_ticks) -> None:
    rig = _Rig()
    rig.display.initialize()
    _churn(rig, fake_ticks)

    assert texts_outside_their_erase(rig.gfx.calls) == []
    assert len(_texts(rig.gfx)) > 30


def test_redraws_after_the_first_frame_never_touch_the_badge_outside_its_cells(fake_ticks) -> None:
    rig = _Rig().entered()
    _churn(rig, fake_ticks)

    badge = circle_pixels(120, 120, rig.badge_geom.radius)
    for name, args, _pen in _draws(rig.gfx):
        if name == "rectangle":
            box = args
        elif name == "text":
            box = bitmap8_ink_box(*args)
        else:
            continue
        if any(rect_contains(cell, box) for cell in rig.badge_geom.cell_rects):
            continue
        x, y, w, h = box
        assert not any((px, py) in badge for px in range(x, x + w) for py in range(y, y + h)), (name, args)


# Lifecycle


_CHANGED_READING = (20.2, 1013.0, 47.0, 312.0, "Stable")


def _cut_short_reentry_at_a_quadrant(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered().display.deinitialize()
    fail_once(sensors.icons_p4, "draw_icon", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.initialize()
    return _Rig()


def _cut_short_reentry_at_the_badge_clock(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered().display.deinitialize()
    rig.clock.failures.append(MemoryError())
    with pytest.raises(MemoryError):
        rig.display.initialize()
    return _Rig()


def _cut_short_value_change(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered()
    rig.reader.reading = _CHANGED_READING
    fail_once(sensors, "_format_value", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.render()
    return _Rig(reading=_CHANGED_READING)


def _cut_short_commit(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered()
    rig.history.commit_count += 1
    fail_once(sensors, "_graph_axis", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.render()
    return _Rig()


def _cut_short_push(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered()
    rig.reader.reading = _CHANGED_READING
    fail_once(rig.gfx, "update", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.render()
    return _Rig(reading=_CHANGED_READING)


@pytest.mark.parametrize(
    "cut_short",
    [_cut_short_reentry_at_a_quadrant, _cut_short_reentry_at_the_badge_clock, _cut_short_value_change,
     _cut_short_commit, _cut_short_push],
    ids=["reentry-quadrant-icon", "reentry-badge-clock", "value-format", "commit-graph-axis", "value-push"],
)
def test_a_frame_cut_short_by_an_exception_is_redrawn_by_the_next_render_as_reentry_draws_it(
    cut_short, monkeypatch
) -> None:
    rig = _Rig()
    fresh = cut_short(rig, monkeypatch)

    rig.display.render()
    fresh.display.initialize()

    assert last_frame(rig.gfx.calls) == last_frame(fresh.gfx.calls)
    assert rig.gfx.calls[-1] == ("update", (), {})


def test_initialize_is_idempotent_and_reentry_repaints_everything() -> None:
    rig = _Rig()
    rig.display.initialize()
    first = list(rig.gfx.calls)

    rig.gfx.calls.clear()
    rig.display.initialize()
    assert rig.gfx.calls == []

    rig.display.deinitialize()
    rig.display.deinitialize()
    rig.display.initialize()
    assert rig.gfx.calls == first
