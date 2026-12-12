import builtins
import calendar as _calendar_mod
import sys
import time as _time
import types
from pathlib import Path

import pytest

PICO_SRC = Path(__file__).resolve().parent.parent / "pico"
if str(PICO_SRC) not in sys.path:
    sys.path.insert(0, str(PICO_SRC))

# Unloaded once the app is composed.  Listed apart from app._BOOT_ONLY_MODULES, so dropping one there fails a test.
BOOT_ONLY_MODULE_NAMES = (
    "app",
    "config",
    "displays.shared.palette",
    "displays.status",
    "displays.shared.typography",
    "displays.shared.dates",
    "hardware.explorer",
    "hardware",
    "displays.shared._icons_data",
    "displays.countdown_boot",
    "displays.sensors_boot",
    "displays.calendar_boot",
    "displays.shared.clock_badge_boot",
)

# MicroPython provides `const`; CPython doesn't.
if not hasattr(builtins, "const"):
    setattr(builtins, "const", lambda value: value)

# Provide a minimal `picographics` stub so CPython unit tests
# can import modules that only use it for typing/attribute access.
# MicroPython provides `time.ticks_ms` / `time.ticks_diff`; CPython doesn't.
if not hasattr(_time, "ticks_ms"):
    _time.ticks_ms = lambda: 0  # type: ignore[attr-defined]
if not hasattr(_time, "ticks_diff"):
    _time.ticks_diff = lambda a, b: a - b  # type: ignore[attr-defined]
if not hasattr(_time, "ticks_add"):
    _time.ticks_add = lambda a, b: a + b  # type: ignore[attr-defined]
if not hasattr(_time, "sleep_ms"):
    _time.sleep_ms = lambda ms: None  # type: ignore[attr-defined]

# MicroPython's time.mktime() accepts an 8-tuple and treats it as UTC.
# CPython's time.mktime() accepts a 9-tuple and applies local timezone.
# Stub to match MicroPython behavior for cross-platform tests.
_original_mktime = _time.mktime
_time.mktime = lambda t: int(_calendar_mod.timegm(t[:6]))  # type: ignore[assignment]

# MicroPython's time.gmtime() returns an 8-tuple (no tm_isdst).
# CPython's returns a 9-element struct_time.
# Stub to match MicroPython behavior so 8-value unpacking works.
_original_gmtime = _time.gmtime
_time.gmtime = lambda *args: _original_gmtime(*args)[:8]  # type: ignore[assignment]

if "picographics" not in sys.modules:
    picographics_stub = types.ModuleType("picographics")
    picographics_stub.PicoGraphics = object
    sys.modules["picographics"] = picographics_stub

# MicroPython-only modules used by pico code. Provide minimal stubs so imports
# work under CPython unit tests.
if "micropython" not in sys.modules:
    micropython_stub = types.ModuleType("micropython")

    def _native(func):
        # No-op decorator for CPython tests.
        return func

    def _schedule(callback, arg):
        # In unit tests we default to instantaneous execution.
        callback(arg)

    def _viper_int(value):
        if not isinstance(value, int):
            raise TypeError("can't convert %s to int" % type(value).__name__)
        return int(value)

    class _ViperGlobals(dict):
        """A viper function's globals: its module's, with ``int`` as viper's cast."""

        def __init__(self, module_globals: dict) -> None:
            super().__init__(int=_viper_int)
            self._module_globals = module_globals

        def __missing__(self, name: str):
            return self._module_globals[name]

    def _viper(func):
        """Run a viper function as Python, raising where the device would: on keyword arguments, a wrong
        argument count, a non-int for an ``int`` parameter, or ``int()`` of anything but an int.  Unlike viper,
        it doesn't wrap ints at 32 bits."""
        code = func.__code__
        arg_count = code.co_argcount
        int_args = [i for i in range(arg_count) if func.__annotations__.get(code.co_varnames[i]) is int]
        strict = types.FunctionType(code, _ViperGlobals(func.__globals__), func.__name__, None, func.__closure__)

        def call(*args, **kwargs):
            if kwargs or len(args) != arg_count:
                raise TypeError("viper functions take exactly their positional arguments")
            for i in int_args:
                if not isinstance(args[i], int):
                    raise TypeError("can't convert %s to int" % type(args[i]).__name__)
            return strict(*args)

        return call

    micropython_stub.const = lambda x: x
    micropython_stub.native = _native
    micropython_stub.viper = _viper
    micropython_stub.schedule = _schedule
    micropython_stub.mem_info = lambda *_args: None
    sys.modules["micropython"] = micropython_stub

