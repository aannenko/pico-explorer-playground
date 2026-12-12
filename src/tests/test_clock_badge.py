from __future__ import annotations

import pytest

from displays.shared import clock_badge, clock_badge_boot
from displays.shared.clock_badge import ClockBadge
from displays.shared.palette import BLACK, DARK_GRAY, GRAY, WHITE

from _fakes import FakePicoGraphics, circle_pixels, texts_outside_their_erase
from conftest import utc_epoch

_MONDAY_1308 = utc_epoch(2026, 11, 2, 13, 8, 0)


class _Clock:
    def __init__(self, now: int) -> None:
        self.now_sec = now
        self.reads = 0

    def now(self) -> int:
        self.reads += 1
        return self.now_sec


def _badge(now: int = _MONDAY_1308) -> tuple[ClockBadge, FakePicoGraphics, _Clock]:
    gfx = FakePicoGraphics()
    clock = _Clock(now)
    badge = ClockBadge(clock_badge_boot.build_geometry(gfx, 1), clock.now)
    gfx.calls.clear()
    return badge, gfx, clock


def _painted(gfx: FakePicoGraphics) -> list[tuple]:
    """Each draw as ``(name, *args, pen)``."""
    pen = None
    painted = []
    for name, args, _kwargs in gfx.calls:
        if name == "set_pen":
            pen = args[0]
        elif name in ("circle", "rectangle", "text"):
            painted.append((name, *args, pen))
    return painted


def test_format_badge() -> None:
    assert clock_badge._format_badge(_MONDAY_1308) == ("Mon", "13:08", "2 Nov")
    assert clock_badge._format_badge(utc_epoch(2027, 3, 28, 0, 5, 59)) == ("Sun", "00:05", "28 Mar")
    assert clock_badge._format_badge(utc_epoch(2027, 5, 30, 23, 59, 0)) == ("Sun", "23:59", "30 May")


@pytest.mark.parametrize(
    "month, mday, weekday, date",
    [
        (1, 3, "Mon", "3 Jan"), (2, 1, "Tue", "1 Feb"), (3, 1, "Wed", "1 Mar"), (4, 6, "Thu", "6 Apr"),
        (5, 5, "Fri", "5 May"), (6, 3, "Sat", "3 Jun"), (7, 2, "Sun", "2 Jul"), (8, 1, "Tue", "1 Aug"),
        (9, 6, "Wed", "6 Sep"), (10, 5, "Thu", "5 Oct"), (11, 3, "Fri", "3 Nov"), (12, 2, "Sat", "2 Dec"),
    ],
)
def test_format_badge_names_every_month_and_weekday(month: int, mday: int, weekday: str, date: str) -> None:
    assert clock_badge._format_badge(utc_epoch(2028, month, mday, 12, 0, 0)) == (weekday, "12:00", date)


def test_geometry_matches_the_approved_design() -> None:
    geom = clock_badge_boot.build_geometry(FakePicoGraphics(), 1)
    assert vars(geom).keys() == clock_badge.Geometry.__annotations__.keys()
    assert (geom.x_center, geom.y_center, geom.radius, geom.ring_width, geom.border_width) == (120, 120, 54, 2, 2)
    assert geom.cell_rects == ((105, 87, 30, 14), (89, 109, 63, 21), (91, 138, 58, 16))
    assert geom.cell_scales == (2, 3, 2)


def test_cell_rects_stay_inside_the_ring_with_five_pixels_to_spare() -> None:
    geom = clock_badge_boot.build_geometry(FakePicoGraphics(), 1)
    inner_r = geom.radius - geom.border_width - geom.ring_width

    def margin_pixels(rect: tuple[int, int, int, int]) -> set[tuple[int, int]]:
        x, y, w, h = rect
        return {(px, py) for px in range(x - 1, x + w + 1) for py in range(y - 1, y + h + 1)}

    inside = circle_pixels(120, 120, inner_r - 5)
    assert all(margin_pixels(rect) <= inside for rect in geom.cell_rects)
    smaller = circle_pixels(120, 120, inner_r - 6)
    assert not all(margin_pixels(rect) <= smaller for rect in geom.cell_rects)


