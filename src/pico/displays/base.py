from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.shared.palette import LABEL_FOR_SLOT, RED

# TextCell alignments: how many halves of the spare width go left of the text.
ALIGN_LEFT = const(0)
ALIGN_CENTER = const(1)
ALIGN_RIGHT = const(2)


class Display:
    """Base class for a view: one full screen of the app.

    An ``on_button_a`` / ``on_button_b`` override must redraw what the press
    changed before returning: the press restarts the view's redraw cadence, so
    the next scheduled render is a full period away.

    A view must never select a font: every layout measures, and every view draws, in typography's ``FONT``, which
    composition selects once for the panel they all share.
    """

    refresh_period_ms = 1000  # 0 renders every scheduler tick

    def initialize(self) -> None:
        """Enter the view; must produce a complete first render."""
        pass

    def deinitialize(self) -> None:
        pass

    def render(self) -> None:
        """Redraw whatever has changed since the last draw."""
        pass

    def on_button_a(self) -> None:
        pass

    def on_button_b(self) -> None:
        pass


class RefreshGate:
    """Tick-count throttle for a view's redraw cadence.

    A ``period_ticks`` below 1 counts as 1.
    """

    def __init__(self, period_ticks: int) -> None:
        self._period = period_ticks if period_ticks > 1 else 1
        self._count = 0

    def reset(self) -> None:
        self._count = 0

    def admit_tick(self) -> bool:
        """Count one tick; return True if it completes the period."""
        self._count += 1
        if self._count >= self._period:
            self._count = 0
            return True
        return False


class TextCell:
    """A text slot that erases its rectangle to ``background`` and redraws only when its text changes.

    ``rect`` is ``(x, y, width, height)``, and texts must be single lines of printable ASCII.  Only widths are checked:
    the rectangle must be tall enough for every text written to it, and a text wider than it, a layout bug, is logged
    and shown from its start, cut to the rectangle, on red.  The panel must be unclipped while a cell writes: an
    overflow sets a clip, then removes it.  Only the text is remembered, so a new pen alone doesn't redraw.
    """

    def __init__(
        self,
        gfx: PicoGraphics,
        rect: tuple[int, int, int, int],
        scale: int,
        align: int,
        background: int,
    ) -> None:
        self._gfx = gfx
        self._x, self._y, self._width, self._height = rect
        self._scale = scale
        self._align = align
        self._background = background
        self._text: str | None = None

    def forget(self) -> None:
        """Make the next ``write`` draw; call after the screen is cleared."""
        self._text = None

    def write(self, text: str, pen: int) -> bool:
        """Show ``text`` in ``pen`` unless it is already shown; return whether anything was drawn."""
        if text == self._text:
            return False
        # Remembered only once drawn, so a write cut short by an exception is redone by the next one.
        self._text = None
        # Reads self._gfx at each use and holds no try block: a local or a try would push this frame past the 11 words
        # MicroPython keeps on the C stack, and every call would then try to allocate it on the heap.
        spare = self._width - self._gfx.measure_text(text, scale=self._scale) if text else self._width
        if spare < 0:
            self._draw_overflow(text)
        else:
            self._gfx.set_pen(self._background)
            self._gfx.rectangle(self._x, self._y, self._width, self._height)
            if text:
                self._gfx.set_pen(pen)
                self._gfx.text(text, self._x + spare * self._align // 2, self._y, scale=self._scale)
        self._text = text
        return True

    def _draw_overflow(self, text: str) -> None:
        gfx = self._gfx
        x = self._x
        y = self._y
        gfx.set_pen(RED)
        gfx.rectangle(x, y, self._width, self._height)
        gfx.set_clip(x, y, self._width, self._height)
        try:
            gfx.set_pen(LABEL_FOR_SLOT[RED])
            gfx.text(text, x, y, scale=self._scale)
        finally:
            # clear() fills only the clip, so a clip left behind would cut the next repaint short.
            gfx.remove_clip()
        # Printed piece by piece: formatting one string would allocate, and a MemoryError here would keep the marker
        # off the panel.
        print("[cell]", text, "overflows its cell at x, y, width", x, y, self._width)
