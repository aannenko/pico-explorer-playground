from __future__ import annotations

import time

import pytest

import displays.calendar as calendar
import displays.calendar_boot as calendar_boot
from displays.shared.palette import (
    BLACK,
    BLUE,
    BROWN,
    DARK_GRAY,
    GRAY,
    GREEN,
    PINK,
    RED,
    STREAM_BLUE,
    STREAM_BROWN,
    STREAM_COLORS,
    STREAM_GREEN,
    STREAM_PINK,
    STREAM_RED,
    STREAM_SKY,
    STREAM_YELLOW,
    WHITE,
    YELLOW,
)
from conftest import DST_END, DST_START, utc_epoch
from scheduling.event import create_event, Event
from services.time_service import TimeService

from _fakes import FakePicoGraphics, add_icon, assert_first_frame, bitmap8_width, circle_pixels
from displays.shared._icons_data import GLYPH_PRECIP

_BASE = time.mktime((2026, 6, 4, 0, 0, 0, 0, 0))  # Thursday
_DAY = 24 * 3600


def _at(hour: int, minute: int, second: int = 0, day: int = 0) -> int:
    return _BASE + day * _DAY + hour * 3600 + minute * 60 + second


_NOW = _at(9, 12)
_SLOT_COUNT = 7
_GLYPH_X = 50  # the glyph cell's left column
_RAIL_X = 57  # the rail's left column
_FIELD_X = 74
_TEXT_INSET = 4
_NOTE_GAP = 6
_LABEL_X = _FIELD_X + _TEXT_INSET
_FIELD_HEIGHT = 22


def _slot_y(slot: int) -> int:
    return 27 + 31 * slot


class _Raster:
    """A 240×240 ``PicoGraphics`` that paints: rectangles and circles fill with the current pen, as the firmware's
    do, and each text is recorded and painted as its ink box."""

    def __init__(self) -> None:
        self.pixels = [[None] * 240 for _ in range(240)]
        self.pen = None
        self.texts: list[tuple[str, int, int, int]] = []
        self.updates = 0

    def get_bounds(self) -> tuple[int, int]:
        return (240, 240)

    def set_pen(self, pen: int) -> None:
        self.pen = pen

    def clear(self) -> None:
        self.texts.clear()
        self.rectangle(0, 0, 240, 240)

    def rectangle(self, x: int, y: int, w: int, h: int) -> None:
        for row in range(max(y, 0), min(y + h, 240)):
            for col in range(max(x, 0), min(x + w, 240)):
                self.pixels[row][col] = self.pen

    def circle(self, x: int, y: int, r: int) -> None:
        for col, row in circle_pixels(x, y, r):
            if 0 <= col < 240 and 0 <= row < 240:
                self.pixels[row][col] = self.pen

    def text(self, text: str, x: int, y: int, *, scale: int) -> None:
        self.texts.append((text, x, y, self.pen))
        self.rectangle(x, y, bitmap8_width(text, scale), 7 * scale)

    def measure_text(self, text: str, scale: int) -> int:
        return bitmap8_width(text, scale)

    def update(self) -> None:
        self.updates += 1

    def at(self, x: int, y: int) -> int | None:
        return self.pixels[y][x]

    def body_texts(self) -> list[tuple[str, int, int, int]]:
        return [entry for entry in self.texts if entry[2] >= _slot_y(0)]

    def body_strings(self) -> list[str]:
        return [text for text, *_ in self.body_texts()]


def _ev(label: str, start: int, duration_min: int = 60, color_index: int = STREAM_SKY) -> Event:
    return create_event(label, start, duration_min * 60, color_index=color_index)


def _stream(events: list[Event]):  # -> (int) -> list[Event]
    return lambda now_utc: events


# Inked down its left column only, so the rail's columns fall in its transparent part.
_GLYPH = add_icon(8, 8, bytes([0x30, 0x00, 0x00, 0x00] * 8))
# Unlike any event's colour here, so a field drawn in its event's colour can't pass.
_FIELD_COLOR = STREAM_GREEN


