import time

from micropython import const

from services.tick_scheduler import TickScheduler

INITIAL = const(0)
RUNNING = const(1)
PAUSED = const(2)
DONE = const(3)

_MS_PER_SEC = const(1000)


class CountdownTimer:
    """Pausable countdown with a label, set in seconds and timed by ``time.ticks_ms()``, so setting the clock, as an
    NTP sync does, never moves it."""

    def __init__(
        self,
        on_done=lambda: None,  # () -> None
        on_configure=lambda: None,  # () -> None
        get_ticks_ms=time.ticks_ms,  # () -> int
        tick_scheduler: TickScheduler | None = None,
    ) -> None:
        self._on_done_action = on_done
        self._on_configure_action = on_configure
        self._get_ticks_ms = get_ticks_ms

        self._state = INITIAL
        self._label = ""
        self._total_sec = 0
        self._end_ms = 0
        self._remaining_ms = 0

        if tick_scheduler is not None:
            tick_scheduler.register(self._tick)

    @property
    def state(self) -> int:
        """Lifecycle state: INITIAL, RUNNING, PAUSED or DONE."""
        return self._state

    @property
    def label(self) -> str:
        return self._label

    @property
    def total_sec(self) -> int:
        return self._total_sec

    @property
    def elapsed_sec(self) -> int:
        """Whole seconds counted down so far, pauses excluded, from 0 up to ``total_sec``."""
        state = self._state
        if state == RUNNING:
            remaining_ms = time.ticks_diff(self._end_ms, self._get_ticks_ms())
            return (self._total_sec * _MS_PER_SEC - max(remaining_ms, 0)) // _MS_PER_SEC
        if state == PAUSED:
            return (self._total_sec * _MS_PER_SEC - self._remaining_ms) // _MS_PER_SEC
        if state == DONE:
            return self._total_sec
        return 0

    def configure(self, label: str, total_sec: int) -> None:
        """Set up a new countdown, discarding any progress.

        ``total_sec`` must stay under 149 hours: ``time.ticks_add`` takes intervals below 2**29 ms only.
        """
        self._on_configure_action()
        self._state = INITIAL
        self._label = label
        self._total_sec = total_sec

    def start(self) -> None:
        """Begin counting down from ``total_sec``.

        Requires the INITIAL state and a positive ``total_sec``.
        """
        if self._state != INITIAL or self._total_sec <= 0:
            return
        self._end_ms = time.ticks_add(self._get_ticks_ms(), self._total_sec * _MS_PER_SEC)
        self._state = RUNNING

    def pause(self) -> None:
        """Freeze a running countdown, keeping the time left to the millisecond; one at or past its end finishes
        instead, as its next tick would."""
        if self._state != RUNNING:
            return
        remaining_ms = time.ticks_diff(self._end_ms, self._get_ticks_ms())
        if remaining_ms <= 0:
            self._finish()
        else:
            self._remaining_ms = remaining_ms
            self._state = PAUSED

    def resume(self) -> None:
        """Continue a paused countdown where it left off."""
        if self._state != PAUSED:
            return
        self._end_ms = time.ticks_add(self._get_ticks_ms(), self._remaining_ms)
        self._state = RUNNING

    def reset(self) -> None:
        """Discard progress, keeping the label and duration."""
        self.configure(self._label, self._total_sec)

    def _tick(self) -> None:
        if self._state == RUNNING and time.ticks_diff(self._end_ms, self._get_ticks_ms()) <= 0:
            self._finish()

    def _finish(self) -> None:
        self._state = DONE
        self._on_done_action()
