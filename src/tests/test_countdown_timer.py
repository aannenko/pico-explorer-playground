from __future__ import annotations

import time

import pytest

from services.countdown_timer import (
    CountdownTimer,
    INITIAL,
    RUNNING,
    PAUSED,
    DONE,
)

from conftest import TICKS_PERIOD_MS

_START_MS = 1_000_000


@pytest.fixture
def clock(wrapping_ticks):
    wrapping_ticks[0] = _START_MS
    return wrapping_ticks


def _mk_engine() -> tuple[CountdownTimer, list[int], list[int]]:
    on_done_calls: list[int] = []
    on_configure_calls: list[int] = []
    e = CountdownTimer(
        on_done=lambda: on_done_calls.append(1),
        on_configure=lambda: on_configure_calls.append(1),
        get_ticks_ms=time.ticks_ms,
    )
    return e, on_done_calls, on_configure_calls


def _engine_in(state: int, clock: list[int]) -> tuple[CountdownTimer, list[int], list[int]]:
    """A 5-minute countdown driven to ``state``, started at the clock's time unless INITIAL, with its callback records
    cleared."""
    e, on_done_calls, on_configure_calls = _mk_engine()
    e.configure("5 min", 300)
    if state != INITIAL:
        e.start()
    if state == PAUSED:
        e.pause()
    elif state == DONE:
        clock[0] += 300_000
        e._tick()
    assert e.state == state
    on_done_calls.clear()
    on_configure_calls.clear()
    return e, on_done_calls, on_configure_calls


# ── initial state ──────────────────────────────────────────────────────


def test_initial_state() -> None:
    e, *_ = _mk_engine()
    assert e.state == INITIAL
    assert e.label == ""
    assert e.total_sec == 0
    assert e.elapsed_sec == 0


# ── configure ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("state", [INITIAL, RUNNING, PAUSED, DONE], ids=["initial", "running", "paused", "done"])
def test_configure_from_any_state_sets_up_the_new_countdown_and_calls_on_configure(clock, state: int) -> None:
    e, _, on_configure_calls = _engine_in(state, clock)
    e.configure("10 min", 600)
    assert e.state == INITIAL
    assert e.label == "10 min"
    assert e.total_sec == 600
    assert e.elapsed_sec == 0
    assert len(on_configure_calls) == 1


# ── start ──────────────────────────────────────────────────────────────


def test_start_counts_whole_seconds_from_the_start(clock) -> None:
    e, *_ = _mk_engine()
    e.configure("2 hours", 7200)
    e.start()

    assert e.state == RUNNING
    assert e.elapsed_sec == 0

    clock[0] += 59_999
    assert e.elapsed_sec == 59
    clock[0] += 1
    assert e.elapsed_sec == 60


def test_start_ignored_when_not_initial(clock) -> None:
    e, *_ = _engine_in(RUNNING, clock)
    clock[0] += 60_000
    e.start()
    assert e.state == RUNNING
    assert e.elapsed_sec == 60


@pytest.mark.parametrize("total_sec", [0, -1])
def test_start_rejected_without_a_positive_total_sec(clock, total_sec: int) -> None:
    e, *_ = _mk_engine()
    e.configure("invalid", total_sec)
    e.start()
    assert e.state == INITIAL


# ── pause / resume ────────────────────────────────────────────────────


def test_pause_and_resume_keep_the_time_left_to_the_millisecond(clock) -> None:
    e, *_ = _engine_in(RUNNING, clock)
    clock[0] += 60_500
    e.pause()
    assert e.state == PAUSED

    clock[0] += 10 * 3600 * 1000
    assert e.elapsed_sec == 60

    e.resume()
    assert e.state == RUNNING
    clock[0] += 499
    assert e.elapsed_sec == 60
    clock[0] += 1
    assert e.elapsed_sec == 61


def test_pause_a_millisecond_before_the_end_keeps_that_millisecond(clock) -> None:
    e, on_done_calls, _ = _engine_in(RUNNING, clock)
    clock[0] += 299_999
    e.pause()
    assert e.state == PAUSED
    assert e.elapsed_sec == 299

    e.resume()
    e._tick()
    assert e.state == RUNNING
    clock[0] += 1
    e._tick()
    assert e.state == DONE
    assert len(on_done_calls) == 1


@pytest.mark.parametrize("elapsed_ms", [300_000, 300_001, 3_600_000], ids=["at-end", "past-end", "an-hour-past"])
def test_pause_at_or_past_the_end_finishes_the_countdown_once(clock, elapsed_ms: int) -> None:
    e, on_done_calls, _ = _engine_in(RUNNING, clock)
    clock[0] += elapsed_ms

    e.pause()
    assert e.state == DONE
    assert e.elapsed_sec == 300
    assert len(on_done_calls) == 1

    e._tick()
    e.pause()
    assert e.state == DONE
    assert len(on_done_calls) == 1


def test_pause_ignored_when_not_running(clock) -> None:
    e, *_ = _mk_engine()
    e.configure("5 min", 300)
    e.pause()
    assert e.state == INITIAL


def test_resume_ignored_when_not_paused(clock) -> None:
    e, *_ = _engine_in(RUNNING, clock)
    clock[0] += 60_000
    e.resume()
    assert e.state == RUNNING
    assert e.elapsed_sec == 60


def test_a_countdown_paused_and_resumed_across_the_ticks_wrap_keeps_its_time(clock) -> None:
    clock[0] = TICKS_PERIOD_MS - 1_500
    e, on_done_calls, _ = _mk_engine()
    e.configure("5 min", 300)
    e.start()
    clock[0] += 1_250
    e.pause()
    clock[0] += 125
    # Resumed 125 ms before the wrap, with 298.75 s left: it ends after the wrap.
    e.resume()
    e._tick()
    assert e.state == RUNNING
    assert e.elapsed_sec == 1

    clock[0] += 750
    assert e.elapsed_sec == 2
    clock[0] += 297_999
    e._tick()
    assert e.state == RUNNING
    assert e.elapsed_sec == 299
    clock[0] += 1
    e._tick()
    assert e.state == DONE
    assert len(on_done_calls) == 1


# ── reset ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("state", [INITIAL, RUNNING, PAUSED, DONE], ids=["initial", "running", "paused", "done"])
def test_reset_from_any_state_discards_progress_and_keeps_the_countdown(clock, state: int) -> None:
    e, _, on_configure_calls = _engine_in(state, clock)
    clock[0] += 60_000
    e.reset()

    assert e.state == INITIAL
    assert e.label == "5 min"
    assert e.total_sec == 300
    assert e.elapsed_sec == 0
    assert len(on_configure_calls) == 1


# ── tick ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("elapsed_ms", [300_000, 301_000], ids=["at-end", "a-second-past"])
def test_tick_finishes_a_running_countdown_at_or_past_its_end(clock, elapsed_ms: int) -> None:
    e, on_done_calls, _ = _engine_in(RUNNING, clock)
    clock[0] += elapsed_ms
    assert e.elapsed_sec == 300

    e._tick()

    assert e.state == DONE
    assert len(on_done_calls) == 1
    assert e.elapsed_sec == 300


@pytest.mark.parametrize(
    "state, elapsed_ms",
    [(INITIAL, 0), (RUNNING, 299_999), (PAUSED, 301_000)],
    ids=["initial", "running-before-end", "paused-past-end"],
)
def test_tick_does_nothing_unless_running_at_or_past_the_end(clock, state: int, elapsed_ms: int) -> None:
    e, on_done_calls, _ = _engine_in(state, clock)

    clock[0] += elapsed_ms
    e._tick()

    assert e.state == state
    assert len(on_done_calls) == 0
