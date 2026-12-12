import time

from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.base import Display as _Display
from displays.shared.palette import BLACK, DARK_GRAY, GRAY, LABEL_FOR_SLOT, RED, STREAM_COLORS, WHITE
from displays.shared import icons_p4
from displays.shared.dates import MONTH_NAMES, WEEKDAY_NAMES
from scheduling.event import Event
from utilities.log import log_exception

HORIZON_SEC = const(7 * 24 * 3600)

TOMORROW_TEXT = "Tomorrow"
BADGE_TEXT = "!"

_SEC_PER_MIN = const(60)
_SEC_PER_DAY = const(24 * 3600)
_MIN_PER_HOUR = const(60)
_HOURS_PER_DAY = const(24)
_MS_PER_SEC = const(1000)

_NO_STREAM = const(-1)


def _format_header_time(local_epoch: int) -> tuple[str, str]:
    """Return the header's time and date for ``local_epoch``, e.g. ``("13:08", "Mon 2 Nov")``."""
    fields = time.gmtime(local_epoch)
    month, mday, hour, minute = fields[1:5]
    return f"{hour:02}:{minute:02}", WEEKDAY_NAMES[fields[6]] + " " + str(mday) + " " + MONTH_NAMES[month - 1]


def _format_duration(sec: int) -> str:
    """Return ``sec``, rounded up to whole minutes, as minutes under an hour (``"48m"``), hours and minutes under a
    day (``"9h48"``), else days and hours (``"2d08"``); zero or less is ``"0m"``."""
    # Rounded up: a redraw lands just after its minute starts, so a whole-minute time is that many minutes away on
    # the header's clock.
    minutes = (sec + _SEC_PER_MIN - 1) // _SEC_PER_MIN if sec > 0 else 0
    if minutes < _MIN_PER_HOUR:
        return str(minutes) + "m"
    hours = minutes // _MIN_PER_HOUR
    if hours < _HOURS_PER_DAY:
        return f"{hours}h{minutes % _MIN_PER_HOUR:02}"
    return f"{hours // _HOURS_PER_DAY}d{hours % _HOURS_PER_DAY:02}"


def _fitting_prefix(gfx: PicoGraphics, text: str, room_px: int, text_scale: int) -> str:
    """Return the longest prefix of ``text``, in whole characters, that fits ``room_px``; it may be empty."""
    # Slices only when text doesn't fit, as each slice is a new str.
    length = len(text)
    while length and gfx.measure_text(text, scale=text_scale) > room_px:
        length -= 1
        text = text[:length]
    return text


class Geometry:
    """Pixel layout of the Calendar view, as ``calendar_boot.build_geometry`` builds it: a header over ``slot_count``
    equal slots, each a colour field with room for a progress bar under it, right of a rail of stream glyphs with the
    start times left of it.  The header keeps room after the widest date for the badge that marks a failed source.
    """

    pico_graphics: PicoGraphics
    width: int
    height: int
    header_text_scale: int
    label_text_scale: int
    date_x: int
    badge_r: int
    badge_x: int
    badge_y: int
    badge_text_x: int
    badge_text_y: int
    # A start time, or the weekday of an event in progress since before today, ends at time_right.
    time_right: int
    rail_width: int
    rail_x: int
    field_x: int
    field_pad: int
    text_inset: int
    note_gap: int
    bar_height: int
    field_height: int
    slot_pitch: int
    body_top: int
    slot_count: int


