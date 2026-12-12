# pico-explorer-playground

Test ideas with a [Raspberry Pi Pico](https://www.raspberrypi.com/products/raspberry-pi-pico/)
(RP2040) and the [Pimoroni Pico Explorer Base](https://shop.pimoroni.com/products/pico-explorer-base).

The MicroPython app has three views. Press **X** for the previous view or
**Y** for the next. **A** and **B** control the active view.

## Display previews

These 240 × 240 previews use the app's drawing code and sample data.

| Sensors | Countdown timer | Agenda calendar |
| :---: | :---: | :---: |
| ![Temperature, pressure, humidity, and gas resistance with 24-hour graphs around a central clock](images/sensors.png) | ![A running 15-minute timer: its preset top left, elapsed and remaining time along the bottom, and a partially drained ring around the clock](images/countdown.png) | ![A timeline of pollen, waste pickups, and weather alerts, with progress bars for events already underway](images/calendar.png) |

## Layout

- `src/pico/` — the MicroPython app, uploaded verbatim to the Pico.
  - `main.py` — thin entry point.
  - `app.py` — composition: wires services + displays.
  - `app_handles.py` — the composed app's handles, which outlive `app.py`.
  - `displays/`, `services/`, `scheduling/`, `utilities/`, `hardware/`
    — feature modules.
  - `config_defaults.py` — committed schema and defaults; copy to
    `config.py` and override the keys you care about.  `config.py` is
    gitignored.
- `src/tests/` — host-side pytest suite; runs under CPython with
  MicroPython stubs from `src/tests/conftest.py`.
- `src/scripts/update-icons.cmd` — on Windows, double-click it after editing
  an icon in `src/assets/` to regenerate
  `src/pico/displays/shared/_icons_data.py` and list the icons that
  changed.  It runs `src\.venv`'s Python if there is one, else
  `python`; either needs Pillow from `src/requirements.txt`.

### Integer UI scaling

`config_defaults.py` has a field `UI_SCALE`, it controls how large the UI is.
Leave `UI_SCALE = 1` on the Explorer. For a larger panel, set a positive
integer such as `UI_SCALE = 2` in `src/pico/config.py` and reboot. This
scales the whole bitmap8 layout, not just the text. An old `TEXT_SCALE`
override is ignored with a warning; remove it rather than copying its value.
At `UI_SCALE = 1`, primary text still uses bitmap8 scale 3 and labels scale 2.

Each view checks its layout at startup. Extra width goes to Calendar fields
and Sensors graphs; extra height can fit more agenda slots. A graph sample
and its trace are each `UI_SCALE` pixels wide or thick. The newest sample
stays at the right edge, even when a partial column is left over.

Scaling does not add a panel driver. In particular, an 800 × 480 4-bit
framebuffer alone needs 192,000 bytes, more than the Pico W's available
MicroPython heap on the supported firmware. An e-ink port also needs a
suitable palette and refresh policy.

## Setup

1. Install a recent Pimoroni MicroPython build on the Pico
   (see [pimoroni-pico releases](https://github.com/pimoroni/pimoroni-pico/releases)).
2. `cp src/pico/config_defaults.py src/pico/config.py` and edit
   `WIFI_SSID` / `WIFI_PASSWORD`.
3. Open `src/solution.code-workspace` in VS Code with the
   [MicroPico](https://marketplace.visualstudio.com/items?itemName=paulober.pico-w-go)
   extension installed.  Right-click the workspace root and choose
   **Upload project to Pico** — the `"micropico.syncFolder": "pico"`
   setting restricts the upload to `src/pico/`.

## Tests

```sh
cd src
python -m pytest -q
```

No MicroPython runtime is required on the host; `src/tests/conftest.py`
provides shims for `machine`, `picographics`, `pimoroni`, etc.

The device compiles each `.py` when it first imports it, and its compiler
rejects some code CPython accepts, such as a mistyped
`@micropython.viper` function.  To catch that before uploading, compile
each module you changed with the `mpy-cross` from `requirements.txt`
(CI compiles every module under `src/pico/` on each push to `main`):

```sh
python -m mpy_cross -march=armv6m -o <scratch>/check.mpy pico/displays/sensors.py
```

Only the compile matters: keep `-o` outside `src/pico/`, because by
default the `.mpy` lands beside its source and MicroPico uploads it.
