"""Measures the date and time texts for the views' layouts, which only composition runs: it hands them values
alone, as ``app.release_boot_modules`` unloads it once the app is composed."""

from picographics import PicoGraphics  # type: ignore

from displays.shared.header import MONTH_NAMES, WEEKDAY_NAMES

# bitmap8 draws '1' narrower than every other digit.
WIDEST_TIME_TEXT = "00:00"
WIDEST_MDAY_TEXT = "20"


def header_date_x(pico_graphics: PicoGraphics, font: str, text_scale: int) -> int:
    """Return where the header's date starts: after the widest time and a space, so it never moves.

    Sets ``font`` first because ``measure_text`` uses the currently selected font.
    """
    pico_graphics.set_font(font)
    # A space's advance is its width plus one glyph spacing, which is text_scale px.
    return (
        pico_graphics.measure_text(WIDEST_TIME_TEXT, scale=text_scale)
        + pico_graphics.measure_text(" ", scale=text_scale)
        + text_scale
    )


def header_fits(pico_graphics: PicoGraphics, font: str, text_scale: int, width: int) -> bool:
    """Return whether every header ``format_header_time`` can produce fits ``width`` px with its date at
    ``header_date_x``.

    ``PicoGraphics.text()`` clips silently, so check the fit before drawing.  Selects ``font``, as
    ``header_date_x`` does.
    """
    date_x = header_date_x(pico_graphics, font, text_scale)
    return date_x + pico_graphics.measure_text(widest_date(pico_graphics, text_scale), scale=text_scale) <= width


def widest_date(pico_graphics: PicoGraphics, text_scale: int) -> str:
    """Return a widest date for the selected bitmap8 font."""
    return (
        widest_name(pico_graphics, WEEKDAY_NAMES, text_scale)
        + " " + WIDEST_MDAY_TEXT + " "
        + widest_name(pico_graphics, MONTH_NAMES, text_scale)
    )


def widest_name(pico_graphics: PicoGraphics, names: str, text_scale: int) -> str:
    """Return the widest of the three-character names packed in ``names``."""
    widest = ""
    widest_px = -1
    for i in range(0, len(names), 3):
        name = names[i:i + 3]
        name_px = pico_graphics.measure_text(name, scale=text_scale)
        if name_px > widest_px:
            widest = name
            widest_px = name_px
    return widest
