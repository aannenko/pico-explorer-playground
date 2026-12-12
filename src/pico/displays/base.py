from micropython import const
from picographics import PicoGraphics  # type: ignore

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

    ``rect`` is ``(x, y, width, height)``.  Only the text is remembered, so a new pen alone doesn't redraw.
    Text wider than the rectangle overdraws its neighbours: ``PicoGraphics.text()`` doesn't clip.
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
        gfx = self._gfx
        gfx.set_pen(self._background)
        gfx.rectangle(self._x, self._y, self._width, self._height)
        if text:
            x = self._x
            if self._align != ALIGN_LEFT:
                spare = self._width - gfx.measure_text(text, scale=self._scale)
                x += spare * self._align // 2
            gfx.set_pen(pen)
            gfx.text(text, x, self._y, scale=self._scale)
        self._text = text
        return True
