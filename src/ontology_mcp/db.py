"""Metadata database: engine, bootstrap DDL, shared helpers.

The schema is created with ``CREATE TABLE IF NOT EXISTS`` on startup; no
migration tool is needed at this scale.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import Engine

from ontology_mcp.config import get_settings

METADATA = MetaData()

DDL = """
CREATE TABLE IF NOT EXISTS connections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    dialect TEXT NOT NULL DEFAULT 'postgres',
    ingested_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS catalog_table (
    id TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
    schema_name TEXT NOT NULL DEFAULT 'public',
    name TEXT NOT NULL,
    row_estimate BIGINT NOT NULL DEFAULT 0,
    UNIQUE (connection_id, schema_name, name)
);

CREATE TABLE IF NOT EXISTS catalog_column (
    id TEXT PRIMARY KEY,
    table_id TEXT NOT NULL REFERENCES catalog_table(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    datatype TEXT NOT NULL,
    nullable BOOLEAN NOT NULL DEFAULT TRUE,
    is_primary_key BOOLEAN NOT NULL DEFAULT FALSE,
    is_declared_fk BOOLEAN NOT NULL DEFAULT FALSE,
    fk_target_table TEXT,
    fk_target_column TEXT,
    sample_values TEXT,
    UNIQUE (table_id, name)
);

CREATE TABLE IF NOT EXISTS term (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    synonyms TEXT NOT NULL DEFAULT '',
    certified BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS table_term (
    table_id TEXT NOT NULL REFERENCES catalog_table(id) ON DELETE CASCADE,
    term_id TEXT NOT NULL REFERENCES term(id) ON DELETE CASCADE,
    PRIMARY KEY (table_id, term_id)
);

CREATE TABLE IF NOT EXISTS column_attribute (
    id TEXT PRIMARY KEY,
    term_id TEXT NOT NULL REFERENCES term(id) ON DELETE CASCADE,
    column_id TEXT NOT NULL REFERENCES catalog_column(id) ON DELETE CASCADE,
    description TEXT NOT NULL DEFAULT '',
    certified BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (term_id, column_id)
);

CREATE TABLE IF NOT EXISTS semantic_fk (
    id TEXT PRIMARY KEY,
    from_column_id TEXT NOT NULL REFERENCES catalog_column(id) ON DELETE CASCADE,
    to_column_id TEXT NOT NULL REFERENCES catalog_column(id) ON DELETE CASCADE,
    method TEXT NOT NULL,
    join_returns_rows BOOLEAN NOT NULL,
    matched_ratio DOUBLE PRECISION NOT NULL DEFAULT 0,
    certified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (from_column_id, to_column_id)
);

CREATE TABLE IF NOT EXISTS sql_attribute (
    id TEXT PRIMARY KEY,
    term_id TEXT NOT NULL REFERENCES term(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    sql TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    certified BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (term_id, name)
);
"""


def now() -> str:
    """ISO timestamp as text, portable across PostgreSQL and SQLite."""
    return datetime.now(UTC).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def metadata_engine() -> Engine:
    url = get_settings().metadata_database_url
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def ensure_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(text(statement))
