"""The Calendar view's layout, which only composition runs: it hands the view values and runtime objects alone, as
``app.release_boot_modules`` unloads it once the app is composed."""

from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.calendar import BADGE_TEXT, TOMORROW_TEXT, Geometry
from displays.shared.dates import MONTH_NAMES, WEEKDAY_NAMES
from displays.shared.typography import FONT_HEIGHT_PX, INK_ROWS, LARGE_TEXT_SCALE, SMALL_TEXT_SCALE, text_size

# The header's time and the start times, as the view prints them.
_TIME_TEXT = "##:##"
_BODY_MARGIN_PX = const(3)
# Above and below a field's text.
_FIELD_PAD_PX = const(4)
# From a field's left and right edges to its texts.
_TEXT_INSET_PX = const(4)
# Between a label and the time left or to go.
_NOTE_GAP_PX = const(6)
_BAR_PX = const(4)
_SLOT_GAP_PX = const(5)
_RAIL_PX = const(2)
# Either side of a glyph: to the start times and to the fields.
_GLYPH_GAP_PX = const(8)
_BADGE_R_PX = const(7)


def build_geometry(pico_graphics: PicoGraphics, ui_scale: int, glyph_width: int, glyph_height: int) -> Geometry:
    """Return the Calendar view's layout.

    ``glyph_width`` and ``glyph_height`` bound the art in its native pixels; glyphs are drawn at the small text's
    scale.  Raises ``RuntimeError`` unless the header, failed-source badge, glyphs, day headings and at least two
    slots fit.
    """
    geom = Geometry()
    geom.pico_graphics = pico_graphics
    geom.width, geom.height = pico_graphics.get_bounds()
    header_text_scale = LARGE_TEXT_SCALE * ui_scale
    label_text_scale = SMALL_TEXT_SCALE * ui_scale

    # The badge sits after the date, as far from it as the header's characters are from one another.
    geom.badge_r = _BADGE_R_PX * ui_scale
    badge_room = 2 * geom.badge_r + 1 + header_text_scale
    if not _header_fits(pico_graphics, header_text_scale, geom.width - badge_room):
        raise RuntimeError("calendar geometry: no room for header")
    geom.header_text_scale = header_text_scale
    geom.date_x = _header_date_x(pico_graphics, header_text_scale)
    geom.label_text_scale = label_text_scale
    geom.badge_x = geom.width - geom.badge_r - 1
    geom.badge_y = (INK_ROWS * header_text_scale - 1) // 2
    geom.badge_text_x = geom.badge_x - pico_graphics.measure_text(BADGE_TEXT, scale=label_text_scale) // 2
    geom.badge_text_y = geom.badge_y - INK_ROWS * label_text_scale // 2

    geom.time_right = text_size(pico_graphics, (_TIME_TEXT,) + WEEKDAY_NAMES, label_text_scale)[0]
    glyph_cell_width = glyph_width * label_text_scale
    glyph_gap = _GLYPH_GAP_PX * ui_scale
    geom.rail_width = _RAIL_PX * ui_scale
    geom.rail_x = geom.time_right + glyph_gap + glyph_cell_width // 2
    geom.field_x = geom.time_right + 2 * glyph_gap + glyph_cell_width

    geom.field_pad = _FIELD_PAD_PX * ui_scale
    geom.text_inset = _TEXT_INSET_PX * ui_scale
    geom.note_gap = _NOTE_GAP_PX * ui_scale
    geom.bar_height = _BAR_PX * ui_scale
    geom.field_height = INK_ROWS * label_text_scale + 2 * geom.field_pad
    slot_gap = _SLOT_GAP_PX * ui_scale
    geom.slot_pitch = geom.field_height + geom.bar_height + slot_gap
    geom.body_top = FONT_HEIGHT_PX * header_text_scale + _BODY_MARGIN_PX * ui_scale
    # A day header takes a slot, and the event after it another.
    geom.slot_count = (geom.height - geom.body_top + slot_gap) // geom.slot_pitch
    if geom.slot_count < 2:
        raise RuntimeError("calendar geometry: no room for two slots")
    if glyph_height * label_text_scale > geom.field_height:
        raise RuntimeError("calendar geometry: glyph taller than field")
    room = geom.width - geom.field_x
    if room <= 2 * geom.text_inset or any(
        text_size(pico_graphics, texts, label_text_scale)[0] > room for texts in ((TOMORROW_TEXT,), _date_texts())
    ):
        raise RuntimeError("calendar geometry: no room for field or day heading")
    if geom.badge_y < geom.badge_r or geom.badge_text_y < 0:
        raise RuntimeError("calendar geometry: badge taller than header")
    return geom


def _header_date_x(pico_graphics: PicoGraphics, text_scale: int) -> int:
    """Return where the header's date starts: after the widest time and a space, so it never moves."""
    # A space's advance is its width plus one glyph spacing, which is text_scale px.
    return (
        text_size(pico_graphics, (_TIME_TEXT,), text_scale)[0]
        + pico_graphics.measure_text(" ", scale=text_scale)
        + text_scale
    )


def _header_fits(pico_graphics: PicoGraphics, text_scale: int, width: int) -> bool:
    """Return whether every header the view prints fits ``width`` px with its date at ``_header_date_x``.

    ``PicoGraphics.text()`` clips silently, so check the fit before drawing.
    """
    return _header_date_x(pico_graphics, text_scale) + text_size(pico_graphics, _date_texts(), text_scale)[0] <= width


def _date_texts():  # -> Iterator[str]
    """Yield every date ``calendar._format_header_time`` prints, the day of the month as ``##``."""
    for weekday in WEEKDAY_NAMES:
        for month in MONTH_NAMES:
            yield weekday + " ## " + month
