import micropython

from array import array
from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.base import ALIGN_LEFT, ALIGN_RIGHT, Display as _Display, TextCell
from displays.shared.clock_badge import ClockBadge
from displays.shared.palette import BLACK, GRAY, ORANGE, WHITE
from services.countdown_timer import (
    CountdownTimer,
    INITIAL,
    RUNNING,
    PAUSED,
    DONE,
)

RING_SEGMENTS = const(120)
# Bounds the points list a clear allocates to 62 tuples.
_MAX_SEGMENTS_PER_POLYGON = const(30)

_MAX_PRINTED_SEC = const(999 * 3600 + 59 * 60 + 59)  # 999:59:59

DURATIONS_SEC = (
    5 * 60,
    10 * 60,
    15 * 60,
    30 * 60,
    60 * 60,
    2 * 60 * 60,
    4 * 60 * 60,
    8 * 60 * 60,
)
LABELS = ("5 min", "10 min", "15 min", "30 min", "1 hour", "2 hours", "4 hours", "8 hours")
PAUSED_TEXT = "Paused"
DONE_TEXT = "Done!"

_DEFAULT_DURATION_SEC = const(2 * 60 * 60)


class Geometry:
    """Pixel layout of the ring around the clock badge and of the corner text cells, as
    ``countdown_boot.build_geometry`` builds it."""

    pico_graphics: PicoGraphics
    x_center: int
    y_center: int
    # The ring's outer edge; its inner edge is the badge's.
    outer_r: int
    # The ring's segment boundaries clockwise from the top, each an outer and an inner polygon vertex: segment i lies
    # between boundaries i and i + 1.
    x_outer_vertices: array
    y_outer_vertices: array
    x_inner_vertices: array
    y_inner_vertices: array
    text_scale: int
    # The corner text cells, as (x, y, width, height): the preset's label top left, the state top right, the time
    # elapsed bottom left and the time remaining bottom right.
    label_rect: tuple[int, int, int, int]
    status_rect: tuple[int, int, int, int]
    elapsed_rect: tuple[int, int, int, int]
    remaining_rect: tuple[int, int, int, int]


@micropython.native
def _format_hms(sec: int, sign: str) -> str:
    """Return ``sign`` then ``sec`` as hours, minutes and seconds, e.g. ``"-02:05:09"``, or past 999:59:59 as whole
    hours, e.g. ``"1000 h"``.

    ``sign`` is formatted in rather than joined on after, which would allocate a second string.
    """
    hours = sec // 3600
    if 0 <= sec <= _MAX_PRINTED_SEC:
        minutes = sec // 60 % 60
        seconds = sec % 60
        return f"{sign}{hours:02}:{minutes:02}:{seconds:02}"
    return f"{sign}{hours} h"


