import gc
import micropython
import sys
import time
from micropython import const

from picographics import PicoGraphics, DISPLAY_PICO_EXPLORER, PEN_P4  # type: ignore

# The button IRQs run with the heap locked; without this buffer an exception
# raised there prints without its message.
micropython.alloc_emergency_exception_buf(100)

# Before any consumer does ``import config``.
import config_bootstrap

config_bootstrap.apply_overrides()

# Drop boot-only validation code before the large runtime allocations.
sys.modules.pop("config_defaults", None)
sys.modules.pop("config_bootstrap", None)
del config_bootstrap
del sys
gc.collect()

# Create the framebuffer before importing the app graph so it allocates while
# the heap is still unfragmented (the GC is non-compacting).
PICO_GRAPHICS = PicoGraphics(display=DISPLAY_PICO_EXPLORER, pen_type=PEN_P4)

# Before anything renders.
from displays.shared.palette import program_palette  # noqa: E402

program_palette(PICO_GRAPHICS)
# A name here keeps its function's module alive, and palette is released once the app is composed.
del program_palette

# Compile the Sensors graph's native code before the app graph fragments its required heap block.
import displays.sensors  # noqa: F401, E402

import app  # noqa: E402

APP = app.build_app(PICO_GRAPHICS, micropython.schedule)
app.release_boot_modules()
del app

gc.collect()

print("[boot] memory after the first frame:")
micropython.mem_info()
micropython.qstr_info()

APP.tick_scheduler.start()

# time.sleep_ms() allows scheduled callbacks to run while it waits.
# machine.idle() could be used instead, but it would wake the CPU too frequently.
_DISPATCH_INTERVAL_MS = const(10)
while True:
    time.sleep_ms(_DISPATCH_INTERVAL_MS)
    APP.button_dispatcher.dispatch_pending()

