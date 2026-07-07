"""Загрузка whitelist источников из data/seed/sources.yaml."""

from pathlib import Path

import yaml

from app.layer1_ingest.models import SourceConfig

SOURCES_FILE = Path(__file__).parents[3] / "data" / "seed" / "sources.yaml"


def load_sources(only_enabled: bool = True) -> list[SourceConfig]:
    with SOURCES_FILE.open() as f:
        raw = yaml.safe_load(f)
    sources = [SourceConfig(**entry) for entry in raw["sources"]]
    if only_enabled:
        sources = [s for s in sources if s.enabled]
    return sources
