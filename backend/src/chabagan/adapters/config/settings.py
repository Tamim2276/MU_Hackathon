"""Process settings from environment variables and `.env` (keys listed in `.env.example`).

Relative directories (CONFIG_DIR=./config) are resolved by looking in the current
folder and then its parents, so the same `.env` works whether a process starts in the
repository root or in `backend/` (where `make api` and `make test` run).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER = "CHANGE_ME"


def resolve_dir(value: str) -> Path:
    """Absolute paths are returned as is; relative ones are found in the cwd or its nearest parent."""
    path = Path(value)
    if path.is_absolute():
        return path
    cwd = Path.cwd()
    for base in (cwd, *cwd.parents):
        if (base / path).is_dir():
            return (base / path).resolve()
    return (cwd / path).resolve()


class Settings(BaseSettings):
    """Environment settings. Secrets are SecretStr and never appear in repr or logs."""

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://chabagan:chabagan@localhost:5432/chabagan"
    test_database_url: str = "postgresql+psycopg://chabagan:chabagan@localhost:5432/chabagan_test"
    gemini_api_key: SecretStr | None = None
    ollama_endpoint: str = "http://localhost:11434"
    config_dir: str = "./config"
    fixtures_dir: str = "./fixtures"
    app_version: str = "1.0.0"
    instance_id: str = "local"
    fault_audit_store_down: bool = False
    fault_request_path_down: bool = False
    labels_file: str = ""  # R14 calibration labels; empty = backend/tests/acceptance/our_labels.json
    gitops_dir: str = ""  # R11 local GitOps repos; empty = <repo>/var/gitops

    @property
    def gemini_configured(self) -> bool:
        """True only when a real key is set (the `.env.example` placeholder does not count)."""
        key = self.gemini_api_key.get_secret_value() if self.gemini_api_key else ""
        return bool(key) and key != _PLACEHOLDER

    @property
    def config_path(self) -> Path:
        return resolve_dir(self.config_dir)

    @property
    def fixtures_path(self) -> Path:
        return resolve_dir(self.fixtures_dir)

    @property
    def labels_path(self) -> Path:
        if self.labels_file:
            return Path(self.labels_file).resolve()
        return self.fixtures_path.parent / "backend" / "tests" / "acceptance" / "our_labels.json"

    @property
    def gitops_path(self) -> Path:
        if self.gitops_dir:
            return Path(self.gitops_dir).resolve()
        return self.fixtures_path.parent / "var" / "gitops"
