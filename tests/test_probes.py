from __future__ import annotations

from conftest import FakeClock, FakePlatform

from lapbot.probes import Status, StatusProbe, human_duration, human_rate


def make_probe(cfg, platform, processes=(), *, byte_samples=(0, 0), clock=None):
    """byte_samples is consumed one per call, so a test can script a rate."""
    samples = list(byte_samples)
    clock = clock or FakeClock()

    def bytes_received():
        return samples.pop(0) if len(samples) > 1 else samples[0]

    return StatusProbe(
        cfg,
        platform,
        process_names=lambda: set(processes),
        bytes_received=bytes_received,
        battery=lambda: (None, None),
        clock=clock,
    )


def test_rendering_beats_everything_else(cfg):
    platform = FakePlatform(idle=9999)  # would otherwise read as idle
    probe = make_probe(cfg, platform, ["ffmpeg", "chrome"])

    status = probe.sample()

    assert status.state == "rendering"
    assert status.matched_render == ("ffmpeg",)


def test_download_rate_beats_idle(cfg):
    clock = FakeClock()
    platform = FakePlatform(idle=9999)
    probe = make_probe(
        cfg, platform, ["python"], byte_samples=[0, 20_000_000], clock=clock
    )
    clock.advance(10)

    assert probe.sample().state == "downloading"


def test_idle_when_nothing_is_happening(cfg):
    probe = make_probe(cfg, FakePlatform(idle=cfg.idle_threshold + 1), ["python"])
    assert probe.sample().state == "idle"


def test_never_claims_idle_when_the_platform_cannot_tell(cfg):
    # A Wayland session with no idle backend returns None. Reporting "active"
    # is honest; reporting "idle" would be a guess.
    probe = make_probe(cfg, FakePlatform(idle=None), ["python"])
    status = probe.sample()

    assert status.state == "active"
    assert status.idle_seconds is None


def test_network_counters_advance_even_while_rendering(cfg):
    """The old agent returned early on 'rendering' and left the byte counter
    stale, so the first non-rendering tick reported a nonsense rate."""
    clock = FakeClock()
    probe = make_probe(
        cfg, FakePlatform(), ["ffmpeg"], byte_samples=[0, 1_000, 2_000], clock=clock
    )

    clock.advance(10)
    assert probe.sample().state == "rendering"
    clock.advance(10)
    # 1000 bytes over 10s is ~0.1 KB/s, not the 100 KB/s a stale window gives.
    assert probe.download_kbps() < 1


def test_counter_reset_does_not_report_a_negative_rate(cfg):
    clock = FakeClock()
    probe = make_probe(cfg, FakePlatform(), byte_samples=[5_000, 10], clock=clock)
    clock.advance(5)

    assert probe.download_kbps() == 0.0


def test_process_matching_ignores_case_and_the_exe_suffix(cfg):
    probe = make_probe(cfg, FakePlatform(), ["Chrome.exe", "Steam", "python"])
    assert set(probe.sample().tracked) == {"chrome", "steam"}


def test_summary_reads_like_a_sentence():
    status = Status(
        state="active",
        foreground="firefox",
        tracked=("steam",),
        battery_percent=34,
        on_battery=True,
    )
    assert (
        status.summary()
        == "active (firefox) · running: steam · battery 34% discharging"
    )


def test_summary_leads_with_the_shutdown_warning():
    status = Status(state="active", foreground="firefox", note="shutting down in 12s")
    assert status.summary().startswith("shutting down in 12s · active (firefox)")


def test_human_helpers():
    assert human_duration(45) == "45s"
    assert human_duration(600) == "10m"
    assert human_duration(3600) == "1h"
    assert human_duration(3900) == "1h05m"
    assert human_rate(120) == "120 KB/s"
    assert human_rate(2048) == "2.0 MB/s"
