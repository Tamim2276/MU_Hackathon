"""Y1 S1 — environment settings (14D-3: configuration in a file with placeholders)."""

from __future__ import annotations

from pathlib import Path

import pytest

from chabagan.adapters.config.settings import Settings

REPO = Path(__file__).resolve().parents[4]
BACKEND_KEYS = {
    "DATABASE_URL",
    "TEST_DATABASE_URL",
    "GEMINI_API_KEY",
    "OLLAMA_ENDPOINT",
    "CONFIG_DIR",
    "FIXTURES_DIR",
    "APP_VERSION",
    "INSTANCE_ID",
    "FAULT_AUDIT_STORE_DOWN",
    "FAULT_REQUEST_PATH_DOWN",
}


def _env_example() -> dict[str, str]:
    pairs = {}
    for line in (REPO / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            key, _, value = line.partition("=")
            pairs[key.strip()] = value.split("#")[0].strip()
    return pairs


@pytest.fixture()
def example_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    env = _env_example()
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return env


def test_env_example_lists_every_backend_key() -> None:
    missing = BACKEND_KEYS - set(_env_example())
    assert not missing, f".env.example lacks {sorted(missing)}"


def test_settings_read_env_example(example_env: dict[str, str]) -> None:
    s = Settings(_env_file=None)
    assert s.database_url == example_env["DATABASE_URL"]
    assert s.test_database_url == example_env["TEST_DATABASE_URL"]
    assert s.ollama_endpoint == example_env["OLLAMA_ENDPOINT"]
    assert s.app_version == "1.0.0"
    assert s.instance_id == "local"
    assert s.fault_audit_store_down is False
    assert s.fault_request_path_down is False


def test_fault_flags_parse_as_bool(example_env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAULT_REQUEST_PATH_DOWN", "1")
    assert Settings(_env_file=None).fault_request_path_down is True


def test_placeholder_key_means_not_configured_and_is_never_printed(
    example_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    s = Settings(_env_file=None)
    assert s.gemini_configured is False
    monkeypatch.setenv("GEMINI_API_KEY", "real-looking-secret")
    s = Settings(_env_file=None)
    assert s.gemini_configured is True
    assert "real-looking-secret" not in repr(s)


def test_relative_config_dir_resolves_from_backend_folder(
    example_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(REPO / "backend")  # `make api` / `make test` run from backend/
    s = Settings(_env_file=None)
    assert s.config_path == (REPO / "config").resolve()
    assert s.fixtures_path == (REPO / "fixtures").resolve()


def test_absolute_config_dir_is_used_as_is(
    example_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    assert Settings(_env_file=None).config_path == tmp_path