def test_draw_paints_the_ring_and_the_current_time_at_once(fake_ticks) -> None:
    badge, gfx, clock = _badge()

    badge.draw()

    assert _painted(gfx)[:3] == [("circle", 120, 120, 54, BLACK), ("circle", 120, 120, 52, DARK_GRAY),
                                 ("circle", 120, 120, 50, BLACK)]
    assert [entry for entry in _painted(gfx) if entry[0] == "text"] == [
        ("text", "Mon", 105, 87, GRAY), ("text", "13:08", 90, 109, WHITE), ("text", "2 Nov", 97, 138, GRAY)
    ]
    assert clock.reads == 1
    assert not any(name in ("set_font", "update") for name, _args, _kwargs in gfx.calls)


def test_draw_rewrites_texts_already_shown(fake_ticks) -> None:
    badge, gfx, _clock = _badge()
    badge.draw()
    gfx.calls.clear()

    badge.draw()

    assert [entry[1] for entry in _painted(gfx) if entry[0] == "text"] == ["Mon", "13:08", "2 Nov"]


def test_every_weekday_date_and_time_stays_inside_the_cell_erased_for_it(fake_ticks) -> None:
    badge, gfx, clock = _badge()
    # The weekday and date change daily, the time each minute; each is shown in its own cell.
    for day in range(366):
        clock.now_sec = utc_epoch(2028, 1, 1, 23, 59, 0) + day * 86400
        badge.draw()
    for minute in range(1440):
        clock.now_sec = utc_epoch(2028, 2, 29, 0, 0, 0) + minute * 60
        badge.draw()

    assert texts_outside_their_erase(gfx.calls) == []


def test_write_clock_reads_the_clock_only_once_a_minute_boundary_passes(fake_ticks) -> None:
    fake_ticks[0] = 0
    badge, gfx, clock = _badge(now=_MONDAY_1308 + 30)
    badge.draw()
    gfx.calls.clear()

    fake_ticks[0] = 29_000
    clock.now_sec = _MONDAY_1308 + 59
    assert badge.write_clock() is False
    assert clock.reads == 1

    fake_ticks[0] = 30_000
    clock.now_sec = _MONDAY_1308 + 60
    assert badge.write_clock() is True
    assert clock.reads == 2
    assert [entry for entry in _painted(gfx) if entry[0] == "text"] == [("text", "13:09", 90, 109, WHITE)]


def test_write_clock_turns_the_date_at_midnight(fake_ticks) -> None:
    fake_ticks[0] = 0
    badge, gfx, clock = _badge(now=utc_epoch(2026, 11, 1, 23, 59, 0))
    badge.draw()
    gfx.calls.clear()

    fake_ticks[0] = 60_000
    clock.now_sec = utc_epoch(2026, 11, 2, 0, 0, 0)
    badge.write_clock()

    assert [entry[1] for entry in _painted(gfx) if entry[0] == "text"] == ["Mon", "00:00", "2 Nov"]


def _failing_once(function):  # (callable) -> callable
    failures = [MemoryError()]

    def failing(*args, **kwargs):
        if failures:
            raise failures.pop()
        return function(*args, **kwargs)

    return failing


@pytest.mark.parametrize("failing", ["format", "text"])
def test_write_clock_retries_a_failed_minute_at_once(fake_ticks, monkeypatch, failing: str) -> None:
    fake_ticks[0] = 0
    badge, gfx, clock = _badge()
    badge.draw()
    fake_ticks[0] = 60_000
    clock.now_sec = _MONDAY_1308 + 60
    if failing == "format":
        monkeypatch.setattr(clock_badge, "_format_badge", _failing_once(clock_badge._format_badge))
    else:
        monkeypatch.setattr(gfx, "text", _failing_once(gfx.text))
    with pytest.raises(MemoryError):
        badge.write_clock()
    gfx.calls.clear()

    assert badge.write_clock() is True
    assert [entry for entry in _painted(gfx) if entry[0] == "text"] == [("text", "13:09", 90, 109, WHITE)]
