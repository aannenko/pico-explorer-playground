from picographics import PicoGraphics  # type: ignore

from displays.shared.typography import FONT_HEIGHT_PX, LARGE_TEXT_SCALE


class StatusDisplay:
    """Full-screen status message: centred text with optional subtext below, both large text.

    The panel must be in typography's ``FONT`` from construction on: the layout assumes its height.
    ``widest_text`` must be at least as wide as any message to be shown.  Raises ``RuntimeError`` unless it fits the
    panel's width and two lines fit its height.
    """

    def __init__(
        self,
        pico_graphics: PicoGraphics,
        ui_scale: int,
        background: int,
        foreground: int,
        subtext_color: int,
        widest_text: str,
    ) -> None:
        self._gfx = pico_graphics
        self._text_scale = LARGE_TEXT_SCALE * ui_scale
        self._background = background
        self._foreground = foreground
        self._subtext_color = subtext_color

        self._width, h = pico_graphics.get_bounds()
        text_height = FONT_HEIGHT_PX * self._text_scale
        self._text_y = h // 2 - text_height
        self._subtext_y = h // 2 + 5 * ui_scale
        if self._text_y < 0 or self._subtext_y + text_height > h:
            raise RuntimeError("status geometry: no room for two lines")
        if pico_graphics.measure_text(widest_text, scale=self._text_scale) > self._width:
            raise RuntimeError("status geometry: message does not fit one line")

    def show(self, text: str, subtext: str = "") -> None:
        """Replace the whole screen with the message, pushed to the panel at once."""
        self._gfx.set_pen(self._background)
        self._gfx.clear()

        self._gfx.set_pen(self._foreground)
        text_x = (
            self._width - self._gfx.measure_text(text, scale=self._text_scale)
        ) // 2
        self._gfx.text(text, text_x, self._text_y, scale=self._text_scale)

        if subtext:
            self._gfx.set_pen(self._subtext_color)
            subtext_x = (
                self._width - self._gfx.measure_text(subtext, scale=self._text_scale)
            ) // 2
            self._gfx.text(subtext, subtext_x, self._subtext_y, scale=self._text_scale)

        self._gfx.update()
