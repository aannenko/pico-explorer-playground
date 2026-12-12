from __future__ import annotations

import math

import pytest

import displays.countdown as countdown
from displays.countdown import DURATIONS_SEC, Display
from displays.countdown_boot import build_geometry
from displays.shared import clock_badge_boot
from displays.shared.clock_badge import ClockBadge
from displays.shared.palette import BLACK, DARK_GRAY, GRAY, ORANGE, WHITE
from services.countdown_timer import DONE, INITIAL, PAUSED, RUNNING, CountdownTimer

from _fakes import (
    FakePicoGraphics,
    assert_first_frame,
    bitmap8_width,
    circle_pixels,
    polygon_pixels,
    texts_outside_their_erase,
)
from conftest import utc_epoch

_START_SEC = 1000
_TOTAL_SEC = 2 * 3600
# The default 2-hour countdown clears one of the ring's 120 segments a minute.
_SEGMENT_SEC = _TOTAL_SEC // 120
_MONDAY_1308 = utc_epoch(2026, 11, 2, 13, 8, 0)
# How far from a segment boundary a ring pixel may take either side's colour: polygon vertices round by up to half a
# pixel, and the firmware's spans include both ends.
_BOUNDARY_TOLERANCE_PX = 1.5


class _Rig:
    """A Countdown view of the default 2-hour countdown on a ``size`` panel at ``scale``, its timer's clock at
    ``_START_SEC``; a ``badge_radius`` above the badge's own widens the badge, and so the ring."""

    def __init__(self, size: int = 240, scale: int = 1, badge_radius: int | None = None) -> None:
        self.gfx = FakePicoGraphics(size, size)
        self.badge_geom = clock_badge_boot.build_geometry(self.gfx, scale)
        if badge_radius is not None:
            self.badge_geom.radius = badge_radius
        self.geom = build_geometry(self.gfx, scale, self.badge_geom)
        self.now_sec = _START_SEC
        self.timer = CountdownTimer(get_time=lambda: self.now_sec)
        self.local_now_sec = _MONDAY_1308
        self.local_failures: list[Exception] = []
        self.display = Display(self.geom, ClockBadge(self.badge_geom, self.local_time), self.timer)
        self.gfx.calls.clear()

    def local_time(self) -> int:
        if self.local_failures:
            raise self.local_failures.pop()
        return self.local_now_sec

    def entered(self) -> _Rig:
        self.display.initialize()
        return self

    def started(self, elapsed_sec: int = 0) -> _Rig:
        self.timer.start()
        self.now_sec += elapsed_sec
        return self

    def take_calls(self) -> list[tuple[str, tuple, dict]]:
        calls = list(self.gfx.calls)
        self.gfx.calls.clear()
        return calls


def _rig_in(state: int, elapsed_sec: int = 600) -> _Rig:
    """An entered rig whose countdown was driven to ``state``, ``elapsed_sec`` in unless INITIAL or DONE, with its
    record cleared."""
    rig = _Rig().entered()
    if state != INITIAL:
        rig.display.on_button_a()
        rig.now_sec += _TOTAL_SEC if state == DONE else elapsed_sec
        if state == PAUSED:
            rig.display.on_button_a()
        elif state == DONE:
            rig.timer._tick()
        rig.display.render()
    assert rig.timer.state == state
    rig.gfx.calls.clear()
    return rig


def _painted(calls: list[tuple[str, tuple, dict]]) -> list[tuple]:
    """Each draw as ``(name, *args, pen)``; a polygon's args are its points."""
    pen = None
    painted = []
    for name, args, _kwargs in calls:
        if name == "set_pen":
            pen = args[0]
        elif name not in ("measure_text", "update"):
            painted.append((name, *args, pen))
    return painted


def _texts(calls: list[tuple[str, tuple, dict]]) -> list[tuple[str, int, int, int]]:
    """Each text drawn as ``(text, x, y, pen)``."""
    return [entry[1:] for entry in _painted(calls) if entry[0] == "text"]


def _corner_texts(rig: _Rig, calls: list[tuple[str, tuple, dict]]) -> set[tuple[str, int, int, int]]:
    """The texts drawn in the corner cells, leaving out the badge's."""
    return {entry for entry in _texts(calls) if entry[2] in (rig.geom.label_rect[1], rig.geom.elapsed_rect[1])}


def _updates(calls: list[tuple[str, tuple, dict]]) -> int:
    return sum(1 for name, _args, _kwargs in calls if name == "update")


def _right(text: str) -> int:
    """Where large ``text`` starts, right-aligned a margin in from the right edge."""
    return 232 - bitmap8_width(text, 3)


class _Raster:
    """The pens that ``calls`` leave on a ``width`` x ``height`` panel: clears, rectangles, circles and polygons fill
    as the firmware's do; texts are left out.  ``polygon_pixels`` holds every pixel any polygon painted."""

    def __init__(self, calls: list[tuple[str, tuple, dict]], width: int, height: int) -> None:
        self.background = None
        self.pixels: dict[tuple[int, int], int] = {}
        self.polygon_pixels: set[tuple[int, int]] = set()
        pen = None
        for name, args, _kwargs in calls:
            if name == "set_pen":
                pen = args[0]
            elif name == "clear":
                self.background = pen
                self.pixels.clear()
            elif name == "rectangle":
                x, y, w, h = args
                self.pixels.update(((col, row), pen) for col in range(x, x + w) for row in range(y, y + h))
            elif name == "circle":
                self.pixels.update((pixel, pen) for pixel in circle_pixels(*args))
            elif name == "polygon":
                painted = polygon_pixels(args[0], width, height)
                self.polygon_pixels |= painted
                self.pixels.update((pixel, pen) for pixel in painted)

    def at(self, pixel: tuple[int, int]) -> int | None:
        return self.pixels.get(pixel, self.background)


def _ring_faults(rig: _Rig, cleared_count: int) -> list[tuple[str, tuple[int, int]]]:
    """Each badge-ring pixel the panel has lost or any clear has painted, even if repainted since, each ring pixel left
    in a cleared segment, and each ring pixel lost from an uncleared one, ``cleared_count`` segments having been cleared
    clockwise from the top."""
    geom = rig.geom
    badge = rig.badge_geom
    x_center, y_center = geom.x_center, geom.y_center
    raster = _Raster(rig.gfx.calls, *rig.gfx.get_bounds())
    gray_r = badge.radius - badge.border_width
    gray = circle_pixels(x_center, y_center, gray_r) - circle_pixels(x_center, y_center, gray_r - badge.ring_width)
    faults = [("badge ring", pixel) for pixel in sorted(gray) if raster.at(pixel) != DARK_GRAY]
    faults += [("cleared inside the badge", pixel) for pixel in sorted(
        raster.polygon_pixels & circle_pixels(x_center, y_center, gray_r)
    )]
    cleared_deg = 3 * cleared_count
    ring = circle_pixels(x_center, y_center, geom.outer_r) - circle_pixels(x_center, y_center, badge.radius)
    for pixel in sorted(ring):
        dx = pixel[0] - x_center
        dy = pixel[1] - y_center
        angle = math.degrees(math.atan2(dx, -dy)) % 360
        radius = math.hypot(dx, dy)
        if min(_px_off(angle, radius, 0), _px_off(angle, radius, cleared_deg)) <= _BOUNDARY_TOLERANCE_PX:
            continue
        orange = raster.at(pixel) == ORANGE
        if orange and angle < cleared_deg:
            faults.append(("left in a cleared segment", pixel))
        if not orange and angle > cleared_deg:
            faults.append(("lost from an uncleared segment", pixel))
    return faults


def _px_off(angle: float, radius: float, boundary_deg: float) -> float:
    """How far a pixel ``radius`` px from the centre at ``angle`` lies from the boundary ray at ``boundary_deg``."""
    delta = abs((angle - boundary_deg + 180) % 360 - 180)
    return radius * math.sin(math.radians(min(delta, 90)))


# First frame


