from __future__ import annotations

import math

from displays import sensors
from displays.shared.palette import (
    DARK_GRAY,
    GREEN,
    GREEN_SHADE,
    ORANGE,
    ORANGE_SHADE,
    PINK,
    PINK_SHADE,
    SKY,
    SKY_SHADE,
)
from displays.shared import _icons_data as icons
from displays.shared.icons_p4 import icon_height, icon_width

from _fakes import icon_record


def _ink(icon: int) -> list[tuple[int, int, int]]:
    """``(col, row, slot)`` of each pixel the blitter draws."""
    width, height, data = icon_record(icon)
    pixels: list[tuple[int, int, int]] = []
    for i in range(width * height):
        byte = data[i >> 1]
        slot = byte >> 4 if i % 2 == 0 else byte & 0x0F
        if slot:
            pixels.append((i % width, i // width, slot))
    return pixels


def test_metrics_table() -> None:
    assert sensors.METRICS == (
        (
            icons.UNIT_CELSIUS,
            (icons.ICON_THERMO_BLUE, icons.ICON_THERMO_GREEN, icons.ICON_THERMO_ORANGE, icons.ICON_THERMO_RED),
            1,
            ORANGE,
            ORANGE_SHADE,
            4.0,
            False,
        ),
        (
            icons.UNIT_MBAR,
            (icons.ICON_GAUGE_MIN, icons.ICON_GAUGE_LOW, icons.ICON_GAUGE_HIGH, icons.ICON_GAUGE_MAX),
            0,
            PINK,
            PINK_SHADE,
            10.0,
            False,
        ),
        (
            icons.UNIT_PERCENT,
            (icons.ICON_DROP_LOW, icons.ICON_DROP_MED, icons.ICON_DROP_HIGH, icons.ICON_DROP_MAX),
            1,
            SKY,
            SKY_SHADE,
            20.0,
            False,
        ),
        (
            icons.UNIT_KOHM,
            (icons.ICON_MASK_RED, icons.ICON_MASK_ORANGE, icons.ICON_MASK_GREEN, icons.ICON_MASK_BLUE),
            1,
            GREEN,
            GREEN_SHADE,
            math.log(2),
            True,
        ),
    )


def _ink_box(icon: int) -> tuple[int, int, int, int]:
    """``(left, top, right, bottom)`` of the pixels the blitter draws."""
    cols = [col for col, _row, _slot in _ink(icon)]
    rows = [row for _col, row, _slot in _ink(icon)]
    return (min(cols), min(rows), max(cols), max(rows))


def test_band_icons_are_trimmed_to_their_ink_and_share_a_size_per_metric() -> None:
    # Widths may differ across metrics; one row budget must scale every band's native height alike.
    assert len({icon_height(icon) for _unit, band_icons, *_ in sensors.METRICS for icon in band_icons}) == 1
    for _unit, band_icons, *_rest in sensors.METRICS:
        assert len({(icon_width(icon), icon_height(icon)) for icon in band_icons}) == 1
        for icon in band_icons:
            assert _ink_box(icon) == (0, 0, icon_width(icon) - 1, icon_height(icon) - 1)


def test_units_are_dark_gray_art_trimmed_to_their_ink() -> None:
    for unit, *_rest in sensors.METRICS:
        assert _ink_box(unit) == (0, 0, icon_width(unit) - 1, icon_height(unit) - 1)
        assert {slot for _col, _row, slot in _ink(unit)} == {DARK_GRAY}
