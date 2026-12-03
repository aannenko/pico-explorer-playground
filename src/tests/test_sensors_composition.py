from __future__ import annotations

from types import SimpleNamespace

import pytest

import config_defaults
import displays.sensors as sensors
from displays.shared import _icons_data as icons
from services.tick_scheduler import TickScheduler

from _fakes import FakePicoGraphics
from conftest import make_timer_factory, utc_epoch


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
    blits: list[tuple[int, int, bytes]] = []
    monkeypatch.setattr(sensors.icons_p4, "draw_icon", lambda gfx, icon, x, y, scale=1: blits.append(icon))
    timer_factory, timers = make_timer_factory()
    tick_scheduler = TickScheduler(schedule=lambda callback, arg: callback(arg), timer_factory=timer_factory)
    panel = FakePicoGraphics()

    display = app_module._build_sensors_display(panel, 1, tick_scheduler, _Reader(), _Clock())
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


def test_one_configured_scale_reaches_every_view_and_stream_cap(app_module, monkeypatch) -> None:
    monkeypatch.setattr(config_defaults, "UI_SCALE", 2)
    monkeypatch.setattr(config_defaults, "TEXT_SCALE", 99, raising=False)  # ignored old override
    now = _Clock().now()
    monkeypatch.setattr(app_module, "PimoroniBME690", lambda **kw: _Reader())
    monkeypatch.setattr(app_module.NetworkService, "connect_initial", lambda self, on_progress: on_progress("wifi"))
    monkeypatch.setattr(app_module.TimeService, "sync_initial", lambda self, on_progress: on_progress("NTP", "Ready"))
    monkeypatch.setattr(app_module.TimeService, "now", lambda self: now)
    monkeypatch.setattr(app_module.TimeService, "utc_now", lambda self: now)
    monkeypatch.setattr(app_module.TimeService, "to_local", lambda self, utc: utc)
    monkeypatch.setattr(app_module.Pin, "IN", 0, raising=False)
    monkeypatch.setattr(app_module.Pin, "PULL_UP", 1, raising=False)
    monkeypatch.setattr(app_module.ButtonDispatcher, "add", lambda self, pin, handler: None)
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
    assert ("circle", (401, 271, 267), {}) in panel.calls
    assert ("text", ("2 hours", (801 - panel.measure_text("2 hours", 6)) // 2, 246), {"scale": 6}) in panel.calls
    panel.calls.clear()
    app.display_manager.next()
    assert ("text", ("13:08", 0, 0), {"scale": 6}) in panel.calls
    assert ("rectangle", (114, 54, 4, 487), {}) in panel.calls


def test_scaled_history_keeps_widest_graph_but_commits_on_narrowest_cadence(app_module) -> None:
    factory, timers = make_timer_factory()
    scheduler = TickScheduler(schedule=lambda callback, arg: callback(arg), timer_factory=factory)
    # 801-6 = 398 + 397: 199 and 198 complete two-pixel columns.
    display = app_module._build_sensors_display(FakePicoGraphics(801, 480), 2, scheduler, _Reader(), _Clock())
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
