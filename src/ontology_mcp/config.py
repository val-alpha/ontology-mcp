"""Environment configuration. Three variables, no API keys."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


@dataclass(frozen=True)
class Settings:
    metadata_database_url: str
    source_database_url: str | None
    sql_timeout_seconds: int

    @classmethod
    def from_env(cls) -> Settings:
        url = _clean(os.environ.get("METADATA_DATABASE_URL"))
        if not url:
            raise SystemExit(
                "METADATA_DATABASE_URL is required: the PostgreSQL database where the "
                "ontology is stored, e.g. postgresql://user:pass@localhost:5432/ontology"
            )
        source = _clean(os.environ.get("SOURCE_DATABASE_URL"))
        raw_timeout = _clean(os.environ.get("SQL_TIMEOUT_SECONDS"))
        try:
            timeout = int(raw_timeout) if raw_timeout else 30
        except ValueError:
            raise SystemExit("SQL_TIMEOUT_SECONDS must be an integer") from None
        if timeout <= 0:
            raise SystemExit("SQL_TIMEOUT_SECONDS must be positive")
        return cls(
            metadata_database_url=url,
            source_database_url=source,
            sql_timeout_seconds=timeout,
        )


SETTINGS = Settings.from_env()