def _display(
    *streams,
    now: int = _NOW,
    to_local=None,  # (int) -> int
    refresh_failed: list[bool] | None = None,
):
    """Each stream is a list of events or a getter, marked by ``_GLYPH`` on a ``_FIELD_COLOR`` field, or a
    ``(glyph, field colour index, events or getter)`` triple; local time is UTC unless ``to_local`` says otherwise,
    and no refresh has failed unless ``refresh_failed`` holds ``[True]``."""
    gfx = _Raster()
    geometry = calendar_boot.build_geometry(gfx, 1, 8, 8)
    clock = [now]
    failed = refresh_failed if refresh_failed is not None else [False]
    triples = []
    for stream in streams:
        glyph, color_index, stream = stream if isinstance(stream, tuple) else (_GLYPH, _FIELD_COLOR, stream)
        triples.append((glyph, color_index, _stream(stream) if isinstance(stream, list) else stream))
    display = calendar.Display(
        geometry,
        triples,
        get_utc_time=lambda: clock[0],
        to_local=to_local or (lambda utc_epoch: utc_epoch),
        get_refresh_failed=lambda: failed[0],
    )
    return display, gfx, clock


def _drawn(*streams, **kwargs) -> _Raster:
    display, gfx, _clock = _display(*streams, **kwargs)
    display.initialize()
    return gfx


def _right_x(text: str) -> int:
    return 240 - _TEXT_INSET - bitmap8_width(text, 2)


def _rain_agenda(panel, scale, failed):
    now = utc_epoch(2026, 11, 2, 13, 8, 0)
    events = [create_event("Heavy rain", now - 900, 3600, STREAM_RED),
              create_event("Drizzle", now + 1800, 600, STREAM_YELLOW),
              create_event("Showers", now + _DAY, 300, STREAM_YELLOW)]
    geom = calendar_boot.build_geometry(panel, scale, 8, 8)
    display = calendar.Display(geom, [(GLYPH_PRECIP, STREAM_BLUE, _stream(events))],
                               lambda: now, lambda utc: utc, lambda: failed)
    panel.calls.clear()
    display.initialize()
    return geom


@pytest.mark.parametrize(
    "failed,digests", [
        (False, ("8ec7227b5d6811962c4b", "6c47ca6ffad0fecd7453", "4e0287e1775596f6008e")),
        (True, ("21d45d858bf28bfc3f39", "d870c6c5fae07643ca4a", "70e7e27a7d7a2150b94d")),
    ], ids=["healthy", "warning"],
)
def test_calendar_first_frame_matches_explorer(failed, digests) -> None:
    panel = FakePicoGraphics()
    _rain_agenda(panel, 1, failed)
    assert_first_frame(panel, *digests)


@pytest.mark.parametrize("width,height,slots", [(480, 480, 7), (801, 541, 8)], ids=["square", "wide-odd"])
def test_scaled_calendar_paints_warning_rail_glyph_fields_and_progress(width, height, slots) -> None:
    panel = FakePicoGraphics(width, height)
    geom = _rain_agenda(panel, 2, True)
    assert geom.slot_count == slots
    assert ("circle", (width - 15, 20, 14), {}) in panel.calls
    assert ("text", ("!", width - 17, 6), {"scale": 4}) in panel.calls
    assert ("text", ("Mon 2 Nov", 150, 0), {"scale": 6}) in panel.calls

    field_width = width - 148
    elapsed = field_width // 4  # in progress for 900 of 3600 seconds
    rects = [args for op, args, _ in panel.calls if op == "rectangle"]
    for rect in ((114, 54, 4, height - 54), (114, 54, 4, 44), (108, 60, 4, 4),
                 (148, 54, field_width, 44), (148, 98, elapsed, 8), (148 + elapsed, 98, field_width - elapsed, 8)):
        assert rect in rects
    note_x = width - 8 - bitmap8_width("45m left", 4)
    label = "Heavy ra" if width == 480 else "Heavy rain"
    assert ("text", (label, 156, 62), {"scale": 4}) in panel.calls
    assert ("text", ("45m left", note_x, 62), {"scale": 4}) in panel.calls
    assert 156 + bitmap8_width(label, 4) + 12 <= note_x
    assert ("text", ("Tomorrow", 148, 186), {"scale": 4}) in panel.calls


def test_calendar_fits_at_inclusive_badge_slot_glyph_and_heading_boundaries() -> None:
    # Widest header=444px + 6px gap + inclusive 29px badge; two slots need 54+2*62-10 rows.
    def geometry(w=479, h=168, glyph_w=8, glyph_h=11):
        return calendar_boot.build_geometry(FakePicoGraphics(w, h), 2, glyph_w, glyph_h)

    assert geometry().slot_count == 2
    for settings in ({"w": 478}, {"h": 167}, {"glyph_h": 12}, {"glyph_w": 64}):
        with pytest.raises(RuntimeError, match="calendar geometry"):
            geometry(**settings)


