from __future__ import annotations

import importlib.util
import re
import sys
from types import ModuleType

import pytest

from displays.shared.palette import PALETTE_RGB
from displays.shared import _icons_data, icons_p4

from _fakes import add_icon
from conftest import PICO_SRC


class FakeGfx:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def set_pen(self, pen: int) -> None:
        self.calls.append(("set_pen", pen))

    def rectangle(self, x: int, y: int, w: int, h: int) -> None:
        self.calls.append(("rectangle", x, y, w, h))


# A 2x2 icon: nibbles (row-major, high nibble = left pixel)
#   (0,0)=4  (1,0)=0   ->  byte 0x40
#   (0,1)=0  (1,1)=5   ->  byte 0x05
_ICON_2x2 = add_icon(2, 2, bytes([0x40, 0x05]))


@pytest.mark.parametrize(
    "scale, calls",
    [
        (1, [("set_pen", 4), ("rectangle", 10, 20, 1, 1), ("set_pen", 5), ("rectangle", 11, 21, 1, 1)]),
        (
            3,
            [
                ("set_pen", 4), ("rectangle", 10, 20, 3, 3),     # (0,0) -> col0,row0
                ("set_pen", 5), ("rectangle", 13, 23, 3, 3),     # (1,1) -> col1,row1
            ],
        ),
    ],
)
def test_draws_each_non_zero_nibble_as_a_scale_px_square_in_its_slot(scale: int, calls: list[tuple]) -> None:
    gfx = FakeGfx()
    icons_p4.draw_icon(gfx, _ICON_2x2, x=10, y=20, scale=scale)
    assert gfx.calls == calls


@pytest.mark.parametrize(
    "icon, calls",
    [
        # 2x1 icon: (0,0)=4, (1,0)=5  -> byte 0x45
        pytest.param(
            add_icon(2, 1, bytes([0x45])), [("set_pen", 5), ("rectangle", 1, 0, 1, 1)], id="that slot skipped"
        ),
        # (0,0)=0, (1,0)=5 -> byte 0x05
        pytest.param(
            add_icon(2, 1, bytes([0x05])),
            [("set_pen", 0), ("rectangle", 0, 0, 1, 1), ("set_pen", 5), ("rectangle", 1, 0, 1, 1)],
            id="slot zero drawn",
        ),
    ],
)
def test_a_transparent_override_skips_that_slot_instead_of_zero(
    icon: int, calls: list[tuple]
) -> None:
    gfx = FakeGfx()
    icons_p4.draw_icon(gfx, icon, x=0, y=0, scale=1, transparent=4)
    assert gfx.calls == calls


def test_pixels_sharing_a_slot_set_its_pen_once_even_across_a_transparent_gap() -> None:
    gfx = FakeGfx()
    # 4x1 icon: 5, 5, 0, 5 -> bytes 0x55 0x05
    icons_p4.draw_icon(gfx, add_icon(4, 1, bytes([0x55, 0x05])), x=0, y=0, scale=1)
    assert gfx.calls == [
        ("set_pen", 5), ("rectangle", 0, 0, 1, 1), ("rectangle", 1, 0, 1, 1), ("rectangle", 3, 0, 1, 1),
    ]


@pytest.mark.parametrize(
    "icon, transparent, pen, calls",
    [
        pytest.param(
            _ICON_2x2, 0, 7, [("set_pen", 7), ("rectangle", 10, 20, 1, 1), ("rectangle", 11, 21, 1, 1)], id="a colour"
        ),
        # 2x1 icon: (0,0)=4, (1,0)=0 -> byte 0x40; slot 4 is transparent, so only slot 0's pixel takes the pen.
        pytest.param(
            add_icon(2, 1, bytes([0x40])), 4, 0, [("set_pen", 0), ("rectangle", 11, 20, 1, 1)],
            id="black, with slot 4 transparent",
        ),
    ],
)
def test_a_pen_draws_every_opaque_pixel_in_it_whatever_its_own_colour(
    icon: int, transparent: int, pen: int, calls: list[tuple]
) -> None:
    gfx = FakeGfx()
    icons_p4.draw_icon(gfx, icon, x=10, y=20, scale=1, transparent=transparent, pen=pen)
    assert gfx.calls == calls


def test_real_icon_decodes_within_bounds_and_palette() -> None:
    gfx = FakeGfx()
    w = icons_p4.icon_width(_icons_data.ICON_THERMO_RED)
    h = icons_p4.icon_height(_icons_data.ICON_THERMO_RED)
    assert (w, h) == (10, 14)
    icons_p4.draw_icon(gfx, _icons_data.ICON_THERMO_RED, x=0, y=0, scale=2)
    pens = [c[1] for c in gfx.calls if c[0] == "set_pen"]
    rects = [c for c in gfx.calls if c[0] == "rectangle"]
    assert pens, "expected at least one drawn pixel"
    for pen in pens:
        assert 0 < pen <= 15, "transparent (0) must never be drawn; pens are slots"
    for _name, x, y, rw, rh in rects:
        assert (rw, rh) == (2, 2)
        assert 0 <= x < w * 2 and 0 <= y < h * 2

def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("icons_to_p4", PICO_SRC.parent / "tools" / "icons-to-p4.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def _handles() -> dict[str, int]:
    return {name: value for name, value in vars(_icons_data).items() if name.isupper() and name != "ICONS"}


def test_handles_chain_through_the_blob_from_its_pad_to_its_end() -> None:
    blob = _icons_data.ICONS
    end = 1
    for handle in sorted(_handles().values()):
        assert handle == end
        end = handle + 2 + (blob[handle] * blob[handle + 1] + 1) // 2
    assert end == len(blob)


def test_each_record_is_a_line_of_escaped_bytes_ending_in_its_icons_name() -> None:
    # update-icons.cmd names changed icons from changed record lines, each ending in its icon's name.
    source = (PICO_SRC / "displays" / "shared" / "_icons_data.py").read_text(encoding="utf-8")
    records = re.findall(r"^    b'(?:\\x[0-9a-f]{2})+'  # (\S+)$", source, re.MULTILINE)
    assert records == sorted(_handles(), key=_handles().get)

def test_each_icon_holds_its_png_as_the_generator_packs_it() -> None:
    image = pytest.importorskip("PIL.Image")
    generator = _generator()
    pngs = {png.stem.upper(): png for png in (PICO_SRC.parent / "assets").glob("*.png")}
    assert sorted(pngs) == sorted(_handles())
    for name, png in pngs.items():
        data, width, height = generator._pack(image.open(png), name)
        handle = _handles()[name]
        assert _icons_data.ICONS[handle:handle + 2 + len(data)] == bytes((width, height)) + data, name


def test_a_record_after_an_odd_pixel_count_starts_at_the_next_whole_byte(tmp_path, monkeypatch) -> None:
    image = pytest.importorskip("PIL.Image")
    generator = _generator()
    odd = image.new("RGB", (3, 1))
    for col, slot in enumerate((4, 5, 6)):
        odd.putpixel((col, 0), PALETTE_RGB[slot])
    after = image.new("RGB", (1, 1), PALETTE_RGB[7])
    out = tmp_path / "icons.py"
    generator._emit(
        [("ODD", *generator._pack(odd, "ODD")), ("AFTER", *generator._pack(after, "AFTER"))], out
    )
    module: dict = {}
    exec(out.read_text(encoding="utf-8"), module)
    monkeypatch.setattr(icons_p4, "ICONS", module["ICONS"])
    gfx = FakeGfx()

    icons_p4.draw_icon(gfx, module["ODD"], x=0, y=0)
    icons_p4.draw_icon(gfx, module["AFTER"], x=0, y=1)

    assert gfx.calls == [
        ("set_pen", 4), ("rectangle", 0, 0, 1, 1), ("set_pen", 5), ("rectangle", 1, 0, 1, 1),
        ("set_pen", 6), ("rectangle", 2, 0, 1, 1), ("set_pen", 7), ("rectangle", 0, 1, 1, 1),
    ]


def test_the_generator_refuses_an_icon_named_like_the_blob(tmp_path, monkeypatch) -> None:
    pytest.importorskip("PIL.Image")
    (tmp_path / "icons.png").write_bytes(b"")
    monkeypatch.setattr(sys, "argv", ["icons-to-p4.py", "--in", str(tmp_path), "--out", str(tmp_path / "out.py")])
    with pytest.raises(SystemExit, match="icons.png would be named ICONS"):
        _generator().main()
    assert not (tmp_path / "out.py").exists()


def test_the_generator_refuses_an_icon_too_wide_for_its_record() -> None:
    image = pytest.importorskip("PIL.Image")
    with pytest.raises(SystemExit, match="WIDE is 256x1 px"):
        _generator()._pack(image.new("RGB", (256, 1), PALETTE_RGB[4]), "WIDE")