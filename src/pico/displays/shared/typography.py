"""The views' one font, its metrics and how layouts size text cells in it, and the views' shared text sizes, as
bitmap font scales, and margin, all at a UI scale of 1."""

from micropython import const
from picographics import PicoGraphics  # type: ignore

FONT = "bitmap8"
FONT_HEIGHT_PX = const(8)
# bitmap8's bottom cell row, which only the DESCENDERS glyphs ink.
DESCENDER_ROWS = const(1)
INK_ROWS = const(FONT_HEIGHT_PX - DESCENDER_ROWS)
DESCENDERS = (",", ";", "g", "j", "p", "q", "y")

LARGE_TEXT_SCALE = const(3)
SMALL_TEXT_SCALE = const(2)

# The gap between neighbouring texts, icons and graphs, and from one to an edge, measured to ink.
MARGIN_PX = const(8)


def text_size(pico_graphics: PicoGraphics, candidates, scale: int) -> tuple[int, int]:  # candidates: Iterable[str]
    """Return the ``(width, height)`` of the smallest text cell that holds each of ``candidates`` at ``scale``, where
    a ``#`` stands for any digit: as wide as the widest, and as tall as the font if a candidate inks the descender
    row, else as its ink rows.

    ``#`` is reserved, so a candidate can't show one.  ``candidates`` is iterated once, so it may be a generator.
    """
    digit = _widest_digit(pico_graphics, scale)
    width = 0
    descends = False
    for text in candidates:
        width = max(width, pico_graphics.measure_text(text.replace("#", digit), scale=scale))
        if not descends:
            for glyph in DESCENDERS:
                if text.find(glyph) >= 0:
                    descends = True
    return width, (FONT_HEIGHT_PX if descends else INK_ROWS) * scale


def text_rect(
    pico_graphics: PicoGraphics,
    candidates,  # Iterable[str]
    scale: int,
    x: int,
    y: int,
    align: int,
) -> tuple[int, int, int, int]:
    """Return the ``text_size`` cell of ``candidates`` as ``(x, y, width, height)``: its top at ``y``, and its left
    edge, centre or right edge at ``x`` for an ``align`` of ``ALIGN_LEFT``, ``ALIGN_CENTER`` or ``ALIGN_RIGHT``."""
    width, height = text_size(pico_graphics, candidates, scale)
    return (x - width * align // 2, y, width, height)


def _widest_digit(pico_graphics: PicoGraphics, scale: int) -> str:
    widest = ""
    widest_px = -1
    for d in range(10):
        # From an int: indexing or iterating a str would intern each character.
        digit = str(d)
        digit_px = pico_graphics.measure_text(digit, scale=scale)
        if digit_px > widest_px:
            widest = digit
            widest_px = digit_px
    return widest