# MicroPython's sys.print_exception() prints a traceback to stdout.
if not hasattr(sys, "print_exception"):
    import traceback as _traceback

    sys.print_exception = lambda exc, file=None: _traceback.print_exception(  # type: ignore[attr-defined]
        exc, file=sys.stdout if file is None else file
    )

if "machine" not in sys.modules:
    machine_stub = types.ModuleType("machine")

    class _Timer:
        ONE_SHOT = 0
        PERIODIC = 1

        def __init__(self, _timer_id=-1):
            self._timer_id = _timer_id

        def init(self, **_kwargs):
            return None

        def deinit(self):
            return None

    class _Pin:
        IRQ_FALLING = 4
        IRQ_RISING = 8

        def __init__(self, pin_id, *args, **kwargs):
            self._pin_id = pin_id

    class _PWM:
        def __init__(self, pin, *args, **kwargs):
            self._pin = pin
            self._freq = 0
            self._duty = 0

        def freq(self, f=None):
            if f is not None:
                self._freq = f
            return self._freq

        def duty_u16(self, d=None):
            if d is not None:
                self._duty = d
            return self._duty

        def deinit(self):
            pass

    machine_stub.Timer = _Timer
    machine_stub.Pin = _Pin
    machine_stub.PWM = _PWM
    sys.modules["machine"] = machine_stub

# Sensor driver deps (only available on-device). Provide minimal stubs so
# importing `services.pimoroni_bme690` works under CPython unit tests.
if "pimoroni" not in sys.modules:
    pimoroni_stub = types.ModuleType("pimoroni")
    pimoroni_stub.PICO_EXPLORER_I2C_PINS = {"sda": 0, "scl": 1}  # type: ignore[attr-defined]
    # Note: __path__ is NOT set here — the built-in pimoroni module is not a
    # package. Explorer-specific code lives under pico/services/ with naming

    class _Button:
        def __init__(self, pin):
            self._pin = pin

        def read(self):
            return False

    pimoroni_stub.Button = _Button
    sys.modules["pimoroni"] = pimoroni_stub

if "pimoroni_i2c" not in sys.modules:
    pimoroni_i2c_stub = types.ModuleType("pimoroni_i2c")

    class _PimoroniI2C:  # minimal constructor-compatible shim
        def __init__(self, **_kwargs):
            pass

    pimoroni_i2c_stub.PimoroniI2C = _PimoroniI2C
    sys.modules["pimoroni_i2c"] = pimoroni_i2c_stub

if "breakout_bme69x" not in sys.modules:
    breakout_stub = types.ModuleType("breakout_bme69x")

    breakout_stub.STATUS_HEATER_STABLE = 1
    breakout_stub.FILTER_COEFF_3 = 3
    breakout_stub.OVERSAMPLING_1X = 1
    breakout_stub.OVERSAMPLING_2X = 2
    breakout_stub.STANDBY_TIME_1000_MS = 1000

    class _BreakoutBME69X:
        def __init__(self, _i2c):
            pass

        def configure(self, *_args):
            return None

        def read(self):
            return (0.0, 0.0, 0.0, 0.0, 0)

    breakout_stub.BreakoutBME69X = _BreakoutBME69X
    sys.modules["breakout_bme69x"] = breakout_stub

if "ntptime" not in sys.modules:
    ntptime_stub = types.ModuleType("ntptime")
    ntptime_stub.settime = lambda: None  # type: ignore[attr-defined]
    sys.modules["ntptime"] = ntptime_stub

if "network" not in sys.modules:
    network_stub = types.ModuleType("network")

    class _WLAN:
        def __init__(self, _mode):
            pass
        def active(self, _state=None):
            return True
        def isconnected(self):
            return False
        def connect(self, _ssid, _password):
            pass
        def disconnect(self):
            pass
        def status(self):
            return 0
        def config(self, _key):
            return ""

    network_stub.WLAN = _WLAN
    network_stub.STA_IF = 0
    network_stub.STAT_IDLE = 0
    network_stub.STAT_GOT_IP = 3
    network_stub.STAT_WRONG_PASSWORD = 4
    network_stub.STAT_CONNECTING = 1
    network_stub.STAT_NO_AP_FOUND = 2
    network_stub.STAT_CONNECT_FAIL = 5
    sys.modules["network"] = network_stub

