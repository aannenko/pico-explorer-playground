from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from displays.base import ALIGN_CENTER, ALIGN_LEFT, ALIGN_RIGHT, TextCell
from displays.shared.palette import BLACK, DARK_GRAY, LABEL_FOR_SLOT, RED

from _fakes import FakePicoGraphics, bitmap8_width

_TEXT = "12:34"
_SCALE = 2
# Shorter than the font's 16 rows at this scale, so a clip to the font's height would show.
_HEIGHT = 14
_FITTING_RECT = (10, 20, bitmap8_width(_TEXT, _SCALE), _HEIGHT)
_NARROW_RECT = (10, 20, bitmap8_width(_TEXT, _SCALE) - 1, _HEIGHT)


@pytest.mark.parametrize("align", [ALIGN_LEFT, ALIGN_CENTER, ALIGN_RIGHT], ids=["left", "center", "right"])
def test_a_text_as_wide_as_the_cell_draws_in_its_pen_on_the_background(align: int) -> None:
    gfx = FakePicoGraphics()
    cell = TextCell(gfx, _FITTING_RECT, _SCALE, align, BLACK)

    assert cell.write(_TEXT, DARK_GRAY)

    assert gfx.calls == [
        ("set_pen", (BLACK,), {}),
        ("rectangle", _FITTING_RECT, {}),
        ("set_pen", (DARK_GRAY,), {}),
        ("text", (_TEXT, 10, 20), {"scale": _SCALE}),
    ]


@pytest.mark.parametrize("align", [ALIGN_LEFT, ALIGN_CENTER, ALIGN_RIGHT], ids=["left", "center", "right"])
def test_a_text_wider_than_the_cell_shows_from_its_start_cut_to_the_cell_on_red_and_is_logged_once(
    align: int, text_overflows: list[str], capsys
) -> None:
    gfx = FakePicoGraphics()
    cell = TextCell(gfx, _NARROW_RECT, _SCALE, align, BLACK)

    assert cell.write(_TEXT, DARK_GRAY)

    assert gfx.calls == [
        ("set_pen", (RED,), {}),
        ("rectangle", _NARROW_RECT, {}),
        ("set_clip", _NARROW_RECT, {}),
        ("set_pen", (LABEL_FOR_SLOT[RED],), {}),
        ("text", (_TEXT, 10, 20), {"scale": _SCALE}),
        ("remove_clip", (), {}),
    ]
    assert text_overflows == [_TEXT]
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and _TEXT in lines[0]

    gfx.calls.clear()
    assert not cell.write(_TEXT, DARK_GRAY)
    assert gfx.calls == []
    assert capsys.readouterr().out == ""
    text_overflows.clear()


def test_a_fitting_text_after_an_overflow_erases_the_red_and_draws_unclipped(text_overflows: list[str]) -> None:
    gfx = FakePicoGraphics()
    cell = TextCell(gfx, _NARROW_RECT, _SCALE, ALIGN_LEFT, BLACK)
    cell.write(_TEXT, DARK_GRAY)
    text_overflows.clear()
    gfx.calls.clear()

    assert cell.write("1:23", DARK_GRAY)

    assert gfx.calls == [
        ("set_pen", (BLACK,), {}),
        ("rectangle", _NARROW_RECT, {}),
        ("set_pen", (DARK_GRAY,), {}),
        ("text", ("1:23", 10, 20), {"scale": _SCALE}),
    ]


def test_an_overflow_cut_short_removes_the_clip_and_the_next_write_redraws_even_the_text_shown_before(
    text_overflows: list[str], monkeypatch
) -> None:
    gfx = FakePicoGraphics()
    cell = TextCell(gfx, _NARROW_RECT, _SCALE, ALIGN_LEFT, BLACK)
    cell.write("1:23", DARK_GRAY)

    def failing_text(text: str, x: int, y: int, *, scale: int) -> None:
        raise MemoryError

    with monkeypatch.context() as failing:
        failing.setattr(gfx, "text", failing_text)
        with pytest.raises(MemoryError):
            cell.write(_TEXT, DARK_GRAY)
    assert gfx.calls[-1] == ("remove_clip", (), {})

    gfx.calls.clear()
    assert cell.write("1:23", DARK_GRAY)
    assert ("text", ("1:23", 10, 20), {"scale": _SCALE}) in gfx.calls
    text_overflows.clear()


def test_the_guard_fails_a_test_that_overflows_without_expecting_it(tmp_path: Path) -> None:
    probe = tmp_path / "test_probe.py"
    probe.write_text(
        "from displays.base import ALIGN_LEFT, TextCell\n"
        "from _fakes import FakePicoGraphics\n"
        "\n"
        "\n"
        "def test_overflowing_without_expecting_it():\n"
        "    TextCell(FakePicoGraphics(), (0, 0, 1, 8), 1, ALIGN_LEFT, 0).write('wide', 1)\n",
        encoding="utf-8",
    )
    tests_dir = str(Path(__file__).resolve().parent)
    python_path = os.pathsep.join(filter(None, (tests_dir, os.environ.get("PYTHONPATH"))))

    # The probe loads this suite's conftest as a plugin, so it runs under the same guard.
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "conftest", str(probe)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": python_path},
    )

    assert "1 passed, 1 error" in result.stdout, result.stdout
    assert "texts overflowed their TextCell" in result.stdout, result.stdout