class Display(_Display):
    """Calendar view: an agenda of every stream's events in start order, from those in progress to those starting
    within ``HORIZON_SEC``, redrawn as each minute starts.

    Each event fills a slot: those in progress come first, each with a progress bar, and the first event of each
    later day follows a day header in a slot of its own.  Events beyond the last slot aren't shown, and events
    starting together keep their streams' order.  Labels are drawn as given, cut to fit.  A colour index picks
    ``STREAM_COLORS[index]``, or its last colour for an index past its end.

    Each of ``streams`` is a ``(glyph, color_index, getter)`` triple.  Each of the stream's events fills a field of
    the stream's ``color_index``, beside the glyph on the rail in the event's own colour.  The glyph, an icon as
    ``icons_p4.draw_icon`` takes it, is no wider than the geometry's ``glyph_width`` nor taller than a field.
    The getter ``(now_utc) -> list[Event]`` returns the stream's events in start order; they may include events
    already over or starting after the horizon.  The calendar reads each list only while drawing and never changes
    it.  A getter that raises is logged and left out of that redraw, which draws the other streams under a red date
    with a badge after it; the same mark shows over every stream's events while ``get_refresh_failed`` says a
    source's latest refresh failed.  ``get_utc_time`` returns UTC epoch seconds, and ``to_local`` converts them to
    the local epoch the header, start times and days are drawn in.
    """

    def __init__(
        self,
        geometry: Geometry,
        streams: list,  # list[tuple[int, int, (int) -> list[Event]]]
        get_utc_time,  # () -> int
        to_local,  # (int) -> int
        get_refresh_failed,  # () -> bool
    ) -> None:
        self._geom = geometry
        self._gfx = geometry.pico_graphics
        self._streams = streams
        # Each stream's events, and the index of the next one to show, during a redraw.  Otherwise each holds the
        # shared empty tuple, so no snapshot stays pinned, and no empty list is allocated.
        self._visible: list[list[Event] | tuple[()]] = [()] * len(streams)
        self._cursors = [0] * len(streams)
        self._get_utc_time = get_utc_time
        self._to_local = to_local
        self._get_refresh_failed = get_refresh_failed
        self._active = False
        self._next_redraw_ms = 0

    def initialize(self) -> None:
        if self._active:
            return
        self._active = True
        self._redraw()

    def deinitialize(self) -> None:
        self._active = False

    def render(self) -> None:
        # The wall-clock read allocates, so wait for the minute to change on the alloc-free ticks.
        if time.ticks_diff(time.ticks_ms(), self._next_redraw_ms) >= 0:
            self._redraw()

    def _redraw(self) -> None:
        # Retried a minute on if anything below raises, the time reads included, rather than on every render.
        self._next_redraw_ms = time.ticks_add(time.ticks_ms(), _SEC_PER_MIN * _MS_PER_SEC)
        now_utc = self._get_utc_time()
        now_local = self._to_local(now_utc)
        self._next_redraw_ms = time.ticks_add(
            time.ticks_ms(), (_SEC_PER_MIN - now_local % _SEC_PER_MIN) * _MS_PER_SEC
        )
        try:
            self._draw(now_utc, now_local)
        finally:
            for i in range(len(self._visible)):
                self._visible[i] = ()

    def _draw(self, now_utc: int, now_local: int) -> None:
        window_end = now_utc + HORIZON_SEC
        streams = self._streams
        source_failed = self._get_refresh_failed()
        for i in range(len(streams)):
            self._cursors[i] = 0
            try:
                self._visible[i] = streams[i][2](now_utc)
                self._skip_over(i, now_utc)
            except Exception as exc:
                self._visible[i] = ()
                source_failed = True
                log_exception("[calendar] stream err:", exc)

        geom = self._geom
        gfx = self._gfx
        gfx.set_pen(BLACK)
        gfx.clear()
        self._draw_header(now_local, source_failed)
        gfx.set_pen(DARK_GRAY)
        gfx.rectangle(geom.rail_x - geom.rail_width // 2, geom.body_top, geom.rail_width, geom.height - geom.body_top)

        today = now_local // _SEC_PER_DAY
        day = today
        slot = 0
        while slot < geom.slot_count:
            stream_index = self._next_stream_index(window_end)
            if stream_index == _NO_STREAM:
                break
            event = self._visible[stream_index][self._cursors[stream_index]]
            self._cursors[stream_index] += 1
            self._skip_over(stream_index, now_utc)
            start = event.start_utc
            start_local = self._to_local(start)
            in_progress = start <= now_utc < start + event.duration_sec
            if not in_progress and start_local // _SEC_PER_DAY != day:
                day = start_local // _SEC_PER_DAY
                if slot + 1 == geom.slot_count:
                    break
                self._draw_day_header(slot, start_local, today)
                slot += 1
            self._draw_event(slot, event, self._streams[stream_index], now_utc, start_local, in_progress, today)
            slot += 1
        gfx.update()

    def _skip_over(self, stream_index: int, now_utc: int) -> None:
        """Move stream ``stream_index``'s cursor past the events over by ``now_utc``."""
        # Checked once per cursor move: each check allocates the event's end, an epoch past the small-int range.
        events = self._visible[stream_index]
        cursor = self._cursors[stream_index]
        while cursor < len(events) and _is_over(events[cursor], now_utc):
            cursor += 1
        self._cursors[stream_index] = cursor

    def _next_stream_index(self, window_end: int) -> int:
        """Return the index of the stream whose next event starts first, before ``window_end``, or ``_NO_STREAM``."""
        best_index = _NO_STREAM
        best_start = window_end
        visible = self._visible
        cursors = self._cursors
        for i in range(len(visible)):
            events = visible[i]
            if cursors[i] < len(events):
                start = events[cursors[i]].start_utc
                if start < best_start:
                    best_index = i
                    best_start = start
        return best_index

    def _draw_header(self, now_local: int, source_failed: bool) -> None:
        geom = self._geom
        gfx = self._gfx
        time_text, date_text = _format_header_time(now_local)
        gfx.set_pen(WHITE)
        gfx.text(time_text, 0, 0, scale=geom.header_text_scale)
        gfx.set_pen(RED if source_failed else GRAY)
        gfx.text(date_text, geom.date_x, 0, scale=geom.header_text_scale)
        if source_failed:
            gfx.circle(geom.badge_x, geom.badge_y, geom.badge_r)
            gfx.set_pen(LABEL_FOR_SLOT[RED])
            gfx.text(BADGE_TEXT, geom.badge_text_x, geom.badge_text_y, scale=geom.label_text_scale)

    def _draw_day_header(self, slot: int, start_local: int, today: int) -> None:
        geom = self._geom
        if start_local // _SEC_PER_DAY == today + 1:
            text = TOMORROW_TEXT
        else:
            text = _format_header_time(start_local)[1]
        self._gfx.set_pen(GRAY)
        self._gfx.text(
            text, geom.field_x, geom.body_top + slot * geom.slot_pitch + geom.field_pad, scale=geom.label_text_scale
        )

    def _draw_event(
        self,
        slot: int,
        event: Event,
        stream: tuple,  # tuple[int, int, (int) -> list[Event]]
        now_utc: int,
        start_local: int,
        in_progress: bool,
        today: int,
    ) -> None:
        """Draw ``event`` in ``slot``: its ``stream``'s glyph, its field, label, time left or to go, progress bar and
        start time."""
        geom = self._geom
        gfx = self._gfx
        scale = geom.label_text_scale
        y = geom.body_top + slot * geom.slot_pitch
        text_y = y + geom.field_pad
        field_width = geom.width - geom.field_x
        start = event.start_utc
        glyph, field_color_index, _ = stream
        field_pen = _pen(field_color_index)

        # The rail breaks beside the field, so it doesn't show through the glyph.
        gfx.set_pen(BLACK)
        gfx.rectangle(geom.rail_x - geom.rail_width // 2, y, geom.rail_width, geom.field_height)
        icons_p4.draw_icon(
            gfx,
            glyph,
            geom.rail_x - icons_p4.icon_width(glyph) * scale // 2,
            y + (geom.field_height - icons_p4.icon_height(glyph) * scale) // 2,
            scale,
            pen=_pen(event.color_index),
        )
        gfx.set_pen(field_pen)
        gfx.rectangle(geom.field_x, y, field_width, geom.field_height)

        # Only today's events say how soon they start: a later day's header dates them.
        if in_progress:
            note = _format_duration(start + event.duration_sec - now_utc) + " left"
        elif start_local // _SEC_PER_DAY == today:
            note = "in " + _format_duration(start - now_utc)
        else:
            note = ""
        label_x = geom.field_x + geom.text_inset
        label_end = geom.width - geom.text_inset
        if note:
            note_x = label_end - gfx.measure_text(note, scale=scale)
            label_end = note_x - geom.note_gap
        gfx.set_pen(LABEL_FOR_SLOT[field_pen])
        gfx.text(_fitting_prefix(gfx, event.label, label_end - label_x, scale), label_x, text_y, scale=scale)
        if note:
            gfx.text(note, note_x, text_y, scale=scale)

        if in_progress:
            elapsed_px = field_width * (now_utc - start) // event.duration_sec
            bar_y = y + geom.field_height
            gfx.set_pen(WHITE)
            gfx.rectangle(geom.field_x, bar_y, elapsed_px, geom.bar_height)
            gfx.set_pen(DARK_GRAY)
            gfx.rectangle(geom.field_x + elapsed_px, bar_y, field_width - elapsed_px, geom.bar_height)

        fields = time.gmtime(start_local)
        if in_progress and start_local // _SEC_PER_DAY < today:
            time_text = WEEKDAY_NAMES[fields[6]]
        else:
            time_text = f"{fields[3]:02}:{fields[4]:02}"
        gfx.set_pen(WHITE if in_progress else GRAY)
        gfx.text(time_text, geom.time_right - gfx.measure_text(time_text, scale=scale), text_y, scale=scale)


def _pen(color_index: int) -> int:
    """Return ``STREAM_COLORS[color_index]``, or its last colour for an index past its end."""
    last_index = len(STREAM_COLORS) - 1
    return STREAM_COLORS[color_index if color_index < last_index else last_index]


def _is_over(event: Event, at: int) -> bool:
    """Return whether ``event`` has started and ended by ``at``."""
    start = event.start_utc
    return start < at and start + event.duration_sec <= at