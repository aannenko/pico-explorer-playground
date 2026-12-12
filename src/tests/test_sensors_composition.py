from __future__ import annotations

import ast
import builtins
import gc
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import config_defaults
import displays.sensors as sensors
from displays.shared import _icons_data as icons
from displays.shared.typography import FONT
from services import wifi_client
from services.tick_scheduler import TickScheduler

from _fakes import FakePicoGraphics
from conftest import BOOT_ONLY_MODULE_NAMES, PICO_SRC, make_timer_factory, utc_epoch


class _StatusDisplay:
    def __init__(self) -> None:
        self.shown: list[tuple[str, str]] = []

    def show(self, text: str, subtext: str = "") -> None:
        self.shown.append((text, subtext))


class _Reader:
    def read(self) -> tuple[float, float, float, float, str]:
        return (26.0, 1013.0, 47.0, 312.0, "Stable")


class _Clock:
    def now(self) -> int:
        return utc_epoch(2026, 11, 2, 13, 8, 0)


class _Pin:
    IN = 0
    PULL_UP = 1

    def __init__(self, pin_id: int, mode: int, pull: int) -> None:
        self.irq_handler = None

    def value(self) -> int:
        return 1

    def irq(self, handler, trigger: int, hard: bool) -> None:
        self.irq_handler = handler


class _MeasuringPanel(FakePicoGraphics):
    def measure_text(self, text: str, scale: int) -> int:
        self.calls.append(("measure_text", (text,), {"scale": scale}))
        return super().measure_text(text, scale)


def _sensors_display(app_module, panel: FakePicoGraphics, scale: int, tick_scheduler: TickScheduler):
    """The app's Sensors view of ``panel`` at ``scale``, around its own clock badge."""
    badge_geometry = app_module.clock_badge_boot.build_geometry(panel, scale)
    return app_module._build_sensors_display(
        *app_module._build_sensors_layout(panel, scale, tick_scheduler.tick_period_ms, badge_geometry),
        app_module.clock_badge.ClockBadge(badge_geometry, _Clock().now),
        tick_scheduler,
        _Reader(),
    )


def _install_hardware_and_network_stand_ins(app_module, monkeypatch) -> None:
    """Stand in for the sensor, pins, WiFi, NTP and clock, leaving the services' own boot code to run."""
    now = _Clock().now()
    monkeypatch.setattr(app_module, "PimoroniBME690", lambda **kw: _Reader())
    monkeypatch.setattr(app_module.WifiClient, "connect", lambda self, ssid, password: wifi_client.CONNECTED)
    monkeypatch.setattr(app_module.TimeService, "sync", lambda self, attempts=1: True)
    monkeypatch.setattr(app_module.TimeService, "now", lambda self: now)
    monkeypatch.setattr(app_module.TimeService, "utc_now", lambda self: now)
    monkeypatch.setattr(app_module.TimeService, "to_local", lambda self, utc: utc)
    monkeypatch.setattr(app_module, "Pin", _Pin)


def _paths_to(
    is_target,  # (object) -> bool
    roots: dict,
) -> list[str]:
    """Return a path to each object ``is_target`` accepts that ``roots`` reach without entering a loaded module.

    A function reaches its module's globals through ``__globals__``, and an instance its class's functions.
    """
    loaded_ids = {id(vars(module)) for module in list(sys.modules.values()) if isinstance(module, ModuleType)}
    loaded_ids.add(id(sys.modules))
    stack = [(ref, name) for name, root in roots.items() for ref in gc.get_referents(root)]
    seen: set[int] = set()
    paths: list[str] = []
    while stack:
        obj, path = stack.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        if is_target(obj):
            paths.append(path)
        elif not isinstance(obj, ModuleType) and id(obj) not in loaded_ids:
            stack.extend((ref, path + " > " + type(ref).__name__) for ref in gc.get_referents(obj))
    return paths


def _recording_import(
    module_names: tuple[str, ...],
    attempts: list[str],
):  # -> (name, globals, locals, fromlist, level) -> ModuleType
    """Return an ``__import__`` that appends to ``attempts`` each module of ``module_names`` it's asked for,
    ``from package import module`` and relative imports included, then imports as usual.
    """
    real_import = builtins.__import__

    def recording_import(
        name: str,
        globals: dict | None = None,
        locals: dict | None = None,
        fromlist: tuple[str, ...] | None = (),
        level: int = 0,
    ) -> ModuleType:
        absolute = importlib.util.resolve_name("." * level + name, globals["__package__"]) if level else name
        named = [absolute] + [absolute + "." + leaf for leaf in fromlist or ()]
        attempts.extend(module for module in named if module in module_names)
        return real_import(name, globals, locals, fromlist, level)

    return recording_import


def test_shipped_sensor_bands_pass_validation(app_module) -> None:
    status = _StatusDisplay()
    app_module._validate_sensor_bands_or_halt(status)
    assert status.shown == []


@pytest.mark.parametrize(
    "bands",
    [
        (30.0, 30.0, 70.0),
        (70.0, 50.0, 30.0),
        (30.0, 50.0),
        (10.0, 30.0, 50.0, 70.0, 90.0),
        50.0,
        (30.0, "50", 70.0),
    ],
)
def test_bad_sensor_bands_halt_on_the_status_display(app_module, monkeypatch, bands) -> None:
    monkeypatch.setattr(config_defaults, "SENSOR_HUMIDITY_BANDS", bands)
    status = _StatusDisplay()
    with pytest.raises(SystemExit):
        app_module._validate_sensor_bands_or_halt(status)
    assert status.shown == [("Bad config", "edit & reboot")]


def test_sensors_display_composes_from_config_and_samples_on_the_scheduler(app_module, monkeypatch) -> None:
    blits: list[int] = []
    monkeypatch.setattr(sensors.icons_p4, "draw_icon", lambda gfx, icon, x, y, scale=1: blits.append(icon))
    timer_factory, timers = make_timer_factory()
    tick_scheduler = TickScheduler(schedule=lambda callback, arg: callback(arg), timer_factory=timer_factory)
    panel = FakePicoGraphics()

    display = _sensors_display(app_module, panel, 1, tick_scheduler)
    display.initialize()
    assert icons.ICON_THERMO_ORANGE in blits
    assert ("text", ("26.0", 8, 54), {"scale": 3}) in panel.calls

    tick_scheduler.start()
    tick = timers[0].init_calls[0]["callback"]
    for _ in range(display._geom.ticks_per_commit):
        tick(None)
    panel.calls.clear()
    display.render()
    assert ("rectangle", (0, 1, 119, 23), {}) in panel.calls


@pytest.mark.parametrize("value", [0, -1, True, 1.0, "2"], ids=["zero", "negative", "bool", "float", "string"])
def test_bad_ui_scale_stops_composition_before_any_graphics_or_io(app_module, monkeypatch, value) -> None:
    monkeypatch.setattr(config_defaults, "UI_SCALE", value)

    def unexpected(*args, **kwargs):
        pytest.fail("Invalid UI_SCALE reached hardware or network setup")

    for name in ("PimoroniBME690", "WifiClient", "NetworkService", "ExplorerBuzzer", "Pin", "TickScheduler"):
        monkeypatch.setattr(app_module, name, unexpected)
    # A sentinel without any panel API makes even an attempted bounds/measure call fail.
    with pytest.raises(RuntimeError, match="UI_SCALE"):
        app_module.build_app(object(), unexpected)


def test_a_sensors_layout_error_stops_composition_before_the_sensor_starts(app_module, monkeypatch) -> None:
    def unexpected(*args, **kwargs):
        pytest.fail("A Sensors layout error reached sensor, hardware or network setup")

    def no_room(**kwargs):
        raise RuntimeError("sensors geometry: no room for graph")

    for name in ("PimoroniBME690", "WifiClient", "NetworkService", "ExplorerBuzzer", "Pin"):
        monkeypatch.setattr(app_module, name, unexpected)
    monkeypatch.setattr(app_module.sensors_boot, "build_layout", no_room)
    with pytest.raises(RuntimeError, match="sensors geometry"):
        app_module.build_app(FakePicoGraphics(), unexpected)


def test_a_panel_too_small_for_the_countdown_stops_composition_before_any_hardware_or_network(
    app_module, monkeypatch
) -> None:
    def unexpected(*args, **kwargs):
        pytest.fail("A Countdown layout error reached sensor, hardware or network setup")

    for name in ("PimoroniBME690", "WifiClient", "NetworkService", "ExplorerBuzzer", "Pin"):
        monkeypatch.setattr(app_module, name, unexpected)
    with pytest.raises(RuntimeError, match="countdown geometry"):
        app_module.build_app(FakePicoGraphics(240, 220), unexpected)


def test_one_configured_scale_reaches_every_view_and_stream_cap(app_module, monkeypatch) -> None:
    monkeypatch.setattr(config_defaults, "UI_SCALE", 2)
    monkeypatch.setattr(config_defaults, "TEXT_SCALE", 99, raising=False)  # ignored old override
    _install_hardware_and_network_stand_ins(app_module, monkeypatch)
    monkeypatch.setattr(app_module.TimeService, "sync_initial", lambda self, on_progress: on_progress("NTP", "Ready"))
    cap = []

    def weather(*, max_events, **kwargs):
        cap.append(max_events)
        return SimpleNamespace(build_streams=lambda: [], refresh_failed=lambda: False)

    monkeypatch.setattr(app_module, "OpenMeteoService", weather)
    # Height buys an eighth slot, width extra field/graph space, but neither changes text scale.
    panel = FakePicoGraphics(801, 541)
    app = app_module.build_app(panel, lambda f, arg: f(arg))
    assert cap == [8]
    assert ("text", ("Ready", (801 - panel.measure_text("Ready", 6)) // 2, 280), {"scale": 6}) in panel.calls
    assert ("text", ("26.0", 16, 138), {"scale": 6}) in panel.calls
    assert any(op == "text" and args[0] == "Mon" and kw == {"scale": 4} for op, args, kw in panel.calls)

    panel.calls.clear()
    app.display_manager.next()
    # The badge's radius is 107 px at scale 2.
    assert ("circle", (400, 270, 107 + 48), {}) in panel.calls
    assert ("text", ("2 hours", 16, 16), {"scale": 6}) in panel.calls
    panel.calls.clear()
    app.display_manager.next()
    assert ("text", ("13:08", 0, 0), {"scale": 6}) in panel.calls
    assert ("rectangle", (114, 54, 4, 487), {}) in panel.calls


def test_composition_selects_the_font_once_before_anything_measures_and_no_view_selects_another(
    app_module, monkeypatch, fake_ticks
) -> None:
    _install_hardware_and_network_stand_ins(app_module, monkeypatch)
    # Retired overrides a user's config.py may still hold.
    monkeypatch.setattr(config_defaults, "FONT", "bitmap6", raising=False)
    monkeypatch.setattr(config_defaults, "FONT_HEIGHT_PX", 6, raising=False)
    panel = _MeasuringPanel()
    app = app_module.build_app(panel, lambda f, arg: f(arg))
    manager = app.display_manager
    for _ in range(3):
        manager.next()
        for _ in range(2):
            fake_ticks[0] += 60_000
            manager.tick()
        # Starts, pauses and resumes the countdown.
        for _ in range(3):
            manager.on_button_a_ref(0)
        manager.on_button_b_ref(0)

    names = [name for name, _args, _kwargs in panel.calls]
    assert [args for name, args, _kwargs in panel.calls if name == "set_font"] == [(FONT,)]
    assert names.index("set_font") < min(names.index("measure_text"), names.index("text"))
    assert ("circle", (120, 120, 54), {}) in panel.calls


def test_only_composition_selects_the_font() -> None:
    selections: list[tuple[str, str]] = []
    for path in sorted(PICO_SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        enclosing: dict[ast.AST, str] = {}
        # Breadth-first, so an inner function's name overwrites its outer one's.
        for scope in ast.walk(tree):
            if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(scope):
                    enclosing[node] = scope.name
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "set_font":
                selections.append((path.relative_to(PICO_SRC).as_posix(), enclosing.get(node, "<module>")))
    assert selections == [("app.py", "build_app")]


def test_released_boot_modules_stay_unloaded_and_unreachable_while_the_views_run(
    app_module, monkeypatch, fake_ticks
) -> None:
    _install_hardware_and_network_stand_ins(app_module, monkeypatch)
    start_local = _Clock().now()
    # Local time keeps pace with the fake ticks, so the badge draws new minutes once the boot modules are gone.
    monkeypatch.setattr(app_module.TimeService, "now", lambda self: start_local + fake_ticks[0] // 1000)
    panel = FakePicoGraphics()
    app = app_module.build_app(panel, lambda f, arg: f(arg))
    boot_modules = [sys.modules[name] for name in BOOT_ONLY_MODULE_NAMES]
    package_attrs = []
    for name in BOOT_ONLY_MODULE_NAMES:
        # Not "app": monkeypatch's undo runs after the app_module fixture's cleanup and would put this test's app back.
        if name != "app":
            monkeypatch.setitem(sys.modules, name, sys.modules[name])
        parent, _, leaf = name.rpartition(".")
        if parent:
            package = sys.modules[parent]
            monkeypatch.setattr(package, leaf, sys.modules[name])
            package_attrs.append((package, leaf))

    before_release = set(sys.modules)
    app_module.release_boot_modules()

    assert before_release - sys.modules.keys() == set(BOOT_ONLY_MODULE_NAMES)
    assert [leaf for package, leaf in package_attrs if hasattr(package, leaf)] == []
    roots: dict = {"APP": app}
    # On the device main.py has released the loader and defaults by now; here config_defaults is config.
    skipped = ("config_bootstrap", "config_defaults")
    for name, module in list(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and Path(path).resolve().is_relative_to(PICO_SRC) and name not in skipped:
            roots[name] = vars(module)
    boot_ids = {id(module) for module in boot_modules} | {id(vars(module)) for module in boot_modules}
    assert _paths_to(lambda obj: id(obj) in boot_ids, roots) == []
    assert _paths_to(lambda obj: isinstance(obj, sensors.QuadrantLayout), roots) == []
    # Importing one again would run it afresh, config without its merged defaults.
    import_attempts: list[str] = []
    panel.calls.clear()
    with monkeypatch.context() as import_guard:
        for name in BOOT_ONLY_MODULE_NAMES:
            import_guard.setitem(sys.modules, name, None)
        import_guard.setattr(builtins, "__import__", _recording_import(BOOT_ONLY_MODULE_NAMES, import_attempts))
        manager = app.display_manager
        for _ in range(3):
            manager.next()
            for _ in range(2):
                fake_ticks[0] += 60_000
                manager.tick()
            manager.on_button_a_ref(0)
            manager.on_button_b_ref(0)
    # Views such as the calendar catch a failing import, so a raise alone doesn't fail the test.
    assert import_attempts == []
    assert "13:10" in [args[0] for op, args, _kwargs in panel.calls if op == "text"]


def test_every_boot_module_is_released_and_only_composition_imports_one() -> None:
    def module_name(path: Path) -> str:
        return ".".join(path.relative_to(PICO_SRC).with_suffix("").parts)

    boot_names = {module_name(path) for path in PICO_SRC.rglob("*_boot.py")}
    assert boot_names <= set(BOOT_ONLY_MODULE_NAMES)
    # main.py releases these two once the config is merged.
    released_at_boot = set(BOOT_ONLY_MODULE_NAMES) | {"config_bootstrap", "config_defaults"}
    imports: list[tuple[str, str]] = []
    for path in PICO_SRC.rglob("*.py"):
        name = module_name(path)
        if name in ("app", "config") or name in boot_names:
            continue
        # Importing app runs it, and through it the boot modules: main.py alone does, to compose the app.
        forbidden = boot_names if name == "main" else boot_names | {"app"}
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # A function's imports run when it's called: in a module kept after boot, after the boot-only ones are gone.
        late_ids: set[int] = set()
        if name not in released_at_boot:
            for scope in ast.walk(tree):
                if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    late_ids.update(id(node) for node in ast.walk(scope))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                package = ".".join(name.split(".")[:-node.level]) if node.level else ""
                base = ".".join(part for part in (package, node.module) if part)
                imported = [base] + [base + "." + alias.name for alias in node.names]
            else:
                continue
            node_forbidden = forbidden | released_at_boot if id(node) in late_ids else forbidden
            imports.extend((name, module) for module in imported if module in node_forbidden)
    assert imports == []


def test_scaled_history_keeps_widest_graph_but_commits_on_narrowest_cadence(app_module) -> None:
    factory, timers = make_timer_factory()
    scheduler = TickScheduler(schedule=lambda callback, arg: callback(arg), timer_factory=factory)
    # 801-6 = 398 + 397: 199 and 198 complete two-pixel columns.
    display = _sensors_display(app_module, FakePicoGraphics(801, 480), 2, scheduler)
    history = display._history
    assert [len(metric) for metric in history.samples] == [199] * 4
    assert history.commit_count == 1
    scheduler.start()
    tick = timers[0].init_calls[0]["callback"]
    # ceil(86_400_000/(198*500)) = 873. A one-tick shift would shorten or lengthen retention.
    for _ in range(872):
        tick(None)
    assert history.commit_count == 1
    tick(None)
    assert history.commit_count == 2
