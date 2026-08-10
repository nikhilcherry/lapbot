"""The one Supabase table both halves of the system talk to."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import __version__
from .config import Config
from .probes import Status

log = logging.getLogger(__name__)


class StoreError(RuntimeError):
    pass


def _build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST", "PATCH"}),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    return session


class SupabaseStore:
    """Reads and writes the single `laptop_control` row.

    Everything goes through the service_role key, which bypasses RLS. That key
    only ever lives on the laptop and in n8n — never in anything a phone runs.
    """

    def __init__(self, config: Config, session: requests.Session | None = None) -> None:
        self._config = config
        self._session = session or _build_session()
        self._headers = {
            "apikey": config.supabase_key,
            "Authorization": f"Bearer {config.supabase_key}",
            "Content-Type": "application/json",
        }

    def push_status(self, status: Status, platform_name: str) -> None:
        body = {
            "id": self._config.row_id,
            "status": status.summary(),
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "hostname": self._config.device_name,
            "platform": platform_name,
            "battery_percent": status.battery_percent,
            "on_battery": status.on_battery,
            "agent_version": __version__,
        }
        response = self._session.post(
            self._config.rest_url,
            headers={**self._headers, "Prefer": "resolution=merge-duplicates"},
            json=body,
            timeout=10,
        )
        self._check(response, "push status")

    def shutdown_requested(self) -> bool:
        response = self._session.get(
            f"{self._config.rest_url}?{self._config.row_filter}"
            "&select=shutdown_requested",
            headers=self._headers,
            timeout=10,
        )
        self._check(response, "read shutdown flag")
        rows = response.json()
        return bool(rows and rows[0].get("shutdown_requested"))

    def clear_shutdown(self) -> None:
        response = self._session.patch(
            f"{self._config.rest_url}?{self._config.row_filter}",
            headers={**self._headers, "Prefer": "return=minimal"},
            json={"shutdown_requested": False},
            timeout=10,
        )
        self._check(response, "clear shutdown flag")

    @staticmethod
    def _check(response: requests.Response, what: str) -> None:
        if response.status_code >= 400:
            # PostgREST puts the useful part in the body and raise_for_status
            # throws it away. A bare "401 Unauthorized" has cost enough
            # debugging time already.
            raise StoreError(
                f"could not {what}: HTTP {response.status_code} "
                f"{response.text.strip()[:300]}"
            )
