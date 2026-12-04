"""Yeaser's registrations in the composition root (analysis side: config, telemetry, SLO engine)."""

from __future__ import annotations

from typing import Any

from chabagan.adapters.config.yaml_loader import load_slo_config


def register(container: Any, settings: Any) -> None:
    """Register the settings object and the validated SLO configuration (loaded lazily)."""
    container.provide("settings", lambda c: settings)
    container.provide("slo_config", lambda c: load_slo_config(c.get("settings").config_path))
