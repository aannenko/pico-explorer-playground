"""The Calendar view's layout, which only composition runs: it hands the view values and runtime objects alone, as
``app.release_boot_modules`` unloads it once the app is composed."""

from micropython import const
from picographics import PicoGraphics  # type: ignore

from displays.calendar import BADGE_TEXT, TOMORROW_TEXT, Geometry
from displays.shared.header import WEEKDAY_NAMES
from displays.shared.header_boot import WIDEST_TIME_TEXT, header_date_x, header_fits, widest_date, widest_name
from displays.shared.typography import LARGE_TEXT_SCALE, SMALL_TEXT_SCALE

_BODY_MARGIN_PX = const(3)
# bitmap8's bottom cell row holds only descenders, which labels never use.
_DESCENDER_ROWS = const(1)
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


def build_geometry(
    pico_graphics: PicoGraphics,
    font: str,
    font_height: int,
    ui_scale: int,
    glyph_width: int,
    glyph_height: int,
) -> Geometry:
    """Return the Calendar view's layout.

    ``glyph_width`` and ``glyph_height`` bound the art in its native pixels; glyphs are drawn at the small text's
    scale.  Raises ``RuntimeError`` unless the header, failed-source badge, glyphs, day headings and at least two
    slots fit.
    """
    geom = Geometry()
    geom.pico_graphics = pico_graphics
    geom.width, geom.height = pico_graphics.get_bounds()
    geom.font = font
    header_text_scale = LARGE_TEXT_SCALE * ui_scale
    label_text_scale = SMALL_TEXT_SCALE * ui_scale

    # The badge sits after the date, as far from it as the header's characters are from one another.
    geom.badge_r = _BADGE_R_PX * ui_scale
    badge_room = 2 * geom.badge_r + 1 + header_text_scale
    if not header_fits(pico_graphics, font, header_text_scale, geom.width - badge_room):
        raise RuntimeError("calendar geometry: no room for header (font/scale too large)")
    geom.header_text_scale = header_text_scale
    geom.date_x = header_date_x(pico_graphics, font, header_text_scale)
    geom.label_text_scale = label_text_scale
    geom.badge_x = geom.width - geom.badge_r - 1
    geom.badge_y = ((font_height - _DESCENDER_ROWS) * header_text_scale - 1) // 2
    geom.badge_text_x = geom.badge_x - pico_graphics.measure_text(BADGE_TEXT, scale=label_text_scale) // 2
    geom.badge_text_y = geom.badge_y - (font_height - _DESCENDER_ROWS) * label_text_scale // 2

    geom.time_right = max(
        pico_graphics.measure_text(WIDEST_TIME_TEXT, scale=label_text_scale),
        pico_graphics.measure_text(widest_name(pico_graphics, WEEKDAY_NAMES, label_text_scale),
                                   scale=label_text_scale),
    )
    glyph_cell_width = glyph_width * label_text_scale
    glyph_gap = _GLYPH_GAP_PX * ui_scale
    geom.rail_width = _RAIL_PX * ui_scale
    geom.rail_x = geom.time_right + glyph_gap + glyph_cell_width // 2
    geom.field_x = geom.time_right + 2 * glyph_gap + glyph_cell_width

    geom.field_pad = _FIELD_PAD_PX * ui_scale
    geom.text_inset = _TEXT_INSET_PX * ui_scale
    geom.note_gap = _NOTE_GAP_PX * ui_scale
    geom.bar_height = _BAR_PX * ui_scale
    geom.field_height = (font_height - _DESCENDER_ROWS) * label_text_scale + 2 * geom.field_pad
    slot_gap = _SLOT_GAP_PX * ui_scale
    geom.slot_pitch = geom.field_height + geom.bar_height + slot_gap
    geom.body_top = font_height * header_text_scale + _BODY_MARGIN_PX * ui_scale
    # A day header takes a slot, and the event after it another.
    geom.slot_count = (geom.height - geom.body_top + slot_gap) // geom.slot_pitch
    if geom.slot_count < 2:
        raise RuntimeError("calendar geometry: no room for two slots (font/scale too large)")
    if glyph_height * label_text_scale > geom.field_height:
        raise RuntimeError("calendar geometry: glyph taller than field")
    room = geom.width - geom.field_x
    if room <= 2 * geom.text_inset or any(
        pico_graphics.measure_text(text, scale=label_text_scale) > room
        for text in (TOMORROW_TEXT, widest_date(pico_graphics, label_text_scale))
    ):
        raise RuntimeError("calendar geometry: no room for field or day heading")
    if geom.badge_y < geom.badge_r or geom.badge_text_y < 0:
        raise RuntimeError("calendar geometry: badge taller than header")
    return geom