class Display(_Display):
    """Countdown view: a preset-duration timer shown as a ring draining around the clock badge, with the preset, the
    state and the time elapsed and remaining in the corners.

    ``clock_badge`` must be built on the badge geometry ``geometry`` was built around.  ``countdown_timer`` must only
    ever be configured with a preset, ``LABELS[i]`` for ``DURATIONS_SEC[i]``, which the view does itself: the corner
    cells are sized for the presets' texts alone.
    """

    def __init__(self, geometry: Geometry, clock_badge: ClockBadge, countdown_timer: CountdownTimer) -> None:
        gfx = geometry.pico_graphics
        self._geom = geometry
        self._gfx = gfx
        self._clock_badge = clock_badge
        self._countdown_timer = countdown_timer
        scale = geometry.text_scale
        self._label_cell = TextCell(gfx, geometry.label_rect, scale, ALIGN_LEFT, BLACK)
        self._status_cell = TextCell(gfx, geometry.status_rect, scale, ALIGN_RIGHT, BLACK)
        self._elapsed_cell = TextCell(gfx, geometry.elapsed_rect, scale, ALIGN_LEFT, BLACK)
        self._remaining_cell = TextCell(gfx, geometry.remaining_rect, scale, ALIGN_RIGHT, BLACK)
        # Reused by single-segment clears.
        self._segment_points = [(0, 0)] * 4

        self._duration_index = DURATIONS_SEC.index(_DEFAULT_DURATION_SEC)
        countdown_timer.configure(LABELS[self._duration_index], DURATIONS_SEC[self._duration_index])

        self._active = False
        self._screen_reset_due = True
        self._segments_cleared = 0
        self._shown_state = INITIAL
        self._shown_elapsed_sec = 0
        self._shown_label = ""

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
            drew = self._draw_changes()
            if self._clock_badge.write_clock():
                drew = True
            if drew:
                self._gfx.update()
        except Exception:
            # A frame cut short, by a MemoryError say, leaves the panel, the cells' texts and the ring's progress
            # unknown, so the next render starts over.
            self._screen_reset_due = True
            raise

    def on_button_a(self) -> None:
        timer = self._countdown_timer
        state = timer.state
        if state == INITIAL:
            timer.start()
        elif state == RUNNING:
            timer.pause()
        elif state == PAUSED:
            timer.resume()
        else:
            timer.reset()
        self.render()

    def on_button_b(self) -> None:
        timer = self._countdown_timer
        if timer.state == INITIAL:
            self._duration_index = (self._duration_index + 1) % len(DURATIONS_SEC)
            timer.configure(LABELS[self._duration_index], DURATIONS_SEC[self._duration_index])
        else:
            timer.reset()
        self.render()

    def _draw_changes(self) -> bool:
        """Draw what changed since the last call; return whether anything was drawn."""
        timer = self._countdown_timer
        state = timer.state
        total_sec = timer.total_sec
        # Read once, so the times shown add up.
        elapsed_sec = timer.elapsed_sec
        label = timer.label
        if (
            not self._screen_reset_due
            and state == self._shown_state
            and elapsed_sec == self._shown_elapsed_sec
            and label == self._shown_label
        ):
            return False

        if state == DONE:
            target = RING_SEGMENTS
        elif total_sec > 0:
            # The last segment goes only with the whole ring, once DONE, so no clear wraps around to the first vertex.
            target = min(elapsed_sec * RING_SEGMENTS // total_sec, RING_SEGMENTS - 1)
        else:
            target = 0
        cleared = self._segments_cleared
        drew = True
        if self._screen_reset_due or target < cleared or (target == RING_SEGMENTS and cleared < RING_SEGMENTS):
            self._reset_screen(target)
        elif target > cleared:
            self._clear_segments(target)
        else:
            drew = False

        if state == INITIAL:
            status = elapsed = remaining = ""
        else:
            status = PAUSED_TEXT if state == PAUSED else DONE_TEXT if state == DONE else ""
            elapsed = _format_hms(elapsed_sec, "")
            remaining = _format_hms(total_sec - elapsed_sec, "-")
        if self._label_cell.write(label, WHITE):
            drew = True
        if self._status_cell.write(status, GRAY):
            drew = True
        if self._elapsed_cell.write(elapsed, GRAY):
            drew = True
        if self._remaining_cell.write(remaining, WHITE):
            drew = True
        self._shown_state = state
        self._shown_elapsed_sec = elapsed_sec
        self._shown_label = label
        return drew

    def _reset_screen(self, target: int) -> None:
        """Clear the screen, paint the ring with its first ``target`` segments cleared, or no ring at
        ``RING_SEGMENTS``, then the badge, and make the corner cells redraw on their next write."""
        gfx = self._gfx
        geom = self._geom
        gfx.set_pen(BLACK)
        gfx.clear()
        if target < RING_SEGMENTS:
            gfx.set_pen(ORANGE)
            gfx.circle(geom.x_center, geom.y_center, geom.outer_r)
            self._segments_cleared = 0
            self._clear_segments(target)
        else:
            self._segments_cleared = RING_SEGMENTS
        # Its disc paints the ring's hole.
        self._clock_badge.draw()
        self._label_cell.forget()
        self._status_cell.forget()
        self._elapsed_cell.forget()
        self._remaining_cell.forget()
        self._screen_reset_due = False

    def _clear_segments(self, target: int) -> None:
        """Clear segments, from the first uncleared one, until ``target`` are cleared; ``target`` must be below
        ``RING_SEGMENTS``."""
        geom = self._geom
        gfx = self._gfx
        x_outer = geom.x_outer_vertices
        y_outer = geom.y_outer_vertices
        x_inner = geom.x_inner_vertices
        y_inner = geom.y_inner_vertices
        start = self._segments_cleared
        gfx.set_pen(BLACK)
        while start < target:
            count = min(target - start, _MAX_SEGMENTS_PER_POLYGON)
            if count == 1:
                # polygon() accepts only (x, y) tuples, so these four still allocate.
                points = self._segment_points
                points[0] = (x_outer[start], y_outer[start])
                points[1] = (x_outer[start + 1], y_outer[start + 1])
                points[2] = (x_inner[start + 1], y_inner[start + 1])
                points[3] = (x_inner[start], y_inner[start])
            else:
                last = 2 * count + 1
                points = [(0, 0)] * (last + 1)
                for i in range(count + 1):
                    vertex = start + i
                    points[i] = (x_outer[vertex], y_outer[vertex])
                    points[last - i] = (x_inner[vertex], y_inner[vertex])
            gfx.polygon(points)
            start += count
        self._segments_cleared = target