# Passive `urequests` stub so `services.http_client` imports under CPython.
# Tests drive behavior via the `fake_urequests` fixture, which swaps the
# module reference http_client actually holds.
if "urequests" not in sys.modules:
    urequests_stub = types.ModuleType("urequests")
    urequests_stub.get = lambda *args, **kwargs: None  # type: ignore[attr-defined]
    sys.modules["urequests"] = urequests_stub


# ─────────────────────────────────────────────────────────────────────
# Shared test helpers (available to every test module).
# ─────────────────────────────────────────────────────────────────────


class FakeTimer:
    """Canonical Timer stub — tracks init/deinit calls.

    Exposes both list/count attrs (``init_calls`` / ``deinit_calls``)
    and boolean property aliases (``init_called`` / ``deinit_called``).
    """
    ONE_SHOT = 0
    PERIODIC = 1

    def __init__(self, timer_id: int = -1) -> None:
        self.timer_id = timer_id
        self.init_calls: list[dict] = []
        self.deinit_calls = 0

    def init(self, **kwargs) -> None:
        self.init_calls.append(dict(kwargs))

    def deinit(self) -> None:
        self.deinit_calls += 1

    @property
    def init_called(self) -> bool:
        return bool(self.init_calls)

    @property
    def deinit_called(self) -> bool:
        return self.deinit_calls > 0


def make_timer_factory():
    """Return ``(factory, created)`` where ``factory(tid) -> FakeTimer`` and
    ``created`` is a list of every FakeTimer the factory has produced."""
    created: list[FakeTimer] = []

    def factory(timer_id: int = -1) -> FakeTimer:
        t = FakeTimer(timer_id)
        created.append(t)
        return t

    factory.ONE_SHOT = FakeTimer.ONE_SHOT  # type: ignore[attr-defined]
    factory.PERIODIC = FakeTimer.PERIODIC  # type: ignore[attr-defined]
    return factory, created


@pytest.fixture
def fake_ticks(monkeypatch):
    """Patch ``time.ticks_ms/diff/add`` to use a controllable counter.

    Returns a one-element list; mutate ``ticks[0]`` to advance the clock.
    """
    ticks = [0]
    monkeypatch.setattr(_time, "ticks_ms", lambda: ticks[0])
    monkeypatch.setattr(_time, "ticks_diff", lambda a, b: a - b)
    monkeypatch.setattr(_time, "ticks_add", lambda a, b: a + b)
    return ticks


TICKS_PERIOD_MS = 1 << 30


@pytest.fixture
def wrapping_ticks(monkeypatch):
    """Like ``fake_ticks``, but wrapping as rp2's ``time.ticks_*`` do.

    The ticks period is ``TICKS_PERIOD_MS``, and ``ticks_add`` raises
    ``OverflowError`` for a delta of half that or more (``extmod/modtime.c``).
    ``ticks_diff`` and ``ticks_add`` raise ``ValueError`` for a ticks value
    beyond a small int, as plain ``+`` on ticks values can make: the firmware
    would misread it.
    """
    ticks = [0]
    half_ms = TICKS_PERIOD_MS // 2

    def check_small_int(ticks_ms: int) -> None:
        if not -TICKS_PERIOD_MS <= ticks_ms < TICKS_PERIOD_MS:
            raise ValueError("ticks value beyond a small int: %d" % ticks_ms)

    def ticks_diff(end_ms: int, start_ms: int) -> int:
        check_small_int(end_ms)
        check_small_int(start_ms)
        return (end_ms - start_ms + half_ms) % TICKS_PERIOD_MS - half_ms

    def ticks_add(start_ms: int, delta_ms: int) -> int:
        check_small_int(start_ms)
        if not -half_ms < delta_ms < half_ms:
            raise OverflowError("ticks interval overflow")
        return (start_ms + delta_ms) % TICKS_PERIOD_MS

    monkeypatch.setattr(_time, "ticks_ms", lambda: ticks[0] % TICKS_PERIOD_MS)
    monkeypatch.setattr(_time, "ticks_diff", ticks_diff)
    monkeypatch.setattr(_time, "ticks_add", ticks_add)
    return ticks


