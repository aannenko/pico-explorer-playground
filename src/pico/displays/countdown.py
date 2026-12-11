import micropython

from array import array
from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.base import Display as _Display
from services.countdown_timer import (
    CountdownTimer,
    INITIAL,
    RUNNING,
    PAUSED,
    DONE,
)

RING_SEGMENTS = const(120)

# Coordinates in the form of X,Y; 5,5 is center, 0,0 is top-left, 9,9 is bottom-right
TEXT_CENTER = const(55)
TEXT_ABOVE_CENTER = const(54)
TEXT_BELOW_CENTER = const(56)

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

_DEFAULT_DURATION_SEC = const(2 * 60 * 60)


class Colors:
    def __init__(
        self,
        background: int,
        ring: int,
        primary_text: int,
        secondary_text: int,
    ) -> None:
        self.background = background
        self.ring = ring
        self.primary_text = primary_text
        self.secondary_text = secondary_text


class Geometry:
    """Pixel layout of the ring and its three large-text boxes, as ``countdown_boot.build_geometry`` builds it."""

    pico_graphics: PicoGraphics
    font: str
    width: int
    x_center: int
    y_center: int
    outer_circle_r: int
    inner_circle_r: int
    # The ring's segment boundaries clockwise from the top, each an outer and an inner polygon vertex: segment i lies
    # between boundaries i and i + 1.
    x_outer_vertices: array
    y_outer_vertices: array
    x_inner_vertices: array
    y_inner_vertices: array
    text_scale: int
    text_height: int
    # The erase box of the centre line, and the one the lines above and below it share.
    text_center_rect_x: int
    max_text_center_width: int
    text_above_center_rect_x: int
    max_text_above_center_width: int
    text_center_y: int
    text_above_center_y: int
    text_below_center_y: int


