"""The views' one font and its metrics, and their shared text sizes, as bitmap font scales, and margin, all at a UI
scale of 1."""

from micropython import const

FONT = "bitmap8"
FONT_HEIGHT_PX = const(8)

LARGE_TEXT_SCALE = const(3)
SMALL_TEXT_SCALE = const(2)

# The gap between neighbouring texts, icons and graphs, and from one to an edge, measured to ink.
MARGIN_PX = const(8)
# bitmap8's bottom cell row holds only descenders, which values, times, weekday names and labels never use.
DESCENDER_ROWS = const(1)