@pytest.mark.parametrize(
    "state, digests",
    [
        (INITIAL, ("d8e96a435459d6acfd84", "08da91187b71fa5983ee", "c79dd8c6e4abc25d494e")),
        # 125 s in: one two-segment clearing polygon.
        (RUNNING, ("8d4b9044427d47b5b4d0", "2bfdf129b56d8595dfdc", "96b516f3c2a315657ef7")),
        (PAUSED, ("09af88a6c73156155da6", "2bfdf129b56d8595dfdc", "305122e4cf4f03ffc44b")),
        (DONE, ("0cb3e86fb4f0fec0988b", "f81f141a3b9b693d5d6d", "47a796a66fd6014d85ac")),
    ],
    ids=["idle", "running", "paused", "done"],
)
def test_countdown_first_frame_matches_explorer(state: int, digests: tuple[str, str, str]) -> None:
    rig = _Rig()
    if state != INITIAL:
        rig.started(_TOTAL_SEC if state == DONE else 125)
    if state == PAUSED:
        rig.timer.pause()
    elif state == DONE:
        rig.timer._tick()
    rig.display.initialize()
    assert_first_frame(rig.gfx, *digests)


@pytest.mark.parametrize(
    "state, corners",
    [
        (INITIAL, {("2 hours", 8, 8, WHITE)}),
        (RUNNING, {("2 hours", 8, 8, WHITE), ("00:10:00", 8, 211, GRAY),
                   ("-01:50:00", _right("-01:50:00"), 211, WHITE)}),
        (PAUSED, {("2 hours", 8, 8, WHITE), ("Paused", _right("Paused"), 8, GRAY), ("00:10:00", 8, 211, GRAY),
                  ("-01:50:00", _right("-01:50:00"), 211, WHITE)}),
        (DONE, {("2 hours", 8, 8, WHITE), ("Done!", _right("Done!"), 8, GRAY), ("02:00:00", 8, 211, GRAY),
                ("-00:00:00", _right("-00:00:00"), 211, WHITE)}),
    ],
    ids=["idle", "running", "paused", "done"],
)
def test_entering_shows_the_state_in_the_corners_around_the_ring_and_badge(state: int, corners: set) -> None:
    rig = _Rig()
    if state != INITIAL:
        rig.started(_TOTAL_SEC if state == DONE else 600)
    if state == PAUSED:
        rig.timer.pause()
    elif state == DONE:
        rig.timer._tick()

    rig.display.initialize()

    calls = rig.take_calls()
    assert calls[:2] == [("set_pen", (BLACK,), {}), ("clear", (), {})]
    assert _corner_texts(rig, calls) == corners
    assert [entry[0] for entry in _texts(calls) if entry not in corners] == ["Mon", "13:08", "2 Nov"]
    rings = [entry for entry in _painted(calls) if entry[0] == "circle" and entry[-1] == ORANGE]
    assert rings == ([] if state == DONE else [("circle", 120, 120, 78, ORANGE)])
    assert _updates(calls) == 1 and calls[-1][0] == "update"


@pytest.mark.parametrize("preset", range(len(DURATIONS_SEC)), ids=countdown.LABELS)
def test_every_corner_text_of_a_preset_stays_inside_the_cell_erased_for_it(preset: int) -> None:
    rig = _Rig().entered()
    total_sec = DURATIONS_SEC[preset]
    rig.timer.configure(countdown.LABELS[preset], total_sec)
    rig.display.render()
    rig.display.on_button_a()
    start_sec = rig.now_sec
    for elapsed_sec in sorted({0, 1, 59, 3599, total_sec - 1}):
        if elapsed_sec >= total_sec:
            continue
        rig.now_sec = start_sec + elapsed_sec
        rig.display.render()
        # Paused, then running again.
        rig.display.on_button_a()
        rig.display.on_button_a()
    rig.now_sec = start_sec + total_sec
    rig.timer._tick()
    rig.display.render()

    assert rig.timer.state == DONE
    assert texts_outside_their_erase(rig.gfx.calls) == []


def test_initialize_is_idempotent_and_reentry_repaints_everything() -> None:
    rig = _Rig().entered()
    first = rig.take_calls()

    rig.display.initialize()
    assert rig.gfx.calls == []

    rig.display.deinitialize()
    rig.display.deinitialize()
    rig.display.initialize()
    assert rig.take_calls() == first


# Ring pixels


# Badge radii 54, 55, 62, 72, 107 and 161.
_RING_SIZES = [(240, 1, None), (240, 1, 55), (320, 1, 62), (320, 1, 72), (480, 2, None), (720, 3, None)]
_RING_SIZE_IDS = ["explorer", "radius-55", "radius-62", "radius-72", "scale-2", "scale-3"]


