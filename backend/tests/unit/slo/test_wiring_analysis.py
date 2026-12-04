"""Y1 S1 — the analysis wiring registers the SLO config in the composition root."""

from __future__ import annotations

from pathlib import Path

from chabagan.adapters.config.settings import Settings
from chabagan.entrypoints.wiring import build

REPO = Path(__file__).resolve().parents[4]


def test_container_provides_slo_config_from_settings() -> None:
    settings = Settings(_env_file=None, config_dir=str(REPO / "config"))
    container = build(settings)
    assert container.get("settings") is settings
    assert container.get("slo_config").for_service("payments-api").objective == 0.999
