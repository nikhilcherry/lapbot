from __future__ import annotations

import pytest

from lapbot.config import Config, ConfigError, load_dotenv, normalise_process

REQUIRED = {
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_SERVICE_KEY": "test-key",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in (
        "SUPABASE_URL",
        "SUPABASE_SERVICE_KEY",
        "SUPABASE_TABLE",
        "DEVICE_NAME",
        "POLL_INTERVAL",
        "IDLE_THRESHOLD_SECONDS",
        "DOWNLOAD_THRESHOLD_KBPS",
        "SHUTDOWN_GRACE_SECONDS",
        "RENDER_PROCESSES",
        "TRACKED_APPS",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(key, raising=False)


def test_missing_credentials_names_both_of_them():
    with pytest.raises(ConfigError) as exc:
        Config.from_env()

    message = str(exc.value)
    assert "SUPABASE_URL" in message and "SUPABASE_SERVICE_KEY" in message
    assert ".env.example" in message  # tell people what to do about it


def test_a_url_without_a_scheme_is_rejected(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-key")

    with pytest.raises(ConfigError, match="must start with https"):
        Config.from_env()


def test_trailing_slash_does_not_produce_a_double_slash_url(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co/")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-key")

    assert Config.from_env().rest_url == (
        "https://example.supabase.co/rest/v1/laptop_control"
    )


@pytest.mark.parametrize("value", ["nonsense", "0", "-5"])
def test_bad_numbers_fail_loudly_instead_of_silently(monkeypatch, value):
    for key, val in REQUIRED.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("POLL_INTERVAL", value)

    with pytest.raises(ConfigError, match="POLL_INTERVAL"):
        Config.from_env()


def test_process_lists_are_normalised_on_the_way_in(monkeypatch):
    for key, val in REQUIRED.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("TRACKED_APPS", "Chrome.exe, STEAM , code")

    assert Config.from_env().tracked_apps == ("chrome", "steam", "code")


def test_dotenv_fills_gaps_but_never_overrides_the_real_environment(
    monkeypatch, tmp_path
):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# a comment\n"
        "SUPABASE_URL=https://fromfile.supabase.co\n"
        'SUPABASE_SERVICE_KEY="file-key"\n'
        "\n"
        "not a pair\n"
    )
    monkeypatch.setenv("SUPABASE_URL", "https://fromenv.supabase.co")

    load_dotenv(env_file)

    config = Config.from_env()
    assert config.supabase_url == "https://fromenv.supabase.co"
    assert config.supabase_key == "file-key"  # quotes stripped


def test_missing_dotenv_is_not_an_error(tmp_path):
    load_dotenv(tmp_path / "nope.env")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Chrome.exe", "chrome"),
        ("Google Chrome", "google chrome"),
        ("  FFMPEG ", "ffmpeg"),
    ],
)
def test_normalise_process(raw, expected):
    assert normalise_process(raw) == expected
