"""The MCP server: 14 deterministic tools over the ontology.

Tool descriptions are written for the connected agent; tool results carry
factual, situation-specific guidance so the agent learns the workflow
without a system prompt.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from ontology_mcp import ontology
from ontology_mcp import search as search_mod
from ontology_mcp import session as session_mod
from ontology_mcp import source as source_mod
from ontology_mcp.config import get_settings
from ontology_mcp.db import ensure_schema, metadata_engine
from ontology_mcp.validation import check_sql

metadata: Engine | None = None
_sources: dict[str, source_mod.SourceRef] = {}


def _default_source() -> source_mod.SourceRef | None:
    if not get_settings().source_database_url:
        return None
    return _source_for(get_settings().source_database_url)


def _mysql_engine(url: str) -> Engine:
    url = source_mod.pymysql_url(url)
    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"charset": "utf8mb4"},
    )
    timeout_seconds = get_settings().sql_timeout_seconds

    @event.listens_for(engine, "connect")
    def _set_timeout(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f"SET SESSION max_execution_time={int(timeout_seconds * 1000)}")
        except Exception:
            try:
                cursor.execute(f"SET SESSION max_statement_time={timeout_seconds}")
            except Exception:
                pass
        finally:
            cursor.close()
    return engine


def _source_for(url: str) -> source_mod.SourceRef:
    if url in _sources:
        return _sources[url]
    if url.startswith("postgresql"):
        engine = create_engine(
            url,
            pool_pre_ping=True,
            connect_args={"options": "-c statement_timeout=30000"},
        )
    elif url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})
    elif url.startswith("mysql"):
        engine = _mysql_engine(url)
    else:
        engine = create_engine(url, pool_pre_ping=True)
    dialect = engine.dialect.name
    ref = source_mod.SourceRef(engine=engine, dialect=dialect)
    _sources[url] = ref
    return ref


def _require_source() -> source_mod.SourceRef:
    ref = _default_source()
    if ref is None:
        raise RuntimeError(
            "no source database configured: set SOURCE_DATABASE_URL or call "
            "connect_database first"
        )
    return ref


def _connection(engine_ref: source_mod.SourceRef, name: str) -> tuple[str, bool]:
    """Resolve the metadata connection for the default source by its URL.

    Tools never need to agree on a connection label: whichever name
    connect_database was given, the URL of SOURCE_DATABASE_URL identifies
    the catalog.
    """
    url = get_settings().source_database_url or ""
    connection = ontology.get_connection_by_url(metadata, url) if url else None
    if connection:
        return connection["id"], False
    connection_id = ontology.get_or_create_connection(
        metadata, name, url, engine_ref.dialect
    )
    return connection_id, True


def register_tools(mcp) -> None:
    global metadata
    metadata = metadata_engine()
    ensure_schema(metadata)

    @mcp.tool(
        name="connect_database",
        description=(
            "Ingest the catalog of the source database: tables, columns, primary keys, "
            "declared foreign keys, and value samples. Call this first, once per "
            "database. Safe to call again: it refreshes the catalog and keeps every "
            "ontology element you or other agents already built. After this, follow "
            "the suggested build order: describe the largest tables, propose terms, "
            "then propose foreign keys and metric SQL."
        ),
    )
    def connect_database(
        name: Annotated[str, Field(
            description="Label for this source connection, e.g. 'app-db'. Reuse the "
            "same label to refresh an already-ingested catalog; ontology elements "
            "are kept.")] = "default",
    ) -> str:
        """Ingest the source catalog into the ontology metadata store."""
        ref = _require_source()
        connection_id, fresh = _connection(ref, name)
        try:
            result = source_mod.ingest_catalog(ref, metadata, connection_id)
        except Exception as exc:
            return f"Ingest failed: {source_mod.execution_error_message(exc)}"
        failures = result.get("sampling_failures") or []
        status = ontology.build_status(metadata, connection_id)
        if fresh:
            intro = (
                f"Ingested {result['tables_ingested']} tables from '{name}'. "
                "The ontology is empty. Suggested build order: (1) describe_table on "
                "the largest transactional tables, (2) propose_term to name the "
                "business concepts they hold, (3) propose_foreign_key for joins the "
                "schema does not declare, (4) propose_sql_attribute for metrics the "
                "business cares about, (5) certify each reviewed element."
            )
        else:
            intro = (
                f"Refreshed the catalog of '{name}': {result['tables_ingested']} tables. "
                "Existing ontology elements were kept."
            )
        warning = ""
        if failures:
            listed = "; ".join(f"{table} ({reason})" for table, reason in failures)
            warning = (
                f"\n\nWarning: value sampling failed for {len(failures)} table(s): "
                f"{listed}. Those tables were cataloged, but describe_table will "
                "show them without sample values."
            )
        return (
            f"{intro}{warning}\n\nProgress: {status['tables_with_terms']}/{status['tables_total']} "
            f"tables have terms; {status.get('terms', 0)} terms total "
            f"({status.get('terms_certified', 0)} certified)."
        )

    @mcp.tool(
        name="list_tables",
        description=(
            "List every catalog table with its row estimate, column count, and the "
            "term that represents it (if any). Use it to plan the build or to see "
            "which tables still lack terms."
        ),
    )
    def list_tables(
        name: Annotated[str, Field(
            description="Source connection label, as given to connect_database.")] = "default",
    ) -> str:
        """Catalog overview with per-table term coverage."""
        ref = _require_source()
        connection_id, _ = _connection(ref, name)
        tables = ontology.list_tables(metadata, connection_id)
        if not tables:
            return "The catalog is empty. Call connect_database first."
        lines = []
        for t in tables:
            key = source_mod.table_key(t["schema_name"], t["name"])
            term = f" -> term: {t['term_name']}" if t["term_name"] else " -> no term yet"
            lines.append(
                f"{key} ({t['column_count']} cols, ~{t['row_estimate']} rows){term}"
            )
        covered = sum(1 for t in tables if t["term_name"])
        return (
            f"{len(tables)} tables, {covered} with terms.\n\n" + "\n".join(lines)
        )

    @mcp.tool(
        name="describe_table",
        description=(
            "Show one table in full: columns, types, keys, declared foreign keys, "
            "sample values, and the term that represents it. Use this before "
            "proposing terms for the table. Pass schema_name only when the bare "
            "table name is ambiguous."
        ),
    )
    def describe_table(
        table: Annotated[str, Field(
            description="Table name as shown by list_tables, e.g. 'sales.invoices'.")],
        schema_name: Annotated[str, Field(
            description="Optional schema; pass it only when the bare table name is "
            "ambiguous. Leave empty otherwise.")] = "",
    ) -> str:
        """Columns, types, keys, samples, and related terms for one table."""
        ref = _require_source()
        connection_id, _ = _connection(ref, "default")
        schema_resolved = schema_name or None
        bare = table
        if "." in bare:
            schema_resolved, bare = bare.split(".", 1)
        row = ontology.get_table(metadata, connection_id, schema_resolved, bare)
        if not row:
            tables = ontology.list_tables(metadata, connection_id)
            names = [source_mod.table_key(t["schema_name"], t["name"]) for t in tables]
            close = search_mod.name_rank(table, [search_mod.Hit(id=n, kind="table", name=n, description="", synonyms=[], certified=False, payload={}) for n in names])
            suggestion = max(close, key=close.get) if close else None
            return (
                f"Table '{table}' is not in the catalog."
                + (f" Closest match: '{suggestion}'." if suggestion else "")
                + " Call list_tables to see what exists."
            )
        columns = ontology.get_columns(metadata, row["id"])
        key = source_mod.table_key(row["schema_name"], row["name"])
        session_mod.mark_shown_tables("default", [key])
        lines = [f"{key} (~{row['row_estimate']} rows)"]
        for c in columns:
            flags = []
            if c["is_primary_key"]:
                flags.append("PK")
            if c["is_declared_fk"]:
                flags.append(f"FK -> {c['fk_target_table']}.{c['fk_target_column']}")
            flag_text = f" [{', '.join(flags)}]" if flags else ""
            samples = f" samples: {c['sample_values']}" if c["sample_values"] else ""
            lines.append(f"  {c['name']} {c['datatype']}{flag_text}{samples}")
        return "\n".join(lines)

    @mcp.tool(
        name="propose_term",
        description=(
            "Name a business concept and map it to one or more catalog tables. "
            "Give a clear description (what it means in this business) and synonyms "
            "users might say instead. Example: propose_term(name='Invoice Line', "
            "description='A single billed item on an invoice', "
            "synonyms=['line item', 'revenue line'], tables=['sales.invoicelines']). "
            "Names must be unique; edit by proposing a new term only after removing "
            "the old one via export review."
        ),
    )
    def propose_term(
        name: Annotated[str, Field(
            description="Business-concept name in Title Case, e.g. 'Invoice Line'; "
            "must be unique across the ontology.")],
        description: Annotated[str, Field(
            description="What the concept means in this business, one to three "
            "sentences; this is what retrieval matches questions against.")],
        synonyms: Annotated[list[str] | None, Field(
            description="Alternative words users might say instead, e.g. "
            "['bill', 'factur']; fills the gap left by the absence of embeddings.")] = None,
        tables: Annotated[list[str] | None, Field(
            description="Catalog tables this concept maps to, e.g. "
            "['sales.invoicelines'].")] = None,
    ) -> str:
        """Store a business concept and map it to catalog tables."""
        synonyms = synonyms or []
        tables = tables or []
        ref = _require_source()
        connection_id, _ = _connection(ref, "default")
        table_ids = []
        skipped = []
        for ref_table in tables:
            schema_name = None
            bare = ref_table
            if "." in ref_table:
                schema_name, bare = ref_table.split(".", 1)
            row = ontology.get_table(metadata, connection_id, schema_name, bare)
            if row:
                table_ids.append(row["id"])
            else:
                skipped.append(ref_table)
        result = ontology.propose_term(metadata, name, description, synonyms, table_ids)
        if not result["ok"]:
            return f"Refused: {result['error']}."
        note = ""
        if skipped:
            note = f" Skipped unknown tables: {', '.join(skipped)}."
        status = ontology.build_status(metadata, connection_id)
        return (
            f"Term '{name}' stored and mapped to {len(table_ids)} table(s).{note}\n"
            f"Next: propose_column_attribute for its important columns, or "
            f"propose_foreign_key if this term's tables join to others.\n"
            f"Progress: {status['tables_with_terms']}/{status['tables_total']} tables have terms."
        )

    @mcp.tool(
        name="propose_column_attribute",
        description=(
            "Describe one column under a term: what the value means in the business. "
            "Example: propose_column_attribute(term='Invoice Line', "
            "table='sales.invoicelines', column='extendedprice', "
            "description='Price times quantity for this line, before tax'). The "
            "description is what retrieval matches user questions against."
        ),
    )
    def propose_column_attribute(
        term: Annotated[str, Field(
            description="Existing term name, as passed to propose_term.")],
        table: Annotated[str, Field(
            description="Table holding the column, e.g. 'sales.invoicelines'.")],
        column: Annotated[str, Field(
            description="Exact column name as shown by describe_table.")],
        description: Annotated[str, Field(
            description="What the value means in the business, e.g. 'Price times "
            "quantity for this line, before tax'.")],
    ) -> str:
        """Store a column description under a term."""
        ref = _require_source()
        connection_id, _ = _connection(ref, "default")
        term_row = ontology.get_term(metadata, term)
        if not term_row:
            return f"Refused: term '{term}' does not exist. Call propose_term first."
        schema_name = None
        bare = table
        if "." in table:
            schema_name, bare = table.split(".", 1)
        col = ontology.resolve_column_ref(metadata, connection_id, schema_name, bare, column)
        if not col:
            return f"Refused: column '{column}' not found on table '{table}'."
        result = ontology.propose_column_attribute(metadata, term_row["id"], col["id"], description)
        verb = "updated" if result.get("updated") else "stored"
        return f"Column attribute {verb}: {term_row['name']}.{col['column_name']} on {col['schema_name']}.{col['table_name']}."

    @mcp.tool(
        name="propose_foreign_key",
        description=(
            "Propose a join between two catalog columns. The server runs the join "
            "against the source data before storing it: inferred joins that return "
            "no rows are refused, and the stored record keeps the matched row ratio "
            "as evidence. Use for joins the schema does not declare. Example: "
            "propose_foreign_key(table='sales.orders', column='customer_id', "
            "to_table='sales.customers', to_column='id', method='inferred')."
        ),
    )
    def propose_foreign_key(
        table: Annotated[str, Field(
            description="Table on the 'many' side, e.g. 'sales.orders'.")],
        column: Annotated[str, Field(
            description="Join column on that table, e.g. 'customer_id'.")],
        to_table: Annotated[str, Field(
            description="Referenced table, e.g. 'sales.customers'.")],
        to_column: Annotated[str, Field(
            description="Referenced column, usually its primary key.")],
        method: Annotated[str, Field(
            description="'declared' when the schema already declares the key, "
            "'inferred' when you deduced it; inferred joins that return no rows "
            "are refused.")] = "inferred",
    ) -> str:
        """Propose a join; validated by running it against the source."""
        ref = _require_source()
        connection_id, _ = _connection(ref, "default")
        schema_name = None
        bare = table
        if "." in table:
            schema_name, bare = table.split(".", 1)
        from_col = ontology.resolve_column_ref(metadata, connection_id, schema_name, bare, column)
        if not from_col:
            return f"Refused: column '{column}' not found on table '{table}'."
        to_schema = None
        to_bare = to_table
        if "." in to_table:
            to_schema, to_bare = to_table.split(".", 1)
        to_col = ontology.resolve_column_ref(metadata, connection_id, to_schema, to_bare, to_column)
        if not to_col:
            return f"Refused: column '{to_column}' not found on table '{to_table}'."
        verdict = source_mod.validate_join(
            ref,
            from_col["schema_name"], from_col["table_name"], from_col["column_name"],
            to_col["schema_name"], to_col["table_name"], to_col["column_name"],
        )
        if not verdict.get("ok"):
            return f"Validation failed: {verdict.get('error')}"
        result = ontology.propose_foreign_key(
            metadata, from_col["id"], to_col["id"], method,
            verdict["join_returns_rows"], verdict["matched_ratio"],
        )
        if not result["ok"]:
            return f"Refused: {result['error']}."
        ratio = verdict["matched_ratio"]
        quality = "strong" if ratio >= 0.9 else "partial"
        return (
            f"Join stored ({method}): {from_col['schema_name']}.{from_col['table_name']}."
            f"{from_col['column_name']} -> {to_col['schema_name']}.{to_col['table_name']}."
            f"{to_col['column_name']}. Evidence: {verdict['inner_count']} of "
            f"{verdict['left_count']} rows matched ({quality}, ratio {ratio})."
        )

    @mcp.tool(
        name="propose_sql_attribute",
        description=(
            "Store a reviewed SQL metric under a term, so every future answer "
            "computes the measure the same way. The SQL must be a read-only SELECT "
            "naming only catalog tables and columns. Example: "
            "propose_sql_attribute(term='Revenue', name='total_revenue', "
            "sql='SELECT SUM(il.extendedprice) FROM sales.invoicelines il', "
            "description='Revenue sums the extended price of invoice lines')."
        ),
    )
    def propose_sql_attribute(
        term: Annotated[str, Field(
            description="Existing term the metric belongs to, e.g. 'Revenue'.")],
        name: Annotated[str, Field(
            description="Short metric name, e.g. 'total_revenue'; unique per term.")],
        sql: Annotated[str, Field(
            description="One read-only SELECT naming only catalog tables and "
            "columns, e.g. 'SELECT SUM(il.extendedprice) FROM "
            "sales.invoicelines il'.")],
        description: Annotated[str, Field(
            description="What the metric computes and how it should be used.")] = "",
    ) -> str:
        """Store reviewed metric SQL under a term."""
        ref = _require_source()
        connection_id, _ = _connection(ref, "default")
        term_row = ontology.get_term(metadata, term)
        if not term_row:
            return f"Refused: term '{term}' does not exist. Call propose_term first."
        catalog = ontology.catalog_table_columns(metadata, connection_id)
        check = check_sql(sql, ref.dialect, catalog)
        if not check.ok:
            return f"Refused: {check.error}."
        result = ontology.propose_sql_attribute(metadata, term_row["id"], name, sql, description)
        if not result["ok"]:
            return f"Refused: {result['error']}."
        return f"SQL attribute '{name}' stored under term '{term_row['name']}'. Certify it after review."

    @mcp.tool(
        name="certify",
        description=(
            "Mark a reviewed element as certified. Certified elements rank first in "
            "retrieve and carry extra trust. Certify only what you have checked "
            "against the data: kind is one of 'term', 'column_attribute', "
            "'semantic_fk', 'sql_attribute', and ref is the id returned when it was "
            "created."
        ),
    )
    def certify(
        kind: Annotated[str, Field(
            description="One of 'term', 'column_attribute', 'semantic_fk', "
            "'sql_attribute'.")],
        ref: Annotated[str, Field(
            description="Id returned when the element was created, e.g. the "
            "'term_id' from propose_term.")],
    ) -> str:
        """Mark a reviewed element as certified."""
        result = ontology.certify(metadata, kind, ref)
        if not result["ok"]:
            return f"Refused: {result['error']}."
        return f"Certified {kind} '{ref}'."

    @mcp.tool(
        name="build_status",
        description=(
            "Show ontology build progress: how many tables have terms, counts of "
            "terms, certified terms, foreign keys, and SQL attributes, plus the "
            "largest tables still without terms. Use it to decide what to build next."
        ),
    )
    def build_status(
        name: Annotated[str, Field(
            description="Source connection label, as given to connect_database.")] = "default",
    ) -> str:
        """Build progress across the catalog."""
        ref = _require_source()
        connection_id, _ = _connection(ref, name)
        status = ontology.build_status(metadata, connection_id)
        remaining = ", ".join(status["tables_without_terms"]) or "none"
        return (
            f"Tables: {status['tables_with_terms']}/{status['tables_total']} have terms. "
            f"Terms: {status.get('terms', 0)} ({status.get('terms_certified', 0)} certified). "
            f"Foreign keys: {status.get('foreign_keys', 0)}. "
            f"SQL attributes: {status.get('sql_attributes', 0)}.\n"
            f"Largest tables without terms: {remaining}"
        )

    @mcp.tool(
        name="export_ontology",
        description=(
            "Dump the whole ontology as YAML: terms with their tables, column "
            "attributes, validated foreign keys, and SQL attributes. Use it to back "
            "up or review the ontology."
        ),
    )
    def export_ontology() -> str:
        """Export the ontology as YAML."""
        return ontology.export_yaml(metadata)

    @mcp.tool(
        name="retrieve",
        description=(
            "Search the ontology for business concepts, column meanings, and named "
            "calculations. ALWAYS call this before run_sql. Query with the user's "
            "business words, not physical column names. Results lead with certified "
            "definitions (reviewed metric SQL), then terms with the tables that hold "
            "them, join paths, and column attributes with sample values. If the "
            "result is empty, try a more common word or call check_answerable to see "
            "which words of the question the ontology does not cover."
        ),
    )
    def retrieve(
        query: Annotated[str, Field(
            description="The user's business words, not physical column names, "
            "e.g. 'revenue per region June 2015'.")],
        limit: Annotated[int, Field(
            description="Maximum number of results, 10 by default; raise only "
            "when the first search clearly missed.")] = 10,
    ) -> str:
        """Search terms, attributes, and metrics; certified results first."""
        hits = ontology.all_hits(metadata)
        ranked = search_mod.retrieve_hits(query, hits, limit=limit)
        if not ranked:
            return (
                f"No matches for '{query}'. Try a more common business word, or call "
                "list_tables to browse the catalog directly."
            )
        blocks = []
        shown_tables: list[str] = []
        for hit in ranked:
            mark = "[certified] " if hit.certified else ""
            if hit.kind == "term":
                tables = hit.payload.get("tables") or "no tables mapped"
                blocks.append(
                    f"{mark}TERM {hit.name}: {hit.description}\n  tables: {tables}"
                    + (f"\n  synonyms: {', '.join(hit.synonyms)}" if hit.synonyms else "")
                )
                shown_tables.extend(t.split(", ") for t in [tables] if tables != "no tables mapped")
            elif hit.kind == "column_attribute":
                blocks.append(
                    f"{mark}COLUMN {hit.name} ({hit.payload.get('table')}): "
                    f"{hit.description}\n  type: {hit.payload.get('datatype')}"
                    + (f"\n  samples: {hit.payload.get('sample_values')}" if hit.payload.get("sample_values") else "")
                )
                shown_tables.append([hit.payload.get("table") or ""])
            else:
                blocks.append(
                    f"{mark}SQL ATTRIBUTE {hit.name}: {hit.description}\n  sql: {hit.payload.get('sql')}"
                )
        flat_tables: list[str] = []
        for group in shown_tables:
            flat_tables.extend(group)
        session_mod.mark_shown_tables("default", flat_tables)
        return "\n\n".join(blocks)

    @mcp.tool(
        name="find_join_path",
        description=(
            "Find the shortest chain of validated joins between two tables, with the "
            "ON conditions ready to paste into SQL. Use it when retrieve shows two "
            "tables but not how they connect."
        ),
    )
    def find_join_path(
        from_table: Annotated[str, Field(
            description="Start table, e.g. 'sales.invoices'.")],
        to_table: Annotated[str, Field(
            description="Goal table, e.g. 'application.stateprovinces'.")],
    ) -> str:
        """Shortest validated join path between two tables."""
        result = ontology.join_path(metadata, from_table, to_table)
        if not result["ok"]:
            return (
                f"{result['error']}. Propose the join with propose_foreign_key if you "
                "believe one exists; the server will validate it against the data."
            )
        lines = []
        for edge in result["joins"]:
            lines.append(
                f"  {edge['from_schema']}.{edge['from_table']}.{edge['from_column']} = "
                f"{edge['to_schema']}.{edge['to_table']}.{edge['to_column']}"
                f" ({edge['method']}{', certified' if edge['certified'] else ''})"
            )
        grounded: list[str] = []
        for edge in result["joins"]:
            grounded.extend([
                source_mod.table_key(edge["from_schema"], edge["from_table"]),
                source_mod.table_key(edge["to_schema"], edge["to_table"]),
            ])
        session_mod.mark_shown_tables("default", grounded)
        return "Path: " + " -> ".join(result["path"]) + "\nJoins:\n" + "\n".join(lines)

    @mcp.tool(
        name="run_sql",
        description=(
            "Execute a read-only SELECT against the source database. The query is "
            "gated before execution: every table and column must exist in the "
            "catalog (unknown names are rejected with closest-name suggestions), "
            "every table must have surfaced through retrieve or describe_table in "
            "this session, and only one SELECT statement is allowed. Compose queries "
            "from retrieve results; on rejection, fix the named issues and retry."
        ),
    )
    def run_sql(
        sql: Annotated[str, Field(
            description="One read-only SELECT composed only from tables and "
            "columns shown by retrieve or describe_table in this session. Example: "
            "'SELECT si.stockitemname, SUM(il.extendedprice) AS revenue "
            "FROM main.invoicelines il JOIN main.invoices i ON il.invoiceid = "
            "i.invoiceid WHERE sp.stateprovincename = 'Pennsylvania' "
            "GROUP BY si.stockitemname LIMIT 10'.")],
        final: Annotated[bool, Field(
            description="True for the query whose result you will present. Keep "
            "True; exploratory queries also pass through the same gate.")] = True,
    ) -> str:
        """Catalog-gated, read-only SQL execution."""
        ref = _require_source()
        connection_id, _ = _connection(ref, "default")
        catalog = ontology.catalog_table_columns(metadata, connection_id)
        check = check_sql(sql, ref.dialect, catalog)
        if not check.ok:
            return f"REJECTED: {check.error}."
        not_shown = [
            t for t in check.tables
            if not session_mod.was_shown("default", t)
        ]
        if not_shown:
            return (
                "REJECTED: these tables never appeared in a retrieve or describe_table "
                f"result in this session: {', '.join(not_shown)}. Call retrieve for "
                "them first; this gate keeps queries grounded in the ontology."
            )
        limited = sql.rstrip().rstrip(";").rstrip()
        wrapped = f"SELECT * FROM ({limited}) AS _ontology_sub LIMIT 100"
        try:
            with ref.engine.connect().execution_options(
                statement_timeout=get_settings().sql_timeout_seconds * 1000
            ) as conn:
                result = conn.execute(text(wrapped))
                keys = list(result.keys())
                rows = result.fetchall()[:100]
        except Exception as exc:
            return f"Execution error: {source_mod.execution_error_message(exc)}. Fix the query and retry."
        if not rows:
            return (
                "The query ran and returned 0 rows. Check whether the filters are too "
                "strict, or whether this data really has no matching rows."
            )
        header = " | ".join(keys)
        body = "\n".join(
            " | ".join("" if cell is None else str(cell)[:80] for cell in row)
            for row in rows[:20]
        )
        shown = len(rows)
        return (
            f"Columns: {header}\n{body}\n\n[{shown} row(s) returned, showing up to 20; "
            "the executed SQL follows]\nSQL: " + wrapped
        )

    @mcp.tool(
        name="check_answerable",
        description=(
            "Check how much of a question the ontology covers before answering. It "
            "tokenizes the question and reports which content words match terms, "
            "attributes, or metrics and which do not. If coverage is low or important "
            "words are missing, clarify with the user or answer that the data does "
            "not cover the topic instead of guessing."
        ),
    )
    def check_answerable(
        question: Annotated[str, Field(
            description="The user's question verbatim, before any rephrasing. "
            "Example: 'What was revenue for the USB food flash drive in "
            "Pennsylvania in June 2015?'.")],
    ) -> str:
        """How much of a question the ontology covers."""
        hits = ontology.all_hits(metadata)
        report = search_mod.coverage(question, hits)
        verdict = (
            "covered" if report["coverage"] >= 0.6
            else "partially covered" if report["coverage"] > 0 else "not covered"
        )
        text_out = (
            f"Question is {verdict} (coverage {report['coverage']:.0%}).\n"
            f"Covered words: {', '.join(report['covered']) or 'none'}\n"
            f"Missing words: {', '.join(report['missing']) or 'none'}"
        )
        if report["coverage"] < 0.6:
            text_out += (
                "\nRecommendation: ask the user to clarify, or state that this data "
                "does not cover the missing concepts. Do not guess their meaning."
            )
        return text_out


def create_server():
    from fastmcp import FastMCP

    mcp = FastMCP(
        "ontology-mcp",
        instructions=(
            "You are connected to a deterministic ontology engine over a SQL "
            "database. To answer data questions: check_answerable, then retrieve "
            "with the user's business words, then run_sql composed only from what "
            "retrieve showed. To build the ontology: connect_database, describe the "
            "largest tables, propose_term, propose_column_attribute, "
            "propose_foreign_key (the server validates joins against real data), "
            "propose_sql_attribute, then certify reviewed elements. The server "
            "refuses what it cannot verify; follow its guidance in rejections."
        ),
    )
    register_tools(mcp)
    return mcp


def run() -> None:
    server = create_server()
    server.run()