@pytest.fixture
def app_module(monkeypatch):
    """``app``, imported with ``config_defaults`` as its ``config``."""
    import importlib

    import config_defaults

    monkeypatch.setitem(sys.modules, "config", config_defaults)
    previous = sys.modules.pop("app", None)
    try:
        yield importlib.import_module("app")
    finally:
        sys.modules.pop("app", None)
        if previous is not None:
            sys.modules["app"] = previous


@pytest.fixture(autouse=True)
def text_overflows(monkeypatch):
    """The texts given to a ``TextCell`` too wide for it during the test, which fails at teardown unless it empties
    this list: an overflow is a layout bug."""
    from displays.base import TextCell

    overflows: list[str] = []
    draw_overflow = TextCell._draw_overflow

    def recording_draw_overflow(cell, text: str) -> None:
        overflows.append(text)
        draw_overflow(cell, text)

    monkeypatch.setattr(TextCell, "_draw_overflow", recording_draw_overflow)
    yield overflows
    assert overflows == [], "texts overflowed their TextCell"


# DST test constants, used by test_time_service.
CET_OFFSET_SEC = 3600
CEST_EXTRA_SEC = 3600
DST_START = (3, -1, 6, 2)   # Last Sun of Mar at 02:00 CET
DST_END = (10, -1, 6, 3)    # Last Sun of Oct at 03:00 CEST


def utc_epoch(*args) -> int:
    """Helper: calendar-style args → UTC epoch (matches conftest mktime stub)."""
    return int(_calendar_mod.timegm(args))


class FakeBody:
    """Stub of a response's ``raw`` stream: ``readinto(buf)`` fills ``buf`` from the next chunk, then returns 0, or
    raises ``raise_at_end`` once the chunks run out; ``read_sizes`` records each buffer's length and ``closed``
    records ``close()``."""

    def __init__(self, chunks, raise_at_end=None) -> None:
        self._chunks = list(chunks)
        self._raise_at_end = raise_at_end
        self.read_sizes: list[int] = []
        self.closed = False

    def readinto(self, buf) -> int:
        self.read_sizes.append(len(buf))
        if not self._chunks:
            if self._raise_at_end is not None:
                raise self._raise_at_end
            return 0
        chunk = self._chunks.pop(0)
        if len(chunk) > len(buf):
            self._chunks.insert(0, chunk[len(buf):])
            chunk = chunk[:len(buf)]
        buf[:len(chunk)] = chunk
        return len(chunk)

    def close(self) -> None:
        self.closed = True


class FakeResponse:
    """Stub of a urequests Response: ``status_code``, ``raw``, and ``close()``, which closes ``raw`` as requests'
    does."""

    def __init__(self, status_code: int, chunks, raise_at_end) -> None:
        self.status_code = status_code
        self.raw = FakeBody(chunks, raise_at_end)

    @property
    def closed(self) -> bool:
        return self.raw.closed

    def close(self) -> None:
        self.raw.close()


class FakeUrequests:
    """Configurable stand-in for the urequests/requests module.

    Set ``raise_on_get`` to an exception instance to simulate connect, timeout or protocol failures, and
    ``raise_at_end`` to fail a body read once ``chunks`` run out; set ``status_code`` and ``chunks`` (the body's
    reads, ``bytes`` or ``bytearray``) for the success path.  Every ``get()`` call records ``(url, timeout)`` and
    the produced response.
    """

    def __init__(self) -> None:
        self.status_code = 200
        self.chunks: list = []
        self.raise_on_get: Exception | None = None
        self.raise_at_end: Exception | None = None
        self.calls: list[tuple] = []
        self.responses: list[FakeResponse] = []

    def get(self, url, timeout=None) -> FakeResponse:
        self.calls.append((url, timeout))
        if self.raise_on_get is not None:
            raise self.raise_on_get
        response = FakeResponse(self.status_code, self.chunks, self.raise_at_end)
        self.responses.append(response)
        return response


@pytest.fixture
def fake_urequests(monkeypatch):
    """Swap the module reference ``http_client`` holds with a ``FakeUrequests``."""
    import services.http_client as http_client

    fake = FakeUrequests()
    monkeypatch.setattr(http_client, "_requests", fake)
    return fake