def test_the_start_times_end_where_a_weekday_wider_than_a_time_would() -> None:
    class _WideWednesdayPanel(FakePicoGraphics):
        def measure_text(self, text: str, scale: int) -> int:
            return super().measure_text(text, scale) + (40 * scale if text == "Wed" else 0)

    geom = calendar_boot.build_geometry(_WideWednesdayPanel(), 1, 8, 8)

    assert geom.time_right == bitmap8_width("Wed", 2) + 80 > bitmap8_width("00:00", 2)


# ---------------------------------------------------------------------------
# Durations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sec, text",
    [
        (-30, "0m"), (0, "0m"), (1, "1m"), (60, "1m"), (61, "2m"), (59 * 60, "59m"), (59 * 60 + 1, "1h00"),
        (9 * 3600 + 48 * 60, "9h48"), (_DAY - 60, "23h59"), (_DAY, "1d00"), (2 * _DAY + 8 * 3600, "2d08"),
    ],
)
def test_durations_round_up_to_whole_minutes(sec, text):
    assert calendar._format_duration(sec) == text


# ---------------------------------------------------------------------------
# Lifecycle and cadence
# ---------------------------------------------------------------------------


class TestLifecycle:
    def test_initialize_draws_one_frame_and_is_idempotent(self):
        display, gfx, _clock = _display([_ev("RAIN", _at(11, 0))])

        display.initialize()
        display.initialize()

        assert gfx.updates == 1

    def test_reentry_draws_again(self):
        display, gfx, _clock = _display([_ev("RAIN", _at(11, 0))])

        display.initialize()
        display.deinitialize()
        display.initialize()

        assert gfx.updates == 2

    def test_a_redraw_that_raises_pins_no_events_and_retries_at_the_next_minute(self, fake_ticks):
        def raise_memory_error(*args, **kwargs) -> None:
            raise MemoryError

        display, gfx, _clock = _display([_ev("RAIN", _at(11, 0))], now=_at(9, 12, 20))
        gfx.measure_text = raise_memory_error

        with pytest.raises(MemoryError):
            display.initialize()

        assert display._visible == [()]
        fake_ticks[0] = 39_999
        display.render()
        assert gfx.updates == 0

    def test_a_failed_time_read_is_retried_a_minute_later(self, fake_ticks):
        reads = [0]

        def failing_utc_time() -> int:
            reads[0] += 1
            raise MemoryError

        gfx = _Raster()
        display = calendar.Display(
            calendar_boot.build_geometry(gfx, 1, 8, 8), [], get_utc_time=failing_utc_time,
            to_local=lambda utc_epoch: utc_epoch, get_refresh_failed=lambda: False,
        )
        with pytest.raises(MemoryError):
            display.initialize()

        fake_ticks[0] = 59_999
        display.render()
        assert reads[0] == 1
        fake_ticks[0] = 60_000
        with pytest.raises(MemoryError):
            display.render()
        assert reads[0] == 2

    def test_redraws_only_once_the_minute_changes(self, fake_ticks):
        display, gfx, clock = _display([_ev("RAIN", _at(11, 0))], now=_at(9, 12, 20))
        display.initialize()

        fake_ticks[0] = 39_999
        clock[0] = _at(9, 12, 59)
        display.render()
        assert gfx.updates == 1

        fake_ticks[0] = 40_000
        clock[0] = _at(9, 13)
        display.render()
        assert gfx.updates == 2
        assert ("09:13", 0, 0, WHITE) in gfx.texts
        assert ("in 1h47", _right_x("in 1h47"), _slot_y(0) + 4, BLACK) in gfx.texts

    @pytest.mark.parametrize(
        "width",
        [pytest.param(200, id="too wide a header"), pytest.param(230, id="no room for the badge")],
    )
    def test_a_header_and_badge_wider_than_the_panel_fail_at_construction(self, width):
        gfx = _Raster()
        gfx.get_bounds = lambda: (width, 240)

        with pytest.raises(RuntimeError, match="no room for header"):
            calendar_boot.build_geometry(gfx, 1, 8, 8)

    def test_too_few_slots_fail_at_construction(self):
        with pytest.raises(RuntimeError, match="no room for two slots"):
            calendar_boot.build_geometry(FakePicoGraphics(240, 56), 1, 8, 8)

    def test_geometry_sets_exactly_its_declared_fields(self):
        geom = calendar_boot.build_geometry(FakePicoGraphics(), 1, 8, 8)
        assert vars(geom).keys() == calendar.Geometry.__annotations__.keys()

    def test_narrower_glyphs_widen_the_field(self):
        gfx = _Raster()
        display = calendar.Display(
            calendar_boot.build_geometry(gfx, 1, 5, 5),
            [(add_icon(5, 5, bytes(13)), _FIELD_COLOR, _stream([_ev("RAIN", _at(16, 0), color_index=STREAM_YELLOW)]))],
            get_utc_time=lambda: _NOW, to_local=lambda utc_epoch: utc_epoch, get_refresh_failed=lambda: False,
        )

        display.initialize()

        # After the start times' right edge at 42: a 10-px glyph cell with 8 px either side.
        assert [gfx.at(67, _slot_y(0) + 2), gfx.at(68, _slot_y(0) + 2)] == [BLACK, GREEN]


# ---------------------------------------------------------------------------
# Header and rail
# ---------------------------------------------------------------------------


class TestFrame:
    def test_header_shows_time_in_white_and_date_in_gray_at_a_fixed_x(self):
        gfx = _drawn([])

        assert ("09:12", 0, 0, WHITE) in gfx.texts
        assert ("Thu 4 Jun", 75, 0, GRAY) in gfx.texts

    def test_empty_agenda_is_the_rail_alone(self):
        gfx = _drawn([], [])

        assert gfx.body_texts() == []
        assert all(gfx.at(x, y) == DARK_GRAY for x in (_RAIL_X, _RAIL_X + 1) for y in range(27, 240))
        assert [gfx.at(x, 100) for x in (_RAIL_X - 1, _RAIL_X + 2, 150)] == [BLACK, BLACK, BLACK]
        assert gfx.at(_RAIL_X, 26) == BLACK

    def test_rail_runs_on_beside_a_day_header(self):
        gfx = _drawn([_ev("PAPER", _at(8, 0, day=1))])

        assert ("Tomorrow", _FIELD_X, _slot_y(0) + 4, GRAY) in gfx.texts
        assert all(gfx.at(_RAIL_X, y) == DARK_GRAY for y in range(_slot_y(0), _slot_y(1)))


# ---------------------------------------------------------------------------
# A failing stream
# ---------------------------------------------------------------------------

_BADGE_X = 232  # the badge's centre
_BADGE_Y = 10
_BADGE_R = 7


def _failing_stream(now_utc: int) -> list[Event]:
    raise MemoryError


class TestFailingStream:
    def test_the_other_streams_are_drawn_under_a_red_date_and_a_badge(self, capsys):
        display, gfx, _clock = _display([_ev("RAIN", _at(11, 0))], _failing_stream, [_ev("UV", _at(12, 0))])

        display.initialize()

        assert gfx.updates == 1
        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["RAIN", "UV"]
        assert ("Thu 4 Jun", 75, 0, RED) in gfx.texts
        assert ("!", 231, 3, WHITE) in gfx.texts
        assert {gfx.at(x, y) for x, y in circle_pixels(_BADGE_X, _BADGE_Y, _BADGE_R)} == {RED, WHITE}
        assert display._visible == [(), (), ()]
        assert "[calendar] stream err:" in capsys.readouterr().out

    def test_the_mark_clears_once_every_stream_reads_again(self, fake_ticks):
        reads = [0]

        def flaky_stream(now_utc: int) -> list[Event]:
            reads[0] += 1
            if reads[0] == 1:
                raise MemoryError
            return [_ev("PAPER", _at(10, 0))]

        display, gfx, clock = _display([_ev("RAIN", _at(11, 0))], flaky_stream, now=_at(9, 12, 20))
        display.initialize()
        fake_ticks[0] = 40_000
        clock[0] = _at(9, 13)
        display.render()

        assert gfx.updates == 2
        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["PAPER", "RAIN"]
        assert ("Thu 4 Jun", 75, 0, GRAY) in gfx.texts
        assert gfx.at(_BADGE_X, _BADGE_Y) == BLACK

    def test_the_badge_clears_the_widest_date_by_a_character_gap(self):
        gfx = _drawn(_failing_stream, now=time.mktime((2028, 3, 20, 9, 12, 0, 0, 0)))

        assert ("Mon 20 Mar", 75, 0, RED) in gfx.texts
        badge_left = min(x for x, _y in circle_pixels(_BADGE_X, _BADGE_Y, _BADGE_R))
        assert badge_left - (75 + bitmap8_width("Mon 20 Mar", 3)) == 3

    def test_a_failed_refresh_marks_the_frame_over_every_streams_events(self, fake_ticks):
        failed = [True]
        display, gfx, clock = _display(
            [_ev("RAIN", _at(11, 0))], [_ev("UV", _at(12, 0))], now=_at(9, 12, 20), refresh_failed=failed
        )

        display.initialize()

        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["RAIN", "UV"]
        assert ("Thu 4 Jun", 75, 0, RED) in gfx.texts
        assert ("!", 231, 3, WHITE) in gfx.texts

        failed[0] = False
        fake_ticks[0] = 40_000
        clock[0] = _at(9, 13)
        display.render()

        assert ("Thu 4 Jun", 75, 0, GRAY) in gfx.texts
        assert gfx.at(_BADGE_X, _BADGE_Y) == BLACK