@pytest.mark.parametrize("size, scale, badge_radius", _RING_SIZES, ids=_RING_SIZE_IDS)
def test_clearing_segments_one_by_one_spares_the_badge_ring_and_leaves_no_ring_behind(
    size: int, scale: int, badge_radius: int | None
) -> None:
    rig = _Rig(size, scale, badge_radius).entered()
    rig.display.on_button_a()

    for cleared_count in range(1, 120):
        rig.now_sec += _SEGMENT_SEC
        rig.display.render()
        if cleared_count in (1, 37, 60, 119):
            assert _ring_faults(rig, cleared_count) == [], cleared_count

    rig.now_sec += _SEGMENT_SEC
    rig.timer._tick()
    rig.display.render()
    assert rig.timer.state == DONE
    assert _ring_faults(rig, 120) == []


@pytest.mark.parametrize("size, scale, badge_radius", _RING_SIZES, ids=_RING_SIZE_IDS)
@pytest.mark.parametrize("entry_count", [61, 119])
@pytest.mark.parametrize("entered_mid_run", [True, False], ids=["entry", "jump"])
def test_catching_up_mid_run_clears_in_bounded_polygons_and_then_drains_on(
    size: int, scale: int, badge_radius: int | None, entry_count: int, entered_mid_run: bool
) -> None:
    rig = _Rig(size, scale, badge_radius)
    if entered_mid_run:
        rig.started(entry_count * _SEGMENT_SEC).entered()
    else:
        rig.entered().display.on_button_a()
        rig.now_sec += entry_count * _SEGMENT_SEC
        rig.display.render()

    polygons = [entry[1] for entry in _painted(rig.gfx.calls) if entry[0] == "polygon"]
    assert sum(len(points) // 2 - 1 for points in polygons) == entry_count
    assert max(len(points) for points in polygons) <= 62
    assert _ring_faults(rig, entry_count) == []

    for cleared_count in range(entry_count + 1, 120):
        rig.now_sec += _SEGMENT_SEC
        rig.display.render()
    assert _ring_faults(rig, 119) == []


@pytest.mark.parametrize(
    "elapsed_sec, elapsed_text, remaining_text, polygon_sizes",
    [(600, "00:10:00", "-01:50:00", [22]), (3661, "01:01:01", "-00:58:59", [62, 62, 4])],
)
def test_render_while_running_shows_the_times_and_drains_the_ring(
    elapsed_sec: int, elapsed_text: str, remaining_text: str, polygon_sizes: list[int]
) -> None:
    rig = _rig_in(RUNNING, elapsed_sec=0)
    rig.now_sec += elapsed_sec

    rig.display.render()

    calls = rig.take_calls()
    assert _corner_texts(rig, calls) == {
        (elapsed_text, 8, 211, GRAY), (remaining_text, _right(remaining_text), 211, WHITE)
    }
    assert [len(entry[1]) for entry in _painted(calls) if entry[0] == "polygon"] == polygon_sizes
    assert "clear" not in [name for name, _args, _kwargs in calls]
    assert _updates(calls) == 1


def test_a_clock_stepping_back_regrows_the_ring() -> None:
    rig = _rig_in(RUNNING, elapsed_sec=3600)
    rig.now_sec -= 1800

    rig.display.render()

    assert ("clear", (), {}) in rig.gfx.calls
    assert _ring_faults(rig, 30) == []
    assert ("00:30:00", 8, 211, GRAY) in _corner_texts(rig, rig.gfx.calls)


def test_a_clock_stepping_back_past_the_start_shows_a_full_ring_and_no_time_elapsed() -> None:
    rig = _rig_in(RUNNING, elapsed_sec=600)
    rig.now_sec -= 1200

    rig.display.render()

    assert _ring_faults(rig, 0) == []
    assert _corner_texts(rig, rig.gfx.calls) >= {
        ("00:00:00", 8, 211, GRAY), ("-02:00:00", _right("-02:00:00"), 211, WHITE)
    }


# Done


def _drain_in_one_tick(rig: _Rig) -> None:
    rig.started().entered()
    rig.now_sec += _TOTAL_SEC - 1
    rig.display.render()
    rig.now_sec += 1
    rig.display.render()


def _enter_after_the_end_before_the_tick(rig: _Rig) -> None:
    rig.started(_TOTAL_SEC).entered()


def _pause_and_resume_after_the_end_before_the_tick(rig: _Rig) -> None:
    rig.started().entered()
    rig.now_sec += _TOTAL_SEC
    rig.display.on_button_a()
    rig.display.on_button_a()


@pytest.mark.parametrize(
    "reach_the_end",
    [_drain_in_one_tick, _enter_after_the_end_before_the_tick, _pause_and_resume_after_the_end_before_the_tick],
    ids=["same-tick", "entry", "pause-resume"],
)
def test_done_shows_without_a_ring_however_the_end_is_reached(reach_the_end) -> None:
    rig = _Rig()
    reach_the_end(rig)
    assert rig.timer.state == RUNNING
    assert _ring_faults(rig, 119) == []

    rig.timer._tick()
    rig.display.render()

    assert rig.timer.state == DONE
    assert ("Done!", _right("Done!"), 8, GRAY) in _texts(rig.gfx.calls)
    assert _ring_faults(rig, 120) == []
    assert ORANGE not in _Raster(rig.gfx.calls, 240, 240).pixels.values()


# Buttons


def test_button_a_starts_pauses_and_resumes_without_repainting() -> None:
    rig = _rig_in(INITIAL)

    rig.display.on_button_a()
    calls = rig.take_calls()
    assert rig.timer.state == RUNNING
    assert _corner_texts(rig, calls) == {("00:00:00", 8, 211, GRAY), ("-02:00:00", _right("-02:00:00"), 211, WHITE)}

    rig.now_sec += 90
    rig.display.on_button_a()
    calls = rig.take_calls()
    assert rig.timer.state == PAUSED
    assert _corner_texts(rig, calls) == {("Paused", _right("Paused"), 8, GRAY), ("00:01:30", 8, 211, GRAY),
                                         ("-01:58:30", _right("-01:58:30"), 211, WHITE)}

    rig.now_sec += 600
    rig.display.on_button_a()
    calls = rig.take_calls()
    assert rig.timer.state == RUNNING
    assert _texts(calls) == []
    assert ("rectangle", *rig.geom.status_rect, BLACK) in _painted(calls)
    assert all(name != "clear" for name, _args, _kwargs in calls)
    assert _updates(calls) == 1


@pytest.mark.parametrize(
    "press_count, label, total_sec",
    [(1, "4 hours", 4 * 3600), (3, "5 min", 5 * 60), (len(DURATIONS_SEC), "2 hours", 2 * 3600)],
)
def test_button_b_cycles_the_duration_in_idle_wrapping_after_the_last(
    press_count: int, label: str, total_sec: int
) -> None:
    rig = _rig_in(INITIAL)

    for _ in range(press_count):
        rig.display.on_button_b()

    calls = rig.take_calls()
    assert (rig.timer.label, rig.timer.total_sec) == (label, total_sec)
    assert _texts(calls)[-1] == (label, 8, 8, WHITE)
    assert _updates(calls) == press_count
    assert all(name != "clear" for name, _args, _kwargs in calls)


@pytest.mark.parametrize(
    "state, button",
    [(RUNNING, "b"), (PAUSED, "b"), (DONE, "b"), (DONE, "a")],
    ids=["b-running", "b-paused", "b-done", "a-done"],
)
def test_button_resets_a_started_countdown_to_a_full_ring_and_its_label(state: int, button: str) -> None:
    rig = _rig_in(state)

    getattr(rig.display, f"on_button_{button}")()

    assert rig.timer.state == INITIAL
    assert _corner_texts(rig, rig.gfx.calls) == {("2 hours", 8, 8, WHITE)}
    assert _ring_faults(rig, 0) == []
    assert _updates(rig.gfx.calls) == 1


# Render


@pytest.mark.parametrize("state", [INITIAL, RUNNING, PAUSED, DONE], ids=["idle", "running", "paused", "done"])
def test_a_render_with_nothing_changed_formats_draws_and_pushes_nothing(monkeypatch, state: int) -> None:
    rig = _rig_in(state)

    def unexpected(sec: int) -> str:
        pytest.fail("formatted a time that hadn't changed")

    monkeypatch.setattr(countdown, "_format_hms", unexpected)
    rig.display.render()

    assert rig.gfx.calls == []


def test_a_minute_boundary_redraws_only_the_badge_time(fake_ticks) -> None:
    fake_ticks[0] = 0
    rig = _rig_in(PAUSED)

    fake_ticks[0] = 60_000
    rig.local_now_sec += 60
    rig.display.render()

    assert _texts(rig.gfx.calls) == [("13:09", 90, 109, WHITE)]
    assert _updates(rig.gfx.calls) == 1


def _fail_once(target, name: str, monkeypatch, calls_before: int = 0) -> None:
    """Make ``target``'s ``name`` raise ``MemoryError`` on its call after the next ``calls_before``, and only then."""
    original = getattr(target, name)
    calls = [0]

    def failing(*args, **kwargs):
        calls[0] += 1
        if calls[0] == calls_before + 1:
            raise MemoryError
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, failing)


