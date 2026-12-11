"""Ontology data access: terms, attributes, validated foreign keys, metrics."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from ontology_mcp.db import new_id, now
from ontology_mcp.search import Hit


def _rows(engine: Engine, sql: str, params: dict | None = None) -> list[dict]:
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        keys = list(result.keys())
        return [dict(zip(keys, row, strict=True)) for row in result.fetchall()]


def _one(engine: Engine, sql: str, params: dict | None = None) -> dict | None:
    rows = _rows(engine, sql, params)
    return rows[0] if rows else None


def get_or_create_connection(engine: Engine, name: str, url: str, dialect: str) -> str:
    row = _one(engine, "SELECT id FROM connections WHERE name = :n", {"n": name})
    if row:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE connections SET url = :u, dialect = :d WHERE id = :i"),
                {"u": url, "d": dialect, "i": row["id"]},
            )
        return row["id"]
    connection_id = new_id()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO connections (id, name, url, dialect) "
                "VALUES (:id, :n, :u, :d)"
            ),
            {"id": connection_id, "n": name, "u": url, "d": dialect},
        )
    return connection_id


def get_connection(engine: Engine, name: str) -> dict | None:
    return _one(
        engine,
        "SELECT id, name, url, dialect, ingested_at FROM connections WHERE name = :n",
        {"n": name},
    )


def get_connection_by_url(engine: Engine, url: str) -> dict | None:
    return _one(
        engine,
        "SELECT id, name, url, dialect, ingested_at FROM connections WHERE url = :u",
        {"u": url},
    )


def list_tables(engine: Engine, connection_id: str) -> list[dict]:
    return _rows(
        engine,
        """
        SELECT t.id, t.schema_name, t.name, t.row_estimate,
               COALESCE(tm.name, '') AS term_name,
               (SELECT COUNT(*) FROM catalog_column c WHERE c.table_id = t.id) AS column_count
        FROM catalog_table t
        LEFT JOIN table_term tt ON tt.table_id = t.id
        LEFT JOIN term tm ON tm.id = tt.term_id
        WHERE t.connection_id = :cid
        ORDER BY t.row_estimate DESC, t.schema_name, t.name
        """,
        {"cid": connection_id},
    )


def get_table(engine: Engine, connection_id: str, schema_name: str | None, name: str) -> dict | None:
    if schema_name:
        return _one(
            engine,
            "SELECT * FROM catalog_table WHERE connection_id = :cid "
            "AND schema_name = :s AND name = :n",
            {"cid": connection_id, "s": schema_name, "n": name},
        )
    return _one(
        engine,
        "SELECT * FROM catalog_table WHERE connection_id = :cid "
        "AND LOWER(name) = LOWER(:n) ORDER BY schema_name LIMIT 1",
        {"cid": connection_id, "n": name},
    )


def get_columns(engine: Engine, table_id: str) -> list[dict]:
    return _rows(
        engine,
        "SELECT id, name, datatype, nullable, is_primary_key, is_declared_fk, "
        "fk_target_table, fk_target_column, sample_values "
        "FROM catalog_column WHERE table_id = :tid ORDER BY name",
        {"tid": table_id},
    )


def get_column(engine: Engine, column_id: str) -> dict | None:
    return _one(engine, "SELECT * FROM catalog_column WHERE id = :cid", {"cid": column_id})


def catalog_table_columns(engine: Engine, connection_id: str) -> dict[str, list[str]]:
    rows = _rows(
        engine,
        """
        SELECT t.schema_name, t.name, c.name AS column_name
        FROM catalog_table t
        JOIN catalog_column c ON c.table_id = t.id
        WHERE t.connection_id = :cid
        ORDER BY t.schema_name, t.name, c.name
        """,
        {"cid": connection_id},
    )
    catalog: dict[str, list[str]] = {}
    for row in rows:
        key = f"{row['schema_name']}.{row['name']}"
        catalog.setdefault(key, []).append(row["column_name"])
    return catalog


def resolve_column_ref(
    engine: Engine, connection_id: str, schema_name: str | None, table: str, column: str
) -> dict | None:
    """Find a catalog column by (schema?, table, column) with case-insensitive fallback."""
    params: dict = {"cid": connection_id, "t": table, "c": column}
    schema_filter = "AND t.schema_name = :s" if schema_name else ""
    if schema_name:
        params["s"] = schema_name
    row = _one(
        engine,
        f"""
        SELECT c.id, c.name AS column_name, c.sample_values, t.id AS table_id,
               t.schema_name, t.name AS table_name
        FROM catalog_column c
        JOIN catalog_table t ON t.id = c.table_id
        WHERE t.connection_id = :cid AND t.name = :t AND c.name = :c {schema_filter}
        """,
        params,
    )
    if row:
        return row
    fallback = "AND LOWER(t.schema_name) = LOWER(:s)" if schema_name else ""
    if schema_name:
        params["s"] = schema_name
    return _one(
        engine,
        f"""
        SELECT c.id, c.name AS column_name, c.sample_values, t.id AS table_id,
               t.schema_name, t.name AS table_name
        FROM catalog_column c
        JOIN catalog_table t ON t.id = c.table_id
        WHERE t.connection_id = :cid AND LOWER(t.name) = LOWER(:t)
          AND LOWER(c.name) = LOWER(:c) {fallback}
        """,
        params,
    )


def register_declared_foreign_keys(engine: Engine, connection_id: str) -> int:
    """Turn the schema's declared FKs into trusted join edges.

    Declared keys are schema facts, not inference: they are stored with
    ``method='declared'`` without data validation, exactly as
    NVIDIA/auto-ontology merges declared keys ahead of inferred ones.
    """
    rows = _rows(
        engine,
        """
        SELECT c.id, c.fk_target_table, c.fk_target_column
        FROM catalog_column c
        JOIN catalog_table t ON t.id = c.table_id
        WHERE t.connection_id = :cid AND c.is_declared_fk
        """,
        {"cid": connection_id},
    )
    created = 0
    with engine.begin() as conn:
        for row in rows:
            target_table = (row["fk_target_table"] or "").split(".")[-1]
            if not target_table:
                continue
            target = conn.execute(
                text(
                    """
                    SELECT c2.id FROM catalog_column c2
                    JOIN catalog_table t2 ON t2.id = c2.table_id
                    WHERE t2.connection_id = :cid AND LOWER(t2.name) = LOWER(:tt)
                      AND LOWER(c2.name) = LOWER(:tc)
                    """
                ),
                {"cid": connection_id, "tt": target_table, "tc": row["fk_target_column"]},
            ).fetchone()
            if not target:
                continue
            existing = conn.execute(
                text(
                    "SELECT 1 FROM semantic_fk WHERE from_column_id = :f AND to_column_id = :t"
                ),
                {"f": row["id"], "t": target[0]},
            ).fetchone()
            if existing:
                continue
            conn.execute(
                text(
                    "INSERT INTO semantic_fk (id, from_column_id, to_column_id, method, "
                    "join_returns_rows, matched_ratio, created_at) "
                    "VALUES (:id, :f, :t, 'declared', 1, 1.0, :c)"
                ),
                {"id": new_id(), "f": row["id"], "t": target[0], "c": now()},
            )
            created += 1
    return created


def propose_term(engine: Engine, name: str, description: str, synonyms: list[str],
                 table_ids: list[str]) -> dict:
    existing = _one(engine, "SELECT id FROM term WHERE name = :n", {"n": name})
    if existing:
        return {"ok": False, "error": f"term '{name}' already exists", "term_id": existing["id"]}
    term_id = new_id()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO term (id, name, description, synonyms, updated_at) "
                "VALUES (:id, :n, :d, :s, :t)"
            ),
            {"id": term_id, "n": name, "d": description, "s": ", ".join(synonyms), "t": now()},
        )
        for table_id in table_ids:
            conn.execute(
                text(
                    "INSERT INTO table_term (table_id, term_id) VALUES (:tid, :tmid) "
                    "ON CONFLICT DO NOTHING"
                ),
                {"tid": table_id, "tmid": term_id},
            )
    return {"ok": True, "term_id": term_id}


def get_term(engine: Engine, name_or_id: str) -> dict | None:
    return _one(
        engine,
        "SELECT * FROM term WHERE id = :x OR LOWER(name) = LOWER(:x)",
        {"x": name_or_id},
    )


def propose_column_attribute(
    engine: Engine, term_id: str, column_id: str, description: str
) -> dict:
    existing = _one(
        engine,
        "SELECT id FROM column_attribute WHERE term_id = :t AND column_id = :c",
        {"t": term_id, "c": column_id},
    )
    with engine.begin() as conn:
        if existing:
            conn.execute(
                text(
                    "UPDATE column_attribute SET description = :d, certified = FALSE, "
                    "updated_at = :t WHERE id = :i"
                ),
                {"d": description, "t": now(), "i": existing["id"]},
            )
            return {"ok": True, "attribute_id": existing["id"], "updated": True}
        attribute_id = new_id()
        conn.execute(
            text(
                "INSERT INTO column_attribute (id, term_id, column_id, description, updated_at) "
                "VALUES (:id, :t, :c, :d, :t2)"
            ),
            {"id": attribute_id, "t": term_id, "c": column_id, "d": description, "t2": now()},
        )
        return {"ok": True, "attribute_id": attribute_id, "updated": False}


def propose_foreign_key(
    engine: Engine, from_column_id: str, to_column_id: str, method: str,
    join_returns_rows: bool, matched_ratio: float,
) -> dict:
    if method not in ("declared", "inferred"):
        return {"ok": False, "error": "method must be 'declared' or 'inferred'"}
    if method == "inferred" and not join_returns_rows:
        return {"ok": False, "error": "the join returns no rows; an inferred join is not stored"}
    existing = _one(
        engine,
        "SELECT id FROM semantic_fk WHERE from_column_id = :f AND to_column_id = :t",
        {"f": from_column_id, "t": to_column_id},
    )
    if existing:
        return {"ok": False, "error": "this foreign key already exists", "fk_id": existing["id"]}
    fk_id = new_id()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO semantic_fk (id, from_column_id, to_column_id, method, "
                "join_returns_rows, matched_ratio, created_at) "
                "VALUES (:id, :f, :t, :m, :r, :ra, :c)"
            ),
            {"id": fk_id, "f": from_column_id, "t": to_column_id, "m": method,
             "r": join_returns_rows, "ra": matched_ratio, "c": now()},
        )
    return {"ok": True, "fk_id": fk_id}


def propose_sql_attribute(
    engine: Engine, term_id: str, name: str, sql: str, description: str
) -> dict:
    existing = _one(
        engine,
        "SELECT id FROM sql_attribute WHERE term_id = :t AND name = :n",
        {"t": term_id, "n": name},
    )
    if existing:
        return {"ok": False, "error": f"sql attribute '{name}' already exists on this term"}
    attribute_id = new_id()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sql_attribute (id, term_id, name, sql, description, updated_at) "
                "VALUES (:id, :t, :n, :s, :d, :t2)"
            ),
            {"id": attribute_id, "t": term_id, "n": name, "s": sql, "d": description, "t2": now()},
        )
    return {"ok": True, "sql_attribute_id": attribute_id}


def certify(engine: Engine, kind: str, ref: str) -> dict:
    tables = {
        "term": ("term", "id"),
        "column_attribute": ("column_attribute", "id"),
        "semantic_fk": ("semantic_fk", "id"),
        "sql_attribute": ("sql_attribute", "id"),
    }
    if kind not in tables:
        return {"ok": False, "error": f"unknown kind '{kind}'"}
    target, _ = tables[kind]
    with engine.begin() as conn:
        result = conn.execute(
            text(f"UPDATE {target} SET certified = TRUE WHERE id = :r OR TRUE = FALSE"),
            {"r": ref},
        )
        if result.rowcount == 0:
            return {"ok": False, "error": f"no {kind} with id '{ref}'"}
    return {"ok": True, "certified": kind, "id": ref}


def build_status(engine: Engine, connection_id: str) -> dict:
    row = _one(
        engine,
        """
        SELECT COUNT(*) AS tables_total,
               COUNT(tt.term_id) AS tables_with_terms
        FROM catalog_table t
        LEFT JOIN table_term tt ON tt.table_id = t.id
        WHERE t.connection_id = :cid
        """,
        {"cid": connection_id},
    )
    counts = _one(
        engine,
        """
        SELECT
          (SELECT COUNT(*) FROM term) AS terms,
          (SELECT COUNT(*) FROM term WHERE certified) AS terms_certified,
          (SELECT COUNT(*) FROM semantic_fk) AS foreign_keys,
          (SELECT COUNT(*) FROM sql_attribute) AS sql_attributes
        """,
    )
    remaining = _rows(
        engine,
        """
        SELECT t.schema_name, t.name FROM catalog_table t
        LEFT JOIN table_term tt ON tt.table_id = t.id
        WHERE t.connection_id = :cid AND tt.term_id IS NULL
        ORDER BY t.row_estimate DESC LIMIT 10
        """,
        {"cid": connection_id},
    )
    return {
        "tables_total": row["tables_total"] if row else 0,
        "tables_with_terms": row["tables_with_terms"] if row else 0,
        **(counts or {}),
        "tables_without_terms": [f"{r['schema_name']}.{r['name']}" for r in remaining],
    }


def join_edges(engine: Engine) -> list[dict]:
    return _rows(
        engine,
        """
        SELECT f.id, cf.name AS from_column, tf.name AS from_table,
               tf.schema_name AS from_schema, ct.name AS to_column,
               tt.name AS to_table, tt.schema_name AS to_schema,
               f.method, f.certified
        FROM semantic_fk f
        JOIN catalog_column cf ON cf.id = f.from_column_id
        JOIN catalog_table tf ON tf.id = cf.table_id
        JOIN catalog_column ct ON ct.id = f.to_column_id
        JOIN catalog_table tt ON tt.id = ct.table_id
        """,
    )


def join_path(engine: Engine, from_table: str, to_table: str) -> dict:
    """BFS over validated join edges between table names (case-insensitive)."""
    edges = join_edges(engine)
    adjacency: dict[str, list[tuple[str, dict]]] = {}
    for edge in edges:
        a = f"{edge['from_schema']}.{edge['from_table']}".lower()
        b = f"{edge['to_schema']}.{edge['to_table']}".lower()
        adjacency.setdefault(a, []).append((b, edge))
        adjacency.setdefault(b, []).append((a, edge))
    start, goal = from_table.lower(), to_table.lower()
    if start == goal:
        return {"ok": True, "path": [from_table], "joins": []}
    visited = {start}
    queue: list[tuple[str, list[str], list[dict]]] = [(start, [from_table], [])]
    while queue:
        current, path, joins = queue.pop(0)
        for neighbor, edge in adjacency.get(current, []):
            if neighbor in visited:
                continue
            new_path = path + [edge["to_table"] if neighbor == f"{edge['to_schema']}.{edge['to_table']}".lower() else edge["from_table"]]
            new_joins = joins + [edge]
            if neighbor == goal:
                return {"ok": True, "path": new_path, "joins": new_joins}
            visited.add(neighbor)
            queue.append((neighbor, new_path, new_joins))
    return {"ok": False, "error": f"no validated join path between '{from_table}' and '{to_table}'"}


def _term_table_map(engine: Engine) -> dict[str, list[str]]:
    """term id -> list of qualified table names it maps to (portable aggregation)."""
    mapping: dict[str, list[str]] = {}
    for row in _rows(
        engine,
        """
        SELECT tt.term_id, t.schema_name, t.name
        FROM table_term tt
        JOIN catalog_table t ON t.id = tt.table_id
        """,
    ):
        mapping.setdefault(row["term_id"], []).append(
            f"{row['schema_name']}.{row['name']}"
        )
    return mapping


def all_hits(engine: Engine) -> list[Hit]:
    """Load the searchable ontology surface into memory."""
    hits: list[Hit] = []
    term_tables = _term_table_map(engine)
    for row in _rows(
        engine,
        """
        SELECT tm.id, tm.name, tm.description, tm.synonyms, tm.certified
        FROM term tm
        """,
    ):
        hits.append(
            Hit(
                id=f"term:{row['id']}",
                kind="term",
                name=row["name"],
                description=row["description"],
                synonyms=[s.strip() for s in (row["synonyms"] or "").split(",") if s.strip()],
                certified=row["certified"],
                payload={"tables": ", ".join(term_tables.get(row["id"], []))},
            )
        )
    for row in _rows(
        engine,
        """
        SELECT ca.id, ca.description, ca.certified, c.name AS column_name,
               c.datatype, c.sample_values, t.name AS table_name, t.schema_name,
               tm.name AS term_name, tm.certified AS term_certified
        FROM column_attribute ca
        JOIN term tm ON tm.id = ca.term_id
        JOIN catalog_column c ON c.id = ca.column_id
        JOIN catalog_table t ON t.id = c.table_id
        """,
    ):
        hits.append(
            Hit(
                id=f"column_attribute:{row['id']}",
                kind="column_attribute",
                name=f"{row['term_name']}.{row['column_name']}",
                description=row["description"] or "",
                synonyms=[row["column_name"]],
                certified=row["certified"] or row["term_certified"],
                payload={
                    "table": f"{row['schema_name']}.{row['table_name']}",
                    "datatype": row["datatype"],
                    "sample_values": row["sample_values"],
                },
            )
        )
    for row in _rows(
        engine,
        """
        SELECT sa.id, sa.name, sa.sql, sa.description, sa.certified,
               tm.name AS term_name, tm.certified AS term_certified
        FROM sql_attribute sa
        JOIN term tm ON tm.id = sa.term_id
        """,
    ):
        hits.append(
            Hit(
                id=f"sql_attribute:{row['id']}",
                kind="sql_attribute",
                name=f"{row['term_name']}.{row['name']}",
                description=row["description"] or "",
                synonyms=[row["name"]],
                certified=row["certified"] or row["term_certified"],
                payload={"sql": row["sql"], "term": row["term_name"]},
            )
        )
    return hits


def export_yaml(engine: Engine) -> str:
    import yaml

    term_tables = _term_table_map(engine)
    terms = _rows(
        engine,
        """
        SELECT tm.id, tm.name, tm.description, tm.synonyms, tm.certified
        FROM term tm ORDER BY tm.name
        """,
    )
    for row in terms:
        row["tables"] = term_tables.get(row["id"], [])
    doc = {
        "terms": terms,
        "column_attributes": _rows(
            engine,
            """
            SELECT ca.id, tm.name AS term, t.name AS table_name, t.schema_name,
                   c.name AS column_name, ca.description, ca.certified
            FROM column_attribute ca
            JOIN term tm ON tm.id = ca.term_id
            JOIN catalog_column c ON c.id = ca.column_id
            JOIN catalog_table t ON t.id = c.table_id
            ORDER BY tm.name, t.name, c.name
            """,
        ),
        "foreign_keys": _rows(
            engine,
            """
            SELECT f.id, f.method, f.join_returns_rows, f.matched_ratio, f.certified,
                   tf.schema_name AS from_schema, tf.name AS from_table,
                   cf.name AS from_column,
                   tt.schema_name AS to_schema, tt.name AS to_table,
                   ct.name AS to_column
            FROM semantic_fk f
            JOIN catalog_column cf ON cf.id = f.from_column_id
            JOIN catalog_table tf ON tf.id = cf.table_id
            JOIN catalog_column ct ON ct.id = f.to_column_id
            JOIN catalog_table tt ON tt.id = ct.table_id
            ORDER BY tf.name, cf.name
            """,
        ),
        "sql_attributes": _rows(
            engine,
            """
            SELECT sa.id, tm.name AS term, sa.name, sa.sql, sa.description, sa.certified
            FROM sql_attribute sa JOIN term tm ON tm.id = sa.term_id
            ORDER BY tm.name, sa.name
            """,
        ),
    }
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)
