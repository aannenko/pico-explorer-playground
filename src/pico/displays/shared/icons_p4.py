import micropython
from picographics import PicoGraphics  # type: ignore

from displays.shared._icons_data import ICONS


def icon_width(icon: int) -> int:
    """Return ``icon``'s width in its own pixels, before any scaling."""
    return ICONS[icon]


def icon_height(icon: int) -> int:
    """Return ``icon``'s height in its own pixels, before any scaling."""
    return ICONS[icon + 1]


def draw_icon(
    gfx: PicoGraphics,
    icon: int,
    x: int,
    y: int,
    scale: int = 1,
    transparent: int = 0,
    pen: int = -1,
) -> None:
    """Draw ``icon``, a handle from ``_icons_data``, not an arbitrary index, with top-left ``(x, y)``, each pixel a
    ``scale``-px square, in its own colour, or every one in ``pen`` unless that is negative.

    Transparent pixels are skipped, so callers must provide the intended background.
    Draws a rectangle per pixel (PicoGraphics' own ``sprite()`` draws nothing
    under ``PEN_P4``), so keep it off per-frame paths.
    """
    _blit(gfx, ICONS, icon, x, y, scale, transparent, pen)


@micropython.viper
def _blit(
    gfx,  # PicoGraphics
    icons,  # bytes
    icon: int,
    x: int,
    y: int,
    scale: int,
    transparent: int,
    pen: int,
):  # -> None
    width = int(icons[icon])
    height = int(icons[icon + 1])
    start = icon + 2
    current_pen = pen
    if pen >= 0:
        gfx.set_pen(pen)
    i = 0
    for row in range(height):
        for col in range(width):
            byte = int(icons[start + (i >> 1)])
            # Two pixels a byte, the left one in the high nibble.
            slot = (byte >> 4) if (i & 1) == 0 else (byte & 0x0F)
            i += 1
            if slot != transparent:
                if pen < 0 and slot != current_pen:
                    gfx.set_pen(slot)
                    current_pen = slot
                gfx.rectangle(x + col * scale, y + row * scale, scale, scale)