def _frame(calls: list[tuple[str, tuple, dict]]) -> list[tuple[str, tuple, dict]]:
    """The calls from the last screen clear on."""
    return calls[len(calls) - 1 - calls[::-1].index(("clear", (), {})):]


def _cut_short_render(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered().display.on_button_a()
    rig.now_sec += 600
    _fail_once(countdown, "_format_hms", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.render()
    return _Rig().started(600)


def _cut_short_done_repaint(rig: _Rig, monkeypatch) -> _Rig:
    rig.started(_TOTAL_SEC).entered()
    rig.timer._tick()
    rig.local_failures.append(MemoryError())
    with pytest.raises(MemoryError):
        rig.display.render()
    fresh = _Rig().started(_TOTAL_SEC)
    fresh.timer._tick()
    return fresh


def _cut_short_catch_up_then_reset(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered().display.on_button_a()
    rig.now_sec += 61 * _SEGMENT_SEC
    _fail_once(rig.gfx, "polygon", monkeypatch, calls_before=1)
    with pytest.raises(MemoryError):
        rig.display.render()
    rig.display.on_button_b()
    return _Rig()


def _cut_short_regrowth(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered().display.on_button_a()
    rig.now_sec += 3600
    rig.display.render()
    rig.now_sec -= 1800
    _fail_once(rig.gfx, "polygon", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.render()
    return _Rig().started(1800)


def _next_preset(rig: _Rig) -> _Rig:
    rig.display.on_button_b()
    return rig


def _cut_short_preset_text(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered()
    _fail_once(rig.gfx, "text", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.on_button_b()
    return _next_preset(_Rig())


def _cut_short_preset_push(rig: _Rig, monkeypatch) -> _Rig:
    rig.entered()
    _fail_once(rig.gfx, "update", monkeypatch)
    with pytest.raises(MemoryError):
        rig.display.on_button_b()
    return _next_preset(_Rig())


@pytest.mark.parametrize(
    "cut_short",
    [_cut_short_render, _cut_short_done_repaint, _cut_short_regrowth, _cut_short_catch_up_then_reset,
     _cut_short_preset_text, _cut_short_preset_push],
    ids=["time-format", "badge-clock-in-done-repaint", "regrowth-polygon", "catch-up-polygon-then-reset",
         "preset-text", "preset-push"],
)
def test_a_frame_cut_short_by_an_exception_is_redrawn_whole_by_the_next_render(cut_short, monkeypatch) -> None:
    rig = _Rig()
    fresh = cut_short(rig, monkeypatch)

    rig.display.render()
    fresh.display.initialize()

    assert _frame(rig.gfx.calls) == _frame(fresh.gfx.calls)
    assert rig.gfx.calls[-1] == ("update", (), {})


def test_reentering_restores_the_progress_made_while_away() -> None:
    rig = _rig_in(RUNNING, elapsed_sec=0)
    rig.display.deinitialize()
    rig.now_sec += 600
    rig.gfx.calls.clear()

    rig.display.initialize()

    assert _ring_faults(rig, 10) == []
    assert ("00:10:00", 8, 211, GRAY) in _texts(rig.gfx.calls)

