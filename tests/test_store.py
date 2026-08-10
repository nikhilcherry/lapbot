from __future__ import annotations

from datetime import datetime

import pytest

from lapbot.probes import Status
from lapbot.store import StoreError, SupabaseStore


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else []
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    """Records calls instead of making them."""

    def __init__(self, response=None):
        self.response = response or FakeResponse()
        self.calls = []

    def _record(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.response

    def post(self, url, **kwargs):
        return self._record("POST", url, **kwargs)

    def get(self, url, **kwargs):
        return self._record("GET", url, **kwargs)

    def patch(self, url, **kwargs):
        return self._record("PATCH", url, **kwargs)


def test_push_upserts_the_single_row(cfg):
    session = FakeSession()
    store = SupabaseStore(cfg, session)

    store.push_status(
        Status(
            state="active", foreground="firefox", battery_percent=55, on_battery=False
        ),
        "fake",
    )

    call = session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://example.supabase.co/rest/v1/laptop_control"
    # Without merge-duplicates this is an insert, and the second tick 409s.
    assert call["headers"]["Prefer"] == "resolution=merge-duplicates"

    body = call["json"]
    assert body["id"] == 1
    assert body["status"] == "active (firefox) · battery 55% charging"
    assert body["hostname"] == "test-laptop"
    assert body["platform"] == "fake"
    assert body["battery_percent"] == 55
    assert body["on_battery"] is False
    # Timezone-aware, so Supabase stores a real instant rather than guessing.
    assert datetime.fromisoformat(body["last_seen"]).tzinfo is not None


def test_missing_battery_is_sent_as_null_not_zero(cfg):
    session = FakeSession()
    SupabaseStore(cfg, session).push_status(Status(state="active"), "fake")

    assert session.calls[0]["json"]["battery_percent"] is None


def test_shutdown_flag_is_read_from_the_one_row(cfg):
    session = FakeSession(FakeResponse(payload=[{"shutdown_requested": True}]))

    assert SupabaseStore(cfg, session).shutdown_requested() is True
    assert "id=eq.1" in session.calls[0]["url"]


def test_an_empty_table_is_not_a_shutdown_request(cfg):
    session = FakeSession(FakeResponse(payload=[]))
    assert SupabaseStore(cfg, session).shutdown_requested() is False


def test_clearing_the_flag_patches_only_that_column(cfg):
    session = FakeSession()
    SupabaseStore(cfg, session).clear_shutdown()

    call = session.calls[0]
    assert call["method"] == "PATCH"
    assert call["json"] == {"shutdown_requested": False}


def test_errors_carry_the_postgrest_body(cfg):
    session = FakeSession(
        FakeResponse(status_code=401, text='{"message":"invalid api key"}')
    )
    store = SupabaseStore(cfg, session)

    with pytest.raises(StoreError, match="invalid api key"):
        store.shutdown_requested()