class Renderer:
    """Incremental drawing: the ring only drains until ``reset`` refills it."""

    def __init__(self, geometry: Geometry, colors: Colors) -> None:
        self._geom = geometry
        self._gfx = geometry.pico_graphics
        self._colors = colors

        self._segments_cleared = 0
        self._last_text_center = ""
        self._last_text_above_center = ""
        self._last_text_below_center = ""

        # Reuse the polygon list to avoid allocating it on single-segment clears.
        self._seg_buf = [(0, 0), (0, 0), (0, 0), (0, 0)]

    def reset(self) -> None:
        """Clear the screen to a full ring with no text."""
        self._segments_cleared = 0
        self._last_text_center = ""
        self._last_text_above_center = ""
        self._last_text_below_center = ""

        self._gfx.set_font(self._geom.font)
        self._gfx.set_pen(self._colors.background)
        self._gfx.clear()

        self._gfx.set_pen(self._colors.ring)
        self._gfx.circle(self._geom.x_center, self._geom.y_center, self._geom.outer_circle_r)
        self._gfx.set_pen(self._colors.background)
        self._gfx.circle(self._geom.x_center, self._geom.y_center, self._geom.inner_circle_r)

    @property
    def segments_cleared(self) -> int:
        """Ring segments cleared since ``reset``, 0..``RING_SEGMENTS``."""
        return self._segments_cleared

    def clear_ring_segments(self, total_count: int) -> None:
        """Clear segments clockwise from the top until ``total_count`` are cleared."""
        if total_count <= self._segments_cleared:
            return

        self._gfx.set_pen(self._colors.background)
        if total_count >= RING_SEGMENTS:
            self._segments_cleared = RING_SEGMENTS
            self._gfx.circle(self._geom.x_center, self._geom.y_center, self._geom.outer_circle_r)
            self._gfx.set_pen(self._colors.primary_text)
            text_center_backup = self._last_text_center
            text_above_center_backup = self._last_text_above_center
            text_below_center_backup = self._last_text_below_center
            self._last_text_center = ""
            self._last_text_above_center = ""
            self._last_text_below_center = ""
            self.write_text(TEXT_CENTER, text_center_backup)
            self.write_text(TEXT_ABOVE_CENTER, text_above_center_backup)
            self.write_text(TEXT_BELOW_CENTER, text_below_center_backup)
            return

        count = total_count - self._segments_cleared

        if count == 1:
            idx = self._segments_cleared
            nxt = idx + 1
            geom = self._geom
            buf = self._seg_buf
            # polygon() accepts only (x, y) tuples, so these four still allocate.
            buf[0] = (geom.x_outer_vertices[idx], geom.y_outer_vertices[idx])
            buf[1] = (geom.x_outer_vertices[nxt], geom.y_outer_vertices[nxt])
            buf[2] = (geom.x_inner_vertices[nxt], geom.y_inner_vertices[nxt])
            buf[3] = (geom.x_inner_vertices[idx], geom.y_inner_vertices[idx])
            self._gfx.polygon(buf)
            self._segments_cleared += 1
            return

        total_points = (count + 1) * 2
        points = [(0, 0)] * total_points

        for i in range(count + 1):
            idx = self._segments_cleared + i
            points[i] = (self._geom.x_outer_vertices[idx], self._geom.y_outer_vertices[idx])
            points[total_points - 1 - i] = (self._geom.x_inner_vertices[idx], self._geom.y_inner_vertices[idx])

        self._gfx.polygon(points)

        self._segments_cleared += count

    def clear_text(self, position: int) -> None:
        if position == TEXT_CENTER:
            if not self._last_text_center:
                return
            text_x = self._geom.text_center_rect_x
            text_y = self._geom.text_center_y
            text_width = self._geom.max_text_center_width
            self._last_text_center = ""
        elif position == TEXT_ABOVE_CENTER:
            if not self._last_text_above_center:
                return
            text_x = self._geom.text_above_center_rect_x
            text_y = self._geom.text_above_center_y
            text_width = self._geom.max_text_above_center_width
            self._last_text_above_center = ""
        elif position == TEXT_BELOW_CENTER:
            if not self._last_text_below_center:
                return
            text_x = self._geom.text_above_center_rect_x
            text_y = self._geom.text_below_center_y
            text_width = self._geom.max_text_above_center_width
            self._last_text_below_center = ""
        else:
            return

        self._gfx.set_pen(self._colors.background)
        self._gfx.rectangle(text_x, text_y, text_width, self._geom.text_height)

    def write_text(self, position: int, text: str) -> None:
        """Draw ``text`` at ``position`` unless it is already shown.

        ``text`` must fit the position's ``Geometry`` box width.
        """
        if position == TEXT_CENTER:
            current_text = self._last_text_center
        elif position == TEXT_ABOVE_CENTER:
            current_text = self._last_text_above_center
        elif position == TEXT_BELOW_CENTER:
            current_text = self._last_text_below_center
        else:
            return

        if text == current_text:
            return

        self.clear_text(position)

        if not text:
            return

        text_width = self._gfx.measure_text(text, scale=self._geom.text_scale)
        if position == TEXT_CENTER:
            text_x = (self._geom.width - text_width) // 2
            text_y = self._geom.text_center_y
            self._last_text_center = text
            self._gfx.set_pen(self._colors.primary_text)
        elif position == TEXT_ABOVE_CENTER:
            text_x = (self._geom.width - text_width) // 2
            text_y = self._geom.text_above_center_y
            self._last_text_above_center = text
            self._gfx.set_pen(self._colors.secondary_text)
        elif position == TEXT_BELOW_CENTER:
            text_x = (self._geom.width - text_width) // 2
            text_y = self._geom.text_below_center_y
            self._last_text_below_center = text
            self._gfx.set_pen(self._colors.secondary_text)
        else:
            return

        self._gfx.text(text, text_x, text_y, scale=self._geom.text_scale)

    def update(self) -> None:
        """Push the framebuffer to the panel."""
        self._gfx.update()


@micropython.native
def _format_hms(sec: int) -> str:
    hours = sec // 3600
    if 0 <= sec <= _MAX_PRINTED_SEC:
        minutes = sec // 60 % 60
        seconds = sec % 60
        return f"{hours:02}:{minutes:02}:{seconds:02}"
    return f"{hours} h"


