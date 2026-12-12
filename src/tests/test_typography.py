from __future__ import annotations

import pytest

from displays import calendar, countdown, sensors
from displays.base import ALIGN_CENTER, ALIGN_LEFT, ALIGN_RIGHT
from displays.shared.dates import MONTH_NAMES, WEEKDAY_NAMES
from displays.shared.typography import text_rect, text_size

from _fakes import FakePicoGraphics, bitmap8_ink_box, bitmap8_width


def test_a_hash_is_measured_as_the_widest_digit() -> None:
    # bitmap8 draws "1" narrower than its other digits, which are all as wide as "0".
    assert text_size(FakePicoGraphics(), ("##:##",), 3)[0] == bitmap8_width("00:00", 3)


def test_the_widest_digit_is_measured_on_the_panel() -> None:
    class _WideSevenPanel(FakePicoGraphics):
        def measure_text(self, text: str, scale: int) -> int:
            return super().measure_text(text, scale) + 5 * scale * text.count("7")

    assert text_size(_WideSevenPanel(), ("#",), 1)[0] == bitmap8_width("7", 1) + 5


def test_no_shipped_candidate_text_holds_the_digit_placeholder() -> None:
    literals = (
        *countdown.LABELS,
        countdown.PAUSED_TEXT,
        countdown.DONE_TEXT,
        *WEEKDAY_NAMES,
        *MONTH_NAMES,
        sensors.PLACEHOLDER_TEXT,
        sensors.RANGE_SEPARATOR,
        sensors.WARMING_TEXT,
        calendar.TOMORROW_TEXT,
    )
    assert [text for text in literals if "#" in text] == []


def test_a_cell_is_as_wide_as_its_widest_candidate_and_as_tall_as_its_ink_unless_one_descends() -> None:
    gfx = FakePicoGraphics()
    widest = max(bitmap8_width(name, 2) for name in ("Mon", "Sat", "Aug"))

    assert text_size(gfx, ("Mon", "Sat"), 2) == (bitmap8_width("Mon", 2), 7 * 2)
    assert text_size(gfx, (name for name in ("Mon", "Sat", "Aug")), 2) == (widest, 8 * 2)


def test_every_glyph_gets_the_rows_it_inks() -> None:
    gfx = FakePicoGraphics()
    glyphs = [chr(code) for code in range(32, 127) if chr(code) != "#"]

    assert [glyph for glyph in glyphs if text_size(gfx, (glyph,), 1)[1] != bitmap8_ink_box(glyph, 0, 0, 1)[3]] == []


@pytest.mark.parametrize("align", [ALIGN_LEFT, ALIGN_CENTER, ALIGN_RIGHT], ids=["left", "center", "right"])
def test_a_rect_puts_its_left_edge_centre_or_right_edge_at_x(align: int) -> None:
    width = bitmap8_width("Paused", 3)
    left = {ALIGN_LEFT: 100, ALIGN_CENTER: 100 - width // 2, ALIGN_RIGHT: 100 - width}[align]

    assert text_rect(FakePicoGraphics(), ("Paused",), 3, 100, 8, align) == (left, 8, width, 7 * 3)
