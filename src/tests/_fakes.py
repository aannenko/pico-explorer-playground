from __future__ import annotations

import hashlib
import json
import struct

from displays.shared import icons_p4
from displays.shared.typography import FONT


# bitmap8 advance widths for printable ASCII, index = ``ord(c) - 32``.  Read off
# the device with ``measure_text(chr(c), scale=1)``, which returns a single
# glyph's raw width because the inter-glyph spacing term vanishes at n=1.
# The font is proportional, not monospaced: 'I'/'l'/'1' are 3 px, 'M'/'W'/'m'/'w'
# are 5, ':' is 1.
_BITMAP8_WIDTHS = (
    "31354441333323244344444444123334444444444344454444445445"
    "444242334444444443443544444444454443134"
)


def bitmap8_width(text: str, scale: int) -> int:
    """Firmware-accurate ``measure_text`` for the bitmap8 font.

    PicoGraphics measures ``scale * (sum(glyph_widths) + len(text) - 1)``.
    Shared by every host fake so layout assertions agree with the device
    instead of with a per-file approximation.
    """
    if not text:
        return 0
    total = 0
    for ch in text:
        idx = ord(ch) - 32
        if not 0 <= idx < len(_BITMAP8_WIDTHS):
            raise ValueError(
                "no bitmap8 width for %r - the table covers printable ASCII "
                "only; measure it on-device to extend it" % ch
            )
        total += int(_BITMAP8_WIDTHS[idx])
    return scale * (total + len(text) - 1)


# bitmap8 glyphs with ink in the cell's bottom row, read off pimoroni-pico's font8_data.cpp.
_BITMAP8_DESCENDERS = ",;gjpqy"


def bitmap8_ink_box(text: str, x: int, y: int, scale: int) -> tuple[int, int, int, int]:
    """The ``(x, y, width, height)`` box ``text`` drawn at ``(x, y)`` and ``scale`` in bitmap8 can ink: its first 7
    rows, or all 8 if a glyph descends."""
    rows = 8 if any(ch in _BITMAP8_DESCENDERS for ch in text) else 7
    return (x, y, bitmap8_width(text, scale), rows * scale)


def rect_contains(outer: tuple[int, int, int, int], inner: tuple[int, int, int, int]) -> bool:
    """Whether the ``(x, y, width, height)`` rectangle ``inner`` lies within ``outer``."""
    x, y, w, h = inner
    ox, oy, ow, oh = outer
    return ox <= x and oy <= y and x + w <= ox + ow and y + h <= oy + oh


def texts_outside_their_erase(calls: list[tuple[str, tuple, dict]]) -> list[str]:
    """Each text in ``calls`` that isn't drawn right after a rectangle, pen changes aside, holding its bitmap8 ink
    box: each erase serves one text."""
    last_rect = None
    outside = []
    for name, args, kwargs in calls:
        if name == "rectangle":
            last_rect = args
        elif name == "text":
            text, x, y = args
            if last_rect is None or not rect_contains(last_rect, bitmap8_ink_box(text, x, y, kwargs["scale"])):
                outside.append(text)
            last_rect = None
        elif name != "set_pen":
            last_rect = None
    return outside


def fail_once(target, name: str, monkeypatch, calls_before: int = 0) -> None:
    """Make ``target``'s ``name`` raise ``MemoryError`` on its call after the next ``calls_before``, and only then."""
    original = getattr(target, name)
    calls = [0]

    def failing(*args, **kwargs):
        calls[0] += 1
        if calls[0] == calls_before + 1:
            raise MemoryError
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, failing)


def last_frame(calls: list[tuple[str, tuple, dict]]) -> list[tuple[str, tuple, dict]]:
    """The calls from the last screen clear on."""
    return calls[len(calls) - 1 - calls[::-1].index(("clear", (), {})):]


def circle_pixels(x_center: int, y_center: int, radius: int) -> set[tuple[int, int]]:
    """The pixels ``PicoGraphics.circle()`` fills, ported from pimoroni-pico's ``pico_graphics.cpp``."""
    pixels: set[tuple[int, int]] = set()

    def span(x: int, y: int, length: int) -> None:
        pixels.update((x + i, y) for i in range(length))

    ox, oy, err = radius, 0, -radius
    while ox >= oy:
        last_oy = oy
        err += oy
        oy += 1
        err += oy
        span(x_center - ox, y_center + last_oy, ox * 2 + 1)
        if last_oy != 0:
            span(x_center - ox, y_center - last_oy, ox * 2 + 1)
        if err >= 0 and ox != last_oy:
            span(x_center - last_oy, y_center + ox, last_oy * 2 + 1)
            if ox != 0:
                span(x_center - last_oy, y_center - ox, last_oy * 2 + 1)
            err -= ox
            ox -= 1
            err -= ox
    return pixels


def _f32(value: float) -> float:
    return struct.unpack("f", struct.pack("f", value))[0]


def polygon_pixels(points, width: int, height: int) -> set[tuple[int, int]]:
    """The pixels ``PicoGraphics.polygon()`` fills on a ``width`` x ``height`` panel, ported from pimoroni-pico
    v1.29.0-2's ``pico_graphics.cpp`` with its float32 edge crossings.

    Fails an assertion past the firmware's 64 crossings per row, which would overrun its buffer.
    """
    pixels: set[tuple[int, int]] = set()
    count = len(points)
    rows = [point[1] for point in points]
    for y in range(max(min(rows), 0), min(max(rows), height - 1) + 1):
        nodes = []
        for i in range(count):
            start_x, start_y = points[i]
            end_x, end_y = points[(i + 1) % count]
            if start_y <= y < end_y or end_y <= y < start_y:
                fraction = _f32(_f32(y - start_y) / _f32(end_y - start_y))
                nodes.append(int(_f32(_f32(start_x) + _f32(fraction * _f32(end_x - start_x)))))
        assert len(nodes) <= 64
        nodes.sort()
        for i in range(0, len(nodes), 2):
            pixels.update((x, y) for x in range(max(nodes[i], 0), min(nodes[i + 1], width - 1) + 1))
    return pixels


class FakePicoGraphics:
    """In-memory ``PicoGraphics`` substitute that records every draw call.

    Defaults to a 240×240 panel.  ``measure_text`` reproduces the firmware's
    own formula, ``scale * (sum(glyph_widths) + len(text) - 1)``, against a
    glyph table measured on the device — so it is exact for any string at
    any scale rather than approximating.  It deliberately raises on
    non-ASCII instead of guessing: a silently wrong width is what a layout
    test is least able to catch.
    """

    def __init__(self, width: int = 240, height: int = 240) -> None:
        self._bounds = (width, height)
        self.calls: list[tuple[str, tuple, dict]] = []

    def set_pen(self, pen: int) -> None:
        self.calls.append(("set_pen", (pen,), {}))

    def set_font(self, font: str) -> None:
        self.calls.append(("set_font", (font,), {}))

    def rectangle(self, x: int, y: int, w: int, h: int) -> None:
        self.calls.append(("rectangle", (x, y, w, h), {}))

    def text(self, text: str, x: int, y: int, *, scale: int) -> None:
        self.calls.append(("text", (text, x, y), {"scale": scale}))

    def clear(self) -> None:
        self.calls.append(("clear", (), {}))

    def update(self) -> None:
        self.calls.append(("update", (), {}))

    def load_spritesheet(self, path: str) -> None:
        self.calls.append(("load_spritesheet", (path,), {}))

    def sprite(self, sx, sy, x, y, scale=1, transparent=-1) -> None:
        self.calls.append(("sprite", (sx, sy, x, y, scale, transparent), {}))

    def pixel(self, x: int, y: int) -> None:
        self.calls.append(("pixel", (x, y), {}))

    def circle(self, x: int, y: int, r: int) -> None:
        self.calls.append(("circle", (x, y, r), {}))

    def polygon(self, points) -> None:
        # The countdown reuses its single-segment points list.
        self.calls.append(("polygon", (tuple(points),), {}))

    def line(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.calls.append(("line", (x1, y1, x2, y2), {}))

    def set_clip(self, x: int, y: int, w: int, h: int) -> None:
        self.calls.append(("set_clip", (x, y, w, h), {}))

    def remove_clip(self) -> None:
        self.calls.append(("remove_clip", (), {}))

    def get_bounds(self) -> tuple[int, int]:
        return self._bounds

    def measure_text(self, text: str, scale: int) -> int:
        return bitmap8_width(text, scale)

    def create_pen(self, r: int, g: int, b: int) -> int:
        self.calls.append(("create_pen", (r, g, b), {}))
        return (r << 16) | (g << 8) | b


def assert_first_frame(gfx: FakePicoGraphics, text: str, shapes: str, order: str) -> None:
    """Compare the first paint to a capture.

    Switches of pen/font alone don't paint; instead, attach the effective pen and font to their
    draws, starting from ``FONT``, which composition selects before any view draws. Check text,
    primitives and global ordering separately to localize a changed frame.
    The digests are the first 80 bits of SHA-256 of compact ASCII JSON for each section.
    """
    pen = None
    font = FONT
    paint = []
    for op, args, kwargs in gfx.calls:
        if op == "set_pen":
            pen = args[0]
        elif op == "set_font":
            font = args[0]
        elif op == "text":
            paint.append((op, pen, font, *args, kwargs["scale"]))
        elif op == "update":
            paint.append((op,))
        else:
            paint.append((op, pen, *args))

    assert paint[-1] == ("update",) and paint.count(("update",)) == 1
    for name, entries, expected in (
        ("text", [entry for entry in paint if entry[0] == "text"], text),
        ("shapes", [entry for entry in paint if entry[0] != "text"], shapes),
        ("paint order", paint, order),
    ):
        actual = hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode("ascii")).hexdigest()[:20]
        assert actual == expected, f"Changed {name} ({len(entries)} operations): {entries[:12]}"


_added_icons: dict[bytes, int] = {}


def add_icon(width: int, height: int, data: bytes) -> int:
    """Return the handle of a ``width`` x ``height`` icon whose pixels ``data`` packs as the generator does.

    The first time, appends its record to ``icons_p4.ICONS`` for the rest of the session, so every shipped icon's
    handle stays valid.
    """
    record = bytes((width, height)) + data
    if record not in _added_icons:
        _added_icons[record] = len(icons_p4.ICONS)
        icons_p4.ICONS += record
    return _added_icons[record]


def icon_record(icon: int) -> tuple[int, int, bytes]:
    """Return ``icon``'s width, height and packed pixels, read from ``icons_p4.ICONS``."""
    width = icons_p4.icon_width(icon)
    height = icons_p4.icon_height(icon)
    return width, height, icons_p4.ICONS[icon + 2:icon + 2 + (width * height + 1) // 2]