class Display(_Display):
    """Countdown view: a preset-duration timer shown as a draining ring."""

    def __init__(self, renderer: Renderer, countdown_timer: CountdownTimer) -> None:
        self._renderer = renderer
        self._countdown_timer = countdown_timer

        self._duration_index = DURATIONS_SEC.index(_DEFAULT_DURATION_SEC)
        self._countdown_timer.configure(LABELS[self._duration_index], DURATIONS_SEC[self._duration_index])

        self._active = False

    def on_button_a(self) -> None:
        state = self._countdown_timer.state
        if state == INITIAL:
            self._countdown_timer.start()
            self._draw_running()
        elif state == RUNNING:
            self._countdown_timer.pause()
            self._draw_paused()
        elif state == PAUSED:
            self._countdown_timer.resume()
            self._draw_running()
        elif state == DONE:
            self._countdown_timer.reset()
            self._draw_idle()

    def on_button_b(self) -> None:
        state = self._countdown_timer.state
        if state == INITIAL:
            self._cycle_duration()
            self._renderer.write_text(TEXT_CENTER, self._countdown_timer.label)
            self._renderer.update()
        elif state in (RUNNING, PAUSED, DONE):
            self._countdown_timer.reset()
            self._draw_idle()

    def _cycle_duration(self) -> None:
        self._duration_index = (self._duration_index + 1) % len(DURATIONS_SEC)
        self._countdown_timer.configure(LABELS[self._duration_index], DURATIONS_SEC[self._duration_index])

    def _draw_idle(self) -> None:
        self._renderer.reset()
        self._renderer.write_text(TEXT_CENTER, self._countdown_timer.label)
        self._renderer.update()

    def _restore_ring_progress(self) -> None:
        """Reset the renderer, clearing the screen, then redraw the timer's label and progress."""
        self._renderer.reset()
        self._renderer.write_text(TEXT_CENTER, self._countdown_timer.label)

        timer = self._countdown_timer
        total = timer.total_sec
        expected_cleared = timer.elapsed_sec * RING_SEGMENTS // total if total > 0 else 0
        if expected_cleared > 0:
            self._renderer.clear_ring_segments(expected_cleared)

    def _draw_running(self) -> None:
        self._restore_ring_progress()
        self._update_display()

    def _draw_paused(self) -> None:
        self._renderer.write_text(TEXT_ABOVE_CENTER, "Paused")
        self._renderer.update()

    def _draw_paused_full(self) -> None:
        self._restore_ring_progress()
        self._renderer.write_text(TEXT_BELOW_CENTER, f"-{_format_hms(self._countdown_timer.remaining_sec)}")
        self._renderer.write_text(TEXT_ABOVE_CENTER, "Paused")
        self._renderer.update()

    def _draw_done(self) -> None:
        self._renderer.reset()
        self._renderer.clear_ring_segments(RING_SEGMENTS)
        self._renderer.write_text(TEXT_CENTER, self._countdown_timer.label)
        self._renderer.write_text(TEXT_ABOVE_CENTER, "Done!")
        self._renderer.write_text(TEXT_BELOW_CENTER, "-00:00:00")
        self._renderer.update()

    def _update_display(self) -> None:
        timer = self._countdown_timer
        state = timer.state
        if state == DONE:
            if self._renderer.segments_cleared < RING_SEGMENTS:
                self._draw_done()
            return
        if state != RUNNING:
            return

        total = timer.total_sec
        elapsed = timer.elapsed_sec
        if total > 0:
            expected = elapsed * RING_SEGMENTS // total
            if expected > self._renderer.segments_cleared:
                self._renderer.clear_ring_segments(expected)

        self._renderer.write_text(TEXT_ABOVE_CENTER, _format_hms(elapsed))
        self._renderer.write_text(TEXT_BELOW_CENTER, f"-{_format_hms(timer.remaining_sec)}")
        self._renderer.update()

    def render(self) -> None:
        self._update_display()

    def initialize(self) -> None:
        if self._active:
            return
        self._active = True

        state = self._countdown_timer.state
        if state == RUNNING:
            self._draw_running()
        elif state == PAUSED:
            self._draw_paused_full()
        elif state == DONE:
            self._draw_done()
        else:
            self._draw_idle()

    def deinitialize(self) -> None:
        if not self._active:
            return
        self._active = False
