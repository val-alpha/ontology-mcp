"""Source database: catalog ingest, sampling, and join validation.

All access to the database under analysis happens here, read-only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine

SAMPLE_ROWS = 50
MAX_SAMPLE_VALUES_PER_COLUMN = 8

# Substrings that mark a driver exception as a connection failure. Those
# messages carry host, socket, and port details of the source database, so
# they are projected to the agent as a generic unreachable-database message
# instead of the raw driver text.
_CONNECTION_ERROR_MARKERS = (
    "connection is bad",
    "connection refused",
    "connection to server",
    "could not connect",
    "no route to host",
    "server closed the connection",
    "terminating connection",
    "ssl connection has been closed",
    "can't connect to mysql server",
    "can't connect to local mysql server",
    "lost connection to mysql server",
    "mysql server has gone away",
    "access denied for user",
)

_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s\"']+")
_CREDENTIAL_RE = re.compile(
    r"(password|passwd|pwd|secret|token|api_key|apikey)\s*[=:]\s*\S+",
    re.IGNORECASE,
)


def redact_db_error(message: str) -> str:
    """Strip URLs and credential assignments from a driver error message."""
    message = _URL_RE.sub("[redacted-url]", message)
    message = _CREDENTIAL_RE.sub(lambda m: f"{m.group(1)}=[redacted]", message)
    return message


def execution_error_message(exc: Exception) -> str:
    """Project a source-database error into agent-safe text."""
    lowered = str(exc).lower()
    if any(marker in lowered for marker in _CONNECTION_ERROR_MARKERS):
        return (
            "the source database is unreachable: the connection failed. "
            "Check SOURCE_DATABASE_URL and that the database server is running."
        )
    return f"{type(exc).__name__}: {redact_db_error(str(exc))}"


@dataclass(frozen=True)
class SourceRef:
    engine: Engine
    dialect: str

    @property
    def is_postgres(self) -> bool:
        return self.dialect.startswith("postgres")


def pymysql_url(url: str) -> str:
    """Map a plain mysql:// URL onto the bundled PyMySQL driver."""
    if url.startswith("mysql://"):
        return "mysql+pymysql://" + url[len("mysql://"):]
    return url


def table_key(schema_name: str | None, name: str) -> str:
    return f"{schema_name}.{name}" if schema_name else name


def quote_ident(dialect: str, ident: str) -> str:
    if dialect.startswith("postgres"):
        escaped = ident.replace('"', '""')
        return f'"{escaped}"'
    escaped = ident.replace("`", "``")
    return f"`{escaped}`"


def qualified_sql_name(dialect: str, schema_name: str | None, name: str) -> str:
    if schema_name:
        return f"{quote_ident(dialect, schema_name)}.{quote_ident(dialect, name)}"
    return quote_ident(dialect, name)


def sample_table_values(
    engine: Engine, dialect: str, schema_name: str | None, name: str
) -> tuple[dict[str, list[str]], str | None]:
    """Read a few rows and keep the first distinct string values per column.

    Returns the sampled values and, when reading failed (for example because
    the connecting role may not select the table), a short error note. The
    caller reports the note instead of swallowing the failure silently.
    """
    sql_name = qualified_sql_name(dialect, schema_name, name)
    values: dict[str, list[str]] = {}
    try:
        with engine.connect() as conn:
            result = conn.execute(text(f"SELECT * FROM {sql_name} LIMIT {SAMPLE_ROWS}"))
            keys = list(result.keys())
            for key in keys:
                values[key] = []
            for row in result.fetchall():
                for key, cell in zip(keys, row, strict=True):
                    seen = values[key]
                    if len(seen) >= MAX_SAMPLE_VALUES_PER_COLUMN:
                        continue
                    if cell is None:
                        continue
                    rendered = str(cell)
                    if len(rendered) > 60:
                        rendered = rendered[:57] + "..."
                    if rendered not in seen:
                        seen.append(rendered)
    except Exception as exc:
        return {}, execution_error_message(exc)[:160]
    return {k: v for k, v in values.items() if v}, None


def ingest_catalog(
    source: SourceRef,
    metadata: Engine,
    connection_id: str,
) -> dict:
    """Read tables, columns, and keys from the source into the metadata store."""
    from ontology_mcp.db import new_id, now

    if source.is_postgres:
        tables = _postgres_tables(source.engine)
    else:
        tables = _inspector_tables(source.engine, source.dialect)

    ingested = 0
    sampling_failures: list[tuple[str, str]] = []
    with metadata.begin() as conn:
        for schema_name, name, row_estimate in tables:
            table_id = new_id()
            conn.execute(
                text(
                    "INSERT INTO catalog_table (id, connection_id, schema_name, name, "
                    "row_estimate) VALUES (:id, :cid, :s, :n, :r) "
                    "ON CONFLICT (connection_id, schema_name, name) DO UPDATE "
                    "SET row_estimate = EXCLUDED.row_estimate"
                ),
                {"id": table_id, "cid": connection_id, "s": schema_name, "n": name, "r": row_estimate},
            )
            row = conn.execute(
                text(
                    "SELECT id FROM catalog_table WHERE connection_id = :cid "
                    "AND schema_name = :s AND name = :n"
                ),
                {"cid": connection_id, "s": schema_name, "n": name},
            ).fetchone()
            table_id = row[0]
            samples, sample_error = sample_table_values(
                source.engine, source.dialect, schema_name, name
            )
            if sample_error:
                sampling_failures.append((table_key(schema_name, name), sample_error))
            columns = _postgres_columns(source.engine, schema_name, name) if source.is_postgres else (
                _inspector_columns(source.engine, source.dialect, schema_name, name)
            )
            for col in columns:
                sample_text = "; ".join(samples.get(col["name"], []))
                conn.execute(
                    text(
                        "INSERT INTO catalog_column (id, table_id, name, datatype, nullable, "
                        "is_primary_key, is_declared_fk, fk_target_table, fk_target_column, "
                        "sample_values) VALUES (:id, :tid, :n, :dt, :nl, :pk, :fk, :ft, :fc, :sv) "
                        "ON CONFLICT (table_id, name) DO UPDATE SET datatype = EXCLUDED.datatype, "
                        "nullable = EXCLUDED.nullable, is_primary_key = EXCLUDED.is_primary_key, "
                        "is_declared_fk = EXCLUDED.is_declared_fk, "
                        "fk_target_table = EXCLUDED.fk_target_table, "
                        "fk_target_column = EXCLUDED.fk_target_column, "
                        "sample_values = EXCLUDED.sample_values"
                    ),
                    {
                        "id": new_id(),
                        "tid": table_id,
                        "n": col["name"],
                        "dt": col["datatype"],
                        "nl": col["nullable"],
                        "pk": col["pk"],
                        "fk": col["fk_target_table"] is not None,
                        "ft": col["fk_target_table"],
                        "fc": col["fk_target_column"],
                        "sv": sample_text,
                    },
                )
            ingested += 1
        conn.execute(
            text("UPDATE connections SET ingested_at = :t WHERE id = :cid"),
            {"t": now(), "cid": connection_id},
        )
    from ontology_mcp.ontology import register_declared_foreign_keys

    register_declared_foreign_keys(metadata, connection_id)
    return {"tables_ingested": ingested, "sampling_failures": sampling_failures}


def _postgres_tables(engine: Engine) -> list[tuple[str | None, str, int]]:
    from sqlalchemy import inspect

    inspector = inspect(engine)
    out: list[tuple[str | None, str, int]] = []
    for schema_name in inspector.get_schema_names():
        if schema_name.startswith("pg_") or schema_name == "information_schema":
            continue
        for name in inspector.get_table_names(schema=schema_name):
            out.append((schema_name, name, 0))
    if not out:
        for name in inspector.get_table_names():
            out.append((None, name, 0))
    with engine.connect() as conn:
        for index, (schema_name, name, _) in enumerate(out):
            try:
                row = conn.execute(
                    text(
                        "SELECT COALESCE(reltuples, 0)::bigint FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE c.relname = :n AND n.nspname = :s AND c.relkind = 'r'"
                    ),
                    {"n": name, "s": schema_name or "public"},
                ).fetchone()
                if row and row[0] and row[0] > 0:
                    out[index] = (schema_name, name, int(row[0]))
            except Exception:
                continue
    return out


def _postgres_columns(
    engine: Engine, schema_name: str | None, table_name: str
) -> list[dict]:
    from sqlalchemy import inspect

    inspector = inspect(engine)
    schema = schema_name or "public"
    pk_columns = set()
    try:
        pk = inspector.get_pk_constraint(table_name, schema=schema)
        pk_columns = set(pk.get("constrained_columns") or [])
    except Exception:
        pass
    fk_by_column: dict[str, tuple[str, str]] = {}
    try:
        for fk in inspector.get_foreign_keys(table_name, schema=schema):
            target = fk.get("referred_table")
            target_schema = fk.get("referred_schema") or schema
            for src, dst in zip(
                fk.get("constrained_columns") or [],
                fk.get("referred_columns") or [],
                strict=False,
            ):
                fk_by_column[src] = (f"{target_schema}.{target}", dst)
    except Exception:
        pass
    columns = []
    for col in inspector.get_columns(table_name, schema=schema):
        fk_target = fk_by_column.get(col["name"])
        columns.append(
            {
                "name": col["name"],
                "datatype": str(col["type"]),
                "nullable": bool(col.get("nullable", True)),
                "pk": col["name"] in pk_columns,
                "fk_target_table": fk_target[0] if fk_target else None,
                "fk_target_column": fk_target[1] if fk_target else None,
            }
        )
    return columns


def _inspector_tables(engine: Engine, dialect: str) -> list[tuple[str | None, str, int]]:
    from sqlalchemy import inspect

    inspector = inspect(engine)
    default_schema = "main"
    if dialect.startswith("mysql"):
        with engine.connect() as conn:
            default_schema = conn.execute(text("SELECT DATABASE()")).scalar() or ""
    out: list[tuple[str | None, str, int]] = []
    for name in inspector.get_table_names():
        out.append((default_schema, name, _count_rows(engine, default_schema, name)))
    system_schemas = {
        "main", "temp", "information_schema", "mysql", "performance_schema", "sys",
    }
    for schema_name in inspector.get_schema_names():
        if schema_name in system_schemas or schema_name == default_schema:
            continue
        for name in inspector.get_table_names(schema=schema_name):
            out.append((schema_name, name, _count_rows(engine, schema_name, name)))
    return out


def _count_rows(engine: Engine, schema_name: str | None, name: str) -> int:
    """Exact count; SQLite catalogs are small and reltuples does not exist."""
    try:
        with engine.connect() as conn:
            return int(
                conn.execute(
                    text(f"SELECT COUNT(*) FROM {qualified_sql_name(engine.dialect.name, schema_name, name)}")
                ).scalar() or 0
            )
    except Exception:
        return 0


def _inspector_columns(
    engine: Engine, dialect: str, schema_name: str | None, table_name: str
) -> list[dict]:
    from sqlalchemy import inspect

    inspector = inspect(engine)
    schema = schema_name or None
    pk_columns = set()
    try:
        pk = inspector.get_pk_constraint(table_name, schema=schema)
        pk_columns = set(pk.get("constrained_columns") or [])
    except Exception:
        pass
    fk_by_column: dict[str, tuple[str, str]] = {}
    try:
        for fk in inspector.get_foreign_keys(table_name, schema=schema):
            target = fk.get("referred_table") or ""
            for src, dst in zip(
                fk.get("constrained_columns") or [],
                fk.get("referred_columns") or [],
                strict=False,
            ):
                fk_by_column[src] = (target, dst)
    except Exception:
        pass
    columns = []
    for col in inspector.get_columns(table_name, schema=schema):
        fk_target = fk_by_column.get(col["name"])
        columns.append(
            {
                "name": col["name"],
                "datatype": str(col["type"]),
                "nullable": bool(col.get("nullable", True)),
                "pk": col["name"] in pk_columns,
                "fk_target_table": fk_target[0] if fk_target else None,
                "fk_target_column": fk_target[1] if fk_target else None,
            }
        )
    return columns


def validate_join(
    source: SourceRef,
    from_schema: str | None,
    from_table: str,
    from_column: str,
    to_schema: str | None,
    to_table: str,
    to_column: str,
) -> dict:
    """Run the proposed join against the source and report what the data says."""
    dialect = source.dialect
    left = qualified_sql_name(dialect, from_schema, from_table)
    right = qualified_sql_name(dialect, to_schema, to_table)
    on = (
        f"{qualified_sql_name(dialect, from_schema, from_table)}."
        f"{quote_ident(dialect, from_column)} = "
        f"{qualified_sql_name(dialect, to_schema, to_table)}."
        f"{quote_ident(dialect, to_column)}"
    )
    inner_sql = f"SELECT COUNT(*) FROM {left} JOIN {right} ON {on}"
    left_sql = f"SELECT COUNT(*) FROM {left}"
    try:
        with source.engine.connect() as conn:
            inner_count = int(conn.execute(text(inner_sql)).scalar() or 0)
            left_count = int(conn.execute(text(left_sql)).scalar() or 0)
    except Exception as exc:
        return {"ok": False, "error": f"join validation failed: {execution_error_message(exc)}"}
    ratio = (inner_count / left_count) if left_count else 0.0
    return {
        "ok": True,
        "join_returns_rows": inner_count > 0,
        "inner_count": inner_count,
        "left_count": left_count,
        "matched_ratio": round(ratio, 4),
    }
