"""The shutdown countdown is the only part of this project that can ruin
your day, so it gets the most tests."""

from __future__ import annotations

import pytest
from conftest import FakeClock, FakePlatform, FakeStore

from lapbot.agent import PENDING_POLL_INTERVAL, Agent
from lapbot.probes import StatusProbe


def build_agent(cfg, *, requested=False, idle=0.0):
    platform = FakePlatform(idle=idle)
    store = FakeStore(shutdown_requested=requested)
    clock = FakeClock()
    probe = StatusProbe(
        cfg,
        platform,
        process_names=lambda: {"python"},
        bytes_received=lambda: 0,
        battery=lambda: (None, None),
        clock=clock,
    )
    return Agent(cfg, platform, store, probe, clock=clock), platform, store, clock


def test_quiet_tick_pushes_status_and_continues(cfg):
    agent, platform, store, _ = build_agent(cfg)

    assert agent.tick() is True
    assert len(store.pushed) == 1
    assert store.pushed[0].note is None
    assert platform.shutdown_calls == 0


def test_shutdown_request_starts_a_countdown_instead_of_pulling_the_plug(cfg):
    agent, platform, store, _ = build_agent(cfg, requested=True)

    assert agent.tick() is True
    assert agent.pending is True
    assert platform.shutdown_calls == 0
    # Anyone asking /status during the window should be told.
    assert "shutting down in 30s" in store.pushed[-1].summary()


def test_countdown_powers_off_once_the_grace_period_expires(cfg):
    agent, platform, store, clock = build_agent(cfg, requested=True)
    agent.tick()

    clock.advance(cfg.shutdown_grace)

    assert agent.tick() is False
    assert platform.shutdown_calls == 1
    # The flag has to be cleared before the machine goes down, or it boots
    # back up, reads a stale true and immediately kills itself again.
    assert store.cleared == 1


def test_a_failed_status_push_cannot_call_off_a_committed_shutdown(cfg):
    """Once the flag is cleared, the shutdown has already happened as far as
    the rest of the system is concerned.

    Posting the final status is a courtesy to whoever sends /status next. It is
    also a network call, and it sat between clearing the flag and pulling the
    plug: if it raised, the loop swallowed the error and the *next* tick read
    the flag it had itself just cleared, saw false, and took that for a cancel.
    The laptop stayed on after an acknowledged /shutdown, and the log blamed a
    cancel nobody sent.
    """
    agent, platform, store, clock = build_agent(cfg, requested=True)
    agent.tick()
    clock.advance(cfg.shutdown_grace)
    store.fail_next = True

    assert agent.tick() is False
    assert platform.shutdown_calls == 1, "a failed status post stopped the shutdown"
    assert store.cleared == 1


def test_clearing_the_flag_mid_countdown_cancels_the_shutdown(cfg):
    agent, platform, store, clock = build_agent(cfg, requested=True)
    agent.tick()
    assert agent.pending

    store.flag = False  # what /cancel does
    clock.advance(5)

    assert agent.tick() is True
    assert agent.pending is False
    assert platform.shutdown_calls == 0

    # And it stays cancelled once the original deadline passes.
    clock.advance(cfg.shutdown_grace * 2)
    assert agent.tick() is True
    assert platform.shutdown_calls == 0


def test_a_second_request_after_a_cancel_still_works(cfg):
    agent, platform, store, clock = build_agent(cfg, requested=True)
    agent.tick()
    store.flag = False
    agent.tick()

    store.flag = True
    agent.tick()
    clock.advance(cfg.shutdown_grace)

    assert agent.tick() is False
    assert platform.shutdown_calls == 1


def test_polling_speeds_up_while_a_shutdown_is_pending(cfg):
    agent, _, _, _ = build_agent(cfg, requested=True)
    assert agent._interval() == cfg.poll_interval

    agent.tick()
    assert agent._interval() == PENDING_POLL_INTERVAL


def test_errors_back_off_but_never_past_a_minute(cfg):
    agent, _, store, _ = build_agent(cfg)

    seen = []
    for _ in range(8):
        store.fail_next = True
        with pytest.raises(RuntimeError):
            agent.tick()
        agent._consecutive_errors += 1
        seen.append(agent._interval())

    assert seen[0] > cfg.poll_interval
    assert max(seen) <= 60.0


def test_stopping_posts_an_offline_status(cfg):
    agent, _, store, _ = build_agent(cfg)
    agent.request_stop()

    assert agent.run() == 0
    assert store.pushed[-1].state == "offline"
    assert "agent stopped" in store.pushed[-1].summary()
