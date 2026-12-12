from __future__ import annotations

import time

import pytest

from _fakes import FakePicoGraphics
from displays import calendar, calendar_boot

_DAY_SEC = 86400


class TestFormatHeaderTime:
    @pytest.mark.parametrize(
        "fields, header",
        [
            ((2026, 4, 10, 17, 56, 0, 0, 0), ("17:56", "Fri 10 Apr")),
            ((2026, 1, 1, 0, 0, 0, 0, 0), ("00:00", "Thu 1 Jan")),
        ],
    )
    def test_formats_a_zero_padded_24_hour_time_and_a_date_with_an_unpadded_day(self, fields, header):
        assert calendar._format_header_time(time.mktime(fields)) == header


class TestHeaderDateX:
    def test_date_starts_after_the_widest_time_and_a_space(self):
        gfx = FakePicoGraphics()

        assert calendar_boot._header_date_x(gfx, 3) == 75  # "00:00" 63 px + a space's 12 px advance


class TestHeaderFits:
    def _widest_header_px(self, gfx: FakePicoGraphics, scale: int) -> int:
        """The widest header over two years of days, its date placed at ``_header_date_x``."""
        start = time.mktime((2026, 1, 1, 0, 0, 0, 0, 0))
        date_x = calendar_boot._header_date_x(gfx, scale)
        return max(
            date_x + gfx.measure_text(calendar._format_header_time(start + day * _DAY_SEC)[1], scale=scale)
            for day in range(731)
        )

    @pytest.mark.parametrize("scale, fits", [(3, True), (4, False)])
    def test_the_header_fits_the_panel_at_the_shipped_scale_but_not_the_next(self, scale, fits):
        """bitmap8/scale 3 must clear the 240 px Explorer, or the Calendar view halts."""
        gfx = FakePicoGraphics()
        width, _height = gfx.get_bounds()

        assert calendar_boot._header_fits(gfx, scale, width) is fits

    def test_boundary_is_the_widest_real_header(self):
        """The check must bound every date the formatter emits, and no more: it fits exactly the widest one."""
        gfx = FakePicoGraphics()
        widest = self._widest_header_px(gfx, 3)

        assert widest == 222
        assert calendar_boot._header_fits(gfx, 3, widest)
        assert not calendar_boot._header_fits(gfx, 3, widest - 1)
