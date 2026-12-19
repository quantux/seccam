#!/usr/bin/env python3
"""Monitor de perda de pacotes: deteccao, debounce, cooldown e reboot silencioso."""
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

import camera_watchdog as wd  # noqa: E402


class Out:
    def __init__(self, text, rc=0):
        self.stdout = text
        self.returncode = rc


def ping_out(recv, sent=5):
    out = (
        f"\n--- 1.2.3.4 ping statistics ---\n"
        f"{sent} packets transmitted, {recv} received, "
        f"{int((sent - recv) * 100 / sent)}% packet loss, time 803ms\n"
    )
    if recv > 0:
        out += "rtt min/avg/max/mdev = 1.000/2.500/3.000/0.500 ms\n"
    return out


CFG = {
    "enabled": True,
    "camera_reboot_min_interval_seconds": 30,
    "loss_reboot_enabled": True,
    "loss_ping_count": 5,
    "loss_ping_timeout_seconds": 1,
    "loss_ping_interval_seconds": 0.2,
    "loss_window_seconds": 900,
    "loss_min_samples": 10,
    "loss_threshold_pct": 3.0,
    "loss_min_bad_samples": 3,
    "loss_reboot_cooldown_seconds": 3600,
    "loss_reboot_retry_seconds": 300,
    "rate_limit_cooldown_seconds": 1800,
    "tapo": {"password": "cloud"},
}
CAM = {"name": "camera_3", "camera_ip": "192.168.1.12"}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    wd._status.clear()
    wd._loss_history.clear()
    wd._last_camera_reboot_ts = 0.0
    notified = []
    monkeypatch.setattr(wd, "_notify", lambda *a, **k: notified.append((a, k)))
    yield notified
    wd._status.clear()
    wd._loss_history.clear()
    wd._last_camera_reboot_ts = 0.0


def test_loss_reboot_disabled_by_default():
    assert wd.DEFAULTS["loss_reboot_enabled"] is False


# ── ping_stats ────────────────────────────────────────────────────────────────
def test_ping_stats_parses_loss_and_rtt(monkeypatch):
    monkeypatch.setattr(wd.subprocess, "run", lambda *a, **k: Out(ping_out(4)))
    assert wd.ping_stats("1.2.3.4") == (5, 4, 2.5)


def test_ping_stats_all_lost(monkeypatch):
    monkeypatch.setattr(wd.subprocess, "run", lambda *a, **k: Out(ping_out(0)))
    assert wd.ping_stats("1.2.3.4") == (5, 0, None)


def test_ping_stats_error_returns_none(monkeypatch):
    def boom(*a, **k):
        raise TimeoutError()
    monkeypatch.setattr(wd.subprocess, "run", boom)
    assert wd.ping_stats("1.2.3.4") is None


# ── deteccao / debounce ───────────────────────────────────────────────────────
def run_samples(monkeypatch, samples, cfg=CFG, start=1000.0, step=30.0):
    reboots = []
    monkeypatch.setattr(wd, "reboot_camera", lambda *a, **k: reboots.append(a))
    it = iter(samples)
    st = wd._get_status("camera_3")
    for i in range(len(samples)):
        sent, recv, rtt = next(it)
        monkeypatch.setattr(wd, "ping_stats", lambda *a, **k: (sent, recv, rtt))
        wd._loss_probe_and_reboot(CAM, st, cfg, start + i * step)
    return reboots, st


def test_single_bad_sample_does_not_trigger(monkeypatch, clean):
    samples = [(5, 5, 5.0)] * 9 + [(5, 0, None)]
    reboots, st = run_samples(monkeypatch, samples)
    assert reboots == []
    assert clean == []
    # 5 perdidos de 50 = 10%, mas so 1 amostra com perda (< 3)
    assert st["loss_pct"] == 10.0
    assert st["loss_bad_samples"] == 1


def test_two_bad_samples_do_not_trigger(monkeypatch, clean):
    samples = [(5, 5, 5.0)] * 8 + [(5, 4, 10.0)] * 2
    reboots, st = run_samples(monkeypatch, samples)
    assert reboots == []
    assert clean == []
    assert st["loss_pct"] == 4.0
    assert st["loss_bad_samples"] == 2


def test_sustained_loss_triggers_reboot_and_notification(monkeypatch, clean):
    samples = [(5, 4, 20.0)] * 10
    reboots, st = run_samples(monkeypatch, samples)
    assert len(reboots) == 1
    assert len(clean) == 1
    args, _kwargs = clean[0]
    assert args[0] == "camera_3 reiniciada por perda de pacotes"
    assert "20.0%" in args[1]
    assert "10 amostras" in args[1]
    assert st["loss_reboots"] == 1
    assert st["last_loss_reboot"] == 1000.0 + 9 * 30.0
    assert st["loss_samples"] == 0
    assert st["loss_pct"] == 0.0


def test_three_bad_samples_triggers(monkeypatch, clean):
    samples = [(5, 5, 5.0)] * 7 + [(5, 4, 10.0)] * 3
    reboots, st = run_samples(monkeypatch, samples)
    assert len(reboots) == 1
    assert [c[0][0] for c in clean] == ["camera_3 reiniciada por perda de pacotes"]
    assert st["loss_reboots"] == 1


def test_cooldown_blocks_second_reboot(monkeypatch, clean):
    samples = [(5, 4, 20.0)] * 10
    reboots, st = run_samples(monkeypatch, samples, start=1000.0)
    assert len(reboots) == 1
    assert len(clean) == 1
    # Mais 10 amostras dentro do cooldown de 3600 s
    for i in range(10):
        monkeypatch.setattr(wd, "ping_stats", lambda *a, **k: (5, 4, 20.0))
        wd._loss_probe_and_reboot(CAM, st, CFG, 2000.0 + i * 30.0)
    assert len(reboots) == 1
    assert len(clean) == 1
    assert st["loss_reboots"] == 1


def test_window_prunes_old_samples(monkeypatch, clean):
    cfg = dict(CFG, loss_window_seconds=60, loss_min_samples=3)
    # Uma amostra ruim a cada 120 s; a janela de 60 s nunca acumula 3
    for i in range(5):
        monkeypatch.setattr(wd, "ping_stats", lambda *a, **k: (5, 0, None))
        reboots = []
        monkeypatch.setattr(wd, "reboot_camera", lambda *a, **k: reboots.append(a))
        st = wd._get_status("camera_3")
        wd._loss_probe_and_reboot(CAM, st, cfg, 1000.0 + i * 120.0)
        assert reboots == []
    assert clean == []


def test_rate_limit_failure_is_silent_and_sets_cooldown(monkeypatch, clean):
    def boom(*a, **k):
        raise Exception("Temporary Suspension")
    monkeypatch.setattr(wd, "reboot_camera", boom)
    st = wd._get_status("camera_3")
    for i in range(10):
        monkeypatch.setattr(wd, "ping_stats", lambda *a, **k: (5, 4, 20.0))
        wd._loss_probe_and_reboot(CAM, st, CFG, 1000.0 + i * 30.0)
    assert clean == []
    assert st["loss_reboots"] == 0
    assert st["rate_limited_until"] == 1000.0 + 9 * 30.0 + 1800
    assert "suspension" in st["loss_last_error"].lower()


# ── integracao no _tick ───────────────────────────────────────────────────────
def test_tick_probes_healthy_camera_for_loss(monkeypatch, clean):
    cfg = dict(CFG, gate_ips=["192.168.1.1"],
               cameras=[{"name": "camera_3", "camera_ip": "192.168.1.12"}])
    monkeypatch.setattr(wd, "load_settings", lambda: cfg)
    monkeypatch.setattr(wd, "_gate_ok", lambda ips: True)
    monkeypatch.setattr(wd, "probe_path", lambda url: "online")
    monkeypatch.setattr(wd, "recording_recent", lambda name, max_age: True)
    calls = []
    monkeypatch.setattr(wd, "_loss_probe_and_reboot",
                        lambda cam, st, c, now: calls.append(cam["name"]))
    wd._tick()
    assert calls == ["camera_3"]
    assert clean == []


def test_tick_skips_loss_probe_when_disabled(monkeypatch, clean):
    cfg = dict(CFG, loss_reboot_enabled=False, gate_ips=["192.168.1.1"],
               cameras=[{"name": "camera_3", "camera_ip": "192.168.1.12"}])
    monkeypatch.setattr(wd, "load_settings", lambda: cfg)
    monkeypatch.setattr(wd, "_gate_ok", lambda ips: True)
    monkeypatch.setattr(wd, "probe_path", lambda url: "online")
    monkeypatch.setattr(wd, "recording_recent", lambda name, max_age: True)
    calls = []
    monkeypatch.setattr(wd, "_loss_probe_and_reboot",
                        lambda cam, st, c, now: calls.append(cam["name"]))
    wd._tick()
    assert calls == []


def test_tick_offline_restart_uses_standard_message(monkeypatch, clean):
    cfg = dict(CFG, gate_ips=["192.168.1.1"],
               cameras=[{"name": "camera_3", "camera_ip": "192.168.1.12"}],
               offline_threshold_seconds=0, stall_seconds=300,
               camera_reboot_wait_seconds=180, reboot_cooldown_seconds=900,
               power_off_seconds=15)
    monkeypatch.setattr(wd, "load_settings", lambda: cfg)
    monkeypatch.setattr(wd, "_gate_ok", lambda ips: True)
    monkeypatch.setattr(wd, "probe_path", lambda url: "offline")
    monkeypatch.setattr(wd, "recording_recent", lambda name, max_age: False)
    monkeypatch.setattr(wd, "host_up", lambda *a, **k: True)
    monkeypatch.setattr(
        wd, "camera_creds",
        lambda name, c, cam: ("192.168.1.12", "admin", "cloud", "cloud"),
    )
    called = []
    monkeypatch.setattr(wd, "reboot_camera", lambda *a, **k: called.append(a))
    wd._tick()
    assert len(called) == 1
    titles = [c[0][0] for c in clean]
    assert "camera_3 reiniciada por camera fora" in titles


def test_tick_global_stall_notifies_once(monkeypatch, clean):
    cfg = dict(CFG, gate_ips=["192.168.1.1"],
               cameras=[{"name": "camera_1", "camera_ip": "192.168.1.10"},
                        {"name": "camera_2", "camera_ip": "192.168.1.11"}])
    monkeypatch.setattr(wd, "load_settings", lambda: cfg)
    monkeypatch.setattr(wd, "_gate_ok", lambda ips: True)
    monkeypatch.setattr(wd, "probe_path", lambda url: "online")
    monkeypatch.setattr(wd, "recording_recent", lambda name, max_age: False)
    wd._tick()
    wd._tick()
    wd._tick()
    titles = [c[0][0] for c in clean]
    assert titles.count("🔴 gravação parada em todas as câmeras") == 1
    # Quando a gravação volta, o estado global e' limpo para alertar de novo
    # numa proxima falha.
    monkeypatch.setattr(wd, "recording_recent", lambda name, max_age: True)
    monkeypatch.setattr(wd, "_loss_probe_and_reboot", lambda *a, **k: None)
    wd._tick()
    assert wd._status["_global"]["recording_stalled"] is False
    monkeypatch.setattr(wd, "recording_recent", lambda name, max_age: False)
    wd._tick()
    titles = [c[0][0] for c in clean]
    assert titles.count("🔴 gravação parada em todas as câmeras") == 2
