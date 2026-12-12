import time

from picographics import PicoGraphics  # type: ignore

from displays.base import ALIGN_CENTER, TextCell
from displays.shared.header import MONTH_NAMES, WEEKDAY_NAMES
from displays.shared.palette import BLACK, DARK_GRAY, GRAY, WHITE

# Weekday, time and date, top to bottom.
_PENS = (GRAY, WHITE, GRAY)


def _format_badge(local_epoch: int) -> tuple[str, str, str]:
    """Return the badge's weekday, time and date for ``local_epoch``, e.g. ``("Mon", "13:08", "2 Nov")``."""
    fields = time.gmtime(local_epoch)
    month, mday, hour, minute = fields[1:5]
    weekday_start = 3 * fields[6]
    month_start = 3 * (month - 1)
    return (
        WEEKDAY_NAMES[weekday_start:weekday_start + 3],
        f"{hour:02}:{minute:02}",
        str(mday) + " " + MONTH_NAMES[month_start:month_start + 3],
    )


class Geometry:
    """The clock badge's layout, as ``clock_badge_boot.build_geometry`` builds it: a disc of ``radius`` px whose rim
    is a ``border_width``-px black border around a ``ring_width``-px DARK_GRAY ring."""

    pico_graphics: PicoGraphics
    x_center: int
    y_center: int
    radius: int
    ring_width: int
    border_width: int
    # The weekday's, time's and date's text cells, as (x, y, width, height), and their text scales.
    cell_rects: tuple[tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int]]
    cell_scales: tuple[int, int, int]


class ClockBadge:
    """The weekday, time and date in a ring, which the views that show it share.

    A view showing it calls ``draw`` whenever it paints over the badge, entering included, then ``write_clock`` to
    keep the time current.  Both draw texts in the selected font, which must be the one the geometry was built with.
    """

    def __init__(
        self,
        geometry: Geometry,
        get_local_time,  # () -> int
    ) -> None:
        gfx = geometry.pico_graphics
        self._geom = geometry
        self._gfx = gfx
        self._get_local_time = get_local_time
        self._cells = tuple(
            TextCell(gfx, geometry.cell_rects[i], geometry.cell_scales[i], ALIGN_CENTER, BLACK)
            for i in range(len(_PENS))
        )
        self._next_clock_check_ms = 0

    def draw(self) -> None:
        """Paint the whole badge, showing the current time."""
        gfx = self._gfx
        geom = self._geom
        r = geom.radius
        gfx.set_pen(BLACK)
        gfx.circle(geom.x_center, geom.y_center, r)
        r -= geom.border_width
        gfx.set_pen(DARK_GRAY)
        gfx.circle(geom.x_center, geom.y_center, r)
        gfx.set_pen(BLACK)
        gfx.circle(geom.x_center, geom.y_center, r - geom.ring_width)
        for cell in self._cells:
            cell.forget()
        self._next_clock_check_ms = time.ticks_ms()
        self.write_clock()

    def write_clock(self) -> bool:
        """Show the time if a minute boundary has passed since it was last shown; return whether anything was drawn."""
        # The wall-clock read allocates, so do it only once a minute boundary is due.
        now_ms = time.ticks_ms()
        if time.ticks_diff(now_ms, self._next_clock_check_ms) < 0:
            return False
        now = self._get_local_time()
        texts = _format_badge(now)
        drew = False
        cells = self._cells
        for i in range(len(cells)):
            if cells[i].write(texts[i], _PENS[i]):
                drew = True
        # Set once the texts are drawn, so a failed read or write is retried by the next call. No slack: an early read
        # just recomputes a ~1 s deadline, while slack can delay catching the minute rollover by a render.
        self._next_clock_check_ms = time.ticks_add(now_ms, (60 - now % 60) * 1000)
        return drew