# ---------------------------------------------------------------------------
# Slots
# ---------------------------------------------------------------------------


class TestSlots:
    def test_an_upcoming_event_fills_its_streams_field_beside_a_glyph_in_its_colour(self):
        gfx = _drawn([_ev("RAIN", _at(16, 0), color_index=STREAM_RED)])
        y = _slot_y(0)

        field = [gfx.at(_FIELD_X - 1, y + 2), gfx.at(_FIELD_X, y), gfx.at(_FIELD_X, y + 21), gfx.at(239, y + 21)]
        assert field == [BLACK, GREEN, GREEN, GREEN]
        assert gfx.at(_FIELD_X, y + 22) == BLACK
        # The 16-px glyph is centred in the field's 22 rows: its left column, from row 3 to row 18.
        glyph_column = [gfx.at(x, y + row) for x in (_GLYPH_X, _GLYPH_X + 1) for row in range(3, 19)]
        assert glyph_column == [RED] * 32
        assert [gfx.at(_GLYPH_X, y + 2), gfx.at(_GLYPH_X, y + 19), gfx.at(_GLYPH_X + 2, y + 10)] == [BLACK] * 3
        assert ("16:00", 42 - bitmap8_width("16:00", 2), y + 4, GRAY) in gfx.texts
        # Black on the green field, where white would suit the event's red.
        assert ("RAIN", _LABEL_X, y + 4, BLACK) in gfx.texts
        assert ("in 6h48", _right_x("in 6h48"), y + 4, BLACK) in gfx.texts

    def test_the_rail_breaks_beside_a_field_and_runs_on_between_fields(self):
        gfx = _drawn([_ev("RAIN", _at(16, 0))])
        y = _slot_y(0)

        rail = (_RAIL_X, _RAIL_X + 1)
        assert all(gfx.at(x, row) == BLACK for x in rail for row in range(y, y + 22))
        assert all(gfx.at(x, row) == DARK_GRAY for x in rail for row in range(y + 22, y + 31))

    def test_each_event_shows_its_streams_glyph(self):
        right_glyph = add_icon(8, 8, bytes([0x00, 0x00, 0x00, 0x03] * 8))
        gfx = _drawn(
            [_ev("LEFT", _at(10, 0), color_index=STREAM_YELLOW)],
            (right_glyph, _FIELD_COLOR, [_ev("RIGHT", _at(11, 0), color_index=STREAM_BROWN)]),
        )

        assert [gfx.at(_GLYPH_X, _slot_y(0) + 10), gfx.at(_GLYPH_X + 15, _slot_y(0) + 10)] == [YELLOW, BLACK]
        assert [gfx.at(_GLYPH_X, _slot_y(1) + 10), gfx.at(_GLYPH_X + 15, _slot_y(1) + 10)] == [BLACK, BROWN]

    def test_each_field_takes_its_streams_colour_under_text_that_contrasts_with_it(self):
        gfx = _drawn(
            (_GLYPH, STREAM_GREEN, [_ev("BIO", _at(11, 0), color_index=STREAM_BROWN)]),
            (_GLYPH, STREAM_BLUE, [_ev("RAIN", _at(10, 0), color_index=STREAM_YELLOW)]),
        )

        # Per slot: the field's left edge beside the label, and the label's and the note's ink, all as drawn last.
        def slot_pixels(slot: int, note: str) -> list[int | None]:
            y = _slot_y(slot)
            return [gfx.at(_FIELD_X, y + 10), gfx.at(_LABEL_X, y + 5), gfx.at(_right_x(note), y + 5)]

        assert slot_pixels(0, "in 48m") == [BLUE, WHITE, WHITE]
        assert slot_pixels(1, "in 1h48") == [GREEN, BLACK, BLACK]

    def test_a_glyph_smaller_than_its_cell_is_centred_on_the_rail(self):
        gfx = _drawn(
            (
                add_icon(3, 2, bytes([0x33, 0x33, 0x33])),
                _FIELD_COLOR,
                [_ev("RAIN", _at(16, 0), color_index=STREAM_YELLOW)],
            )
        )
        y = _slot_y(0)

        # 6 by 4 px: three columns either side of the rail's middle, rows 9 to 12 of the field's 22.
        assert all(gfx.at(x, y + row) == YELLOW for x in range(_RAIL_X - 2, _RAIL_X + 4) for row in range(9, 13))
        around = [(_RAIL_X - 3, 10), (_RAIL_X + 4, 10), (_RAIL_X, 8), (_RAIL_X, 13)]
        assert [gfx.at(x, y + row) for x, row in around] == [BLACK] * 4

    def test_slots_follow_one_another_at_a_fixed_pitch(self):
        gfx = _drawn([_ev("A", _at(10, 0)), _ev("B", _at(11, 0)), _ev("C", _at(12, 0))])

        assert [(text, y) for text, x, y, _pen in gfx.body_texts() if x == _LABEL_X] == [
            ("A", _slot_y(0) + 4), ("B", _slot_y(1) + 4), ("C", _slot_y(2) + 4)
        ]
        assert [gfx.at(100, _slot_y(1) - 1), gfx.at(100, _slot_y(1))] == [BLACK, GREEN]

    def test_an_event_in_progress_has_a_progress_bar_under_its_field(self):
        gfx = _drawn((_GLYPH, STREAM_PINK, [_ev("BIO", _at(8, 0), 120, STREAM_BROWN)]))
        y = _slot_y(0)
        # 72 of 120 minutes gone: 99 of the field's 166 px.
        elapsed_end = _FIELD_X + 99

        assert [gfx.at(_FIELD_X, y + 21), gfx.at(100, y + 21)] == [PINK, PINK]
        assert all(gfx.at(x, y + row) == WHITE for x in (_FIELD_X, elapsed_end - 1) for row in range(22, 26))
        assert all(gfx.at(x, y + row) == DARK_GRAY for x in (elapsed_end, 239) for row in range(22, 26))
        assert gfx.at(_FIELD_X, y + 26) == BLACK
        assert ("08:00", 0, y + 4, WHITE) in gfx.texts
        assert ("BIO", _LABEL_X, y + 4, BLACK) in gfx.texts
        assert ("48m left", _right_x("48m left"), y + 4, BLACK) in gfx.texts

    def test_events_in_progress_come_first_in_start_order_across_streams(self):
        gfx = _drawn(
            [_ev("BIO", _at(8, 0), 120, STREAM_BROWN), _ev("PLAST", _at(10, 0), 60, STREAM_YELLOW)],
            [_ev("GRASS", _at(7, 0), 12 * 60, STREAM_RED), _ev("UV", _at(11, 0), 300, STREAM_RED)],
        )

        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["GRASS", "BIO", "PLAST", "UV"]
        assert [gfx.at(_FIELD_X, _slot_y(slot) + 22) for slot in range(4)] == [WHITE, WHITE, BLACK, BLACK]

    def test_events_starting_together_keep_their_streams_order(self):
        gfx = _drawn([_ev("FIRST", _at(10, 0))], [_ev("SECOND", _at(10, 0))])

        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["FIRST", "SECOND"]

    def test_an_event_in_progress_outlives_a_later_one_that_ended(self):
        gfx = _drawn([_ev("LONG", _at(8, 0), 180), _ev("SHORT", _at(8, 30), 30), _ev("NEXT", _at(10, 0))])

        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["LONG", "NEXT"]

    def test_a_zero_duration_event_starting_now_is_upcoming(self):
        gfx = _drawn([_ev("NOW", _NOW, 0)])

        assert ("in 0m", _right_x("in 0m"), _slot_y(0) + 4, BLACK) in gfx.texts
        assert gfx.at(_FIELD_X, _slot_y(0) + 22) == BLACK

    def test_a_colour_index_past_the_palette_takes_its_last_colour(self):
        events = [_ev("ODD", _at(10, 0), color_index=len(STREAM_COLORS) + 3)]
        gfx = _drawn((_GLYPH, len(STREAM_COLORS) + 5, events))

        assert [gfx.at(_GLYPH_X, _slot_y(0) + 10), gfx.at(100, _slot_y(0) + 2)] == [STREAM_COLORS[-1]] * 2

    def test_events_beyond_the_last_slot_are_not_shown(self):
        gfx = _drawn([_ev(str(i), _at(10 + i, 0)) for i in range(_SLOT_COUNT + 2)])

        labels = [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X]
        assert labels == [str(i) for i in range(_SLOT_COUNT)]

    @pytest.mark.parametrize(
        "event, label_end",
        [
            pytest.param(
                _ev("PLASTIC+METAL", _at(9, 0), 120, STREAM_YELLOW), _right_x("1h48 left") - _NOTE_GAP,
                id="before the time left",
            ),
            pytest.param(_ev("PLASTIC AND METAL WASTE", _at(8, 0, day=1)), 240 - _TEXT_INSET, id="without a note"),
        ],
    )
    def test_a_long_label_is_cut_to_end_before_its_note_or_else_the_field_inset(self, event, label_end):
        gfx = _drawn([event])

        label = next(text for text, x, *_ in gfx.body_texts() if x == _LABEL_X)
        assert event.label.startswith(label)
        next_prefix = event.label[:len(label) + 1]
        assert _LABEL_X + bitmap8_width(label, 2) <= label_end < _LABEL_X + bitmap8_width(next_prefix, 2)

    def test_an_event_ending_now_is_gone_until_the_clock_steps_back_before_its_end(self, fake_ticks):
        display, gfx, clock = _display([_ev("DONE", _at(8, 0), 72), _ev("NEXT", _at(10, 0))])
        display.initialize()
        assert "DONE" not in gfx.body_strings()

        clock[0] = _at(9, 0)
        fake_ticks[0] = 60_000
        display.render()

        assert "DONE" in gfx.body_strings()


# ---------------------------------------------------------------------------
# Day headers
# ---------------------------------------------------------------------------


class TestDayHeaders:
    def test_a_later_days_first_event_follows_its_day_header(self):
        gfx = _drawn([_ev("RAIN", _at(14, 0)), _ev("PLAST", _at(8, 0, day=1)), _ev("BIO", _at(9, 0, day=1)),
                      _ev("MIXED", _at(8, 0, day=6))])

        assert [(text, y) for text, x, y, _pen in gfx.body_texts() if x in (_FIELD_X, _LABEL_X)] == [
            ("RAIN", _slot_y(0) + 4),
            ("Tomorrow", _slot_y(1) + 4),
            ("PLAST", _slot_y(2) + 4),
            ("BIO", _slot_y(3) + 4),
            ("Wed 10 Jun", _slot_y(4) + 4),
            ("MIXED", _slot_y(5) + 4),
        ]

    def test_later_days_have_no_note(self):
        gfx = _drawn([_ev("PLAST", _at(8, 0, day=1))])

        assert gfx.body_strings() == ["Tomorrow", "PLAST", "08:00"]

    def test_no_day_header_in_the_last_slot(self):
        today = [_ev(str(i), _at(10 + i, 0)) for i in range(_SLOT_COUNT - 1)]
        gfx = _drawn(today + [_ev("PLAST", _at(8, 0, day=1))])

        assert "Tomorrow" not in gfx.body_strings()
        assert "PLAST" not in gfx.body_strings()

    def test_an_event_in_progress_since_before_today_shows_its_weekday_and_no_day_header(self):
        gfx = _drawn([_ev("BIRCH", _at(6, 0, day=-1), 3 * 24 * 60, STREAM_RED)])

        assert gfx.body_strings() == ["BIRCH", "1d20 left", "Wed"]
        assert ("BIRCH", _LABEL_X, _slot_y(0) + 4, BLACK) in gfx.texts
        assert ("Wed", 42 - bitmap8_width("Wed", 2), _slot_y(0) + 4, WHITE) in gfx.texts


# ---------------------------------------------------------------------------
# Time frames: order and timing in UTC, drawing in local time
# ---------------------------------------------------------------------------


def _cet() -> TimeService:
    return TimeService(
        tz_offset_hours=1, dst_start_rule=DST_START, dst_end_rule=DST_END, dst_offset_hours=1, get_time=lambda: 0
    )


def _cet_drawn(now_utc: int, *events: Event) -> _Raster:
    display, gfx, _clock = _display(list(events), now=now_utc, to_local=_cet().to_local)
    display.initialize()
    return gfx


class TestTimeFrames:
    def test_a_start_across_the_spring_forward_is_an_hour_away_at_its_local_time(self):
        # 01:30 CET, then 03:30 CEST an hour later.
        gfx = _cet_drawn(utc_epoch(2026, 3, 29, 0, 30, 0), _ev("RAIN", utc_epoch(2026, 3, 29, 1, 30, 0)))

        assert "03:30" in gfx.body_strings()
        assert "in 1h00" in gfx.body_strings()

    def test_an_event_across_the_fall_back_shows_its_local_start_and_real_progress(self):
        # From 02:00 CEST to 04:00 CET, three real hours; now 02:30 CET, half way.
        gfx = _cet_drawn(utc_epoch(2026, 10, 25, 1, 30, 0), _ev("RAIN", utc_epoch(2026, 10, 25, 0, 0, 0), 180))
        y = _slot_y(0)

        assert ("02:00", 0, y + 4, WHITE) in gfx.texts
        assert "1h30 left" in gfx.body_strings()
        assert [gfx.at(_FIELD_X + 82, y + 22), gfx.at(_FIELD_X + 83, y + 22)] == [WHITE, DARK_GRAY]

    def test_an_event_in_the_repeated_hours_second_pass_is_upcoming_during_the_first(self):
        # Now 02:45 CEST; the event starts at 02:30 CET, 45 minutes later.
        gfx = _cet_drawn(utc_epoch(2026, 10, 25, 0, 45, 0), _ev("RAIN", utc_epoch(2026, 10, 25, 1, 30, 0)))

        assert ("02:30", 42 - bitmap8_width("02:30", 2), _slot_y(0) + 4, GRAY) in gfx.texts
        assert "in 45m" in gfx.body_strings()

    def test_events_across_the_fall_back_keep_their_real_order(self):
        # Now 02:15 CEST: LATER starts at 02:30 CET, after EARLIER at 02:45 CEST, though its wall time is earlier.
        display, gfx, _clock = _display(
            [_ev("LATER", utc_epoch(2026, 10, 25, 1, 30, 0))],
            [_ev("EARLIER", utc_epoch(2026, 10, 25, 0, 45, 0))],
            now=utc_epoch(2026, 10, 25, 0, 15, 0),
            to_local=_cet().to_local,
        )
        display.initialize()

        assert [text for text, x, *_ in gfx.body_texts() if x == _LABEL_X] == ["EARLIER", "LATER"]

    def test_days_are_local_dates(self):
        # 23:30 CET on Thursday 8 Jan, and an event at 00:30 CET, still 8 Jan in UTC.
        gfx = _cet_drawn(utc_epoch(2026, 1, 8, 22, 30, 0), _ev("BIO", utc_epoch(2026, 1, 8, 23, 30, 0)))

        assert gfx.body_strings() == ["Tomorrow", "BIO", "00:30"]
        assert ("23:30", 0, 0, WHITE) in gfx.texts

    def test_today_is_the_local_date(self):
        # 00:30 CET on Friday 9 Jan, still Thursday in UTC: an event at 08:00 CET is today's.
        gfx = _cet_drawn(utc_epoch(2026, 1, 8, 23, 30, 0), _ev("BIO", utc_epoch(2026, 1, 9, 7, 0, 0)))

        assert gfx.body_strings() == ["BIO", "in 7h30", "08:00"]

    def test_an_event_in_progress_since_after_local_midnight_shows_its_start_time(self):
        # Since 00:10 CET on Friday 9 Jan, Thursday in UTC.
        gfx = _cet_drawn(utc_epoch(2026, 1, 8, 23, 30, 0), _ev("BIO", utc_epoch(2026, 1, 8, 23, 10, 0), 120))

        assert ("00:10", 42 - bitmap8_width("00:10", 2), _slot_y(0) + 4, WHITE) in gfx.texts

    def test_an_event_starting_at_the_horizon_real_time_from_now_is_not_shown(self):
        gfx = _cet_drawn(_NOW, _ev("NEAR", _NOW + calendar.HORIZON_SEC - 1), _ev("FAR", _NOW + calendar.HORIZON_SEC))

        assert "NEAR" in gfx.body_strings()
        assert "FAR" not in gfx.body_strings()

    def test_redraws_as_each_local_minute_starts(self, fake_ticks):
        # Local time runs 30 s ahead of UTC: at 09:12:10 UTC the local minute ends in 20 s.
        display, gfx, clock = _display([], now=_at(9, 12, 10), to_local=lambda utc_epoch: utc_epoch + 30)
        display.initialize()

        fake_ticks[0] = 19_999
        display.render()
        assert gfx.updates == 1

        fake_ticks[0] = 20_000
        display.render()
        assert gfx.updates == 2