"""The views' shared text metrics: their two text sizes, as bitmap font scales, and their margin, all at a UI scale
of 1, and the font's descender rows."""

from micropython import const

LARGE_TEXT_SCALE = const(3)
SMALL_TEXT_SCALE = const(2)

# The gap between neighbouring texts, icons and graphs, and from one to an edge, measured to ink.
MARGIN_PX = const(8)
# bitmap8's bottom cell row holds only descenders, which values, times, weekday names and labels never use.
DESCENDER_ROWS = const(1)
