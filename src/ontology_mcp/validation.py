"""SQL validation: the read-only gate before execution.

Mirrors the role of ``run_sql.py`` in NVIDIA/auto-ontology: parse the query,
reject names the catalog does not have (with closest-name suggestions), and
block anything that is not a read-only SELECT.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

FORBIDDEN_FUNCTIONS = {
    "pg_sleep",
    "sleep",
    "dblink",
    "copy",
    "lo_import",
    "lo_export",
    "readfile",
    "writefile",
    "load_file",
    "benchmark",
    "get_lock",
    "release_lock",
    "is_free_lock",
    "is_used_lock",
    "release_all_locks",
    "sys_exec",
    "sys_eval",
}

# Functions sqlglot parses as unknown (Anonymous) that are still ordinary
# read-only scalar or JSON helpers on PostgreSQL, MySQL, and SQLite.
# Everything else that sqlglot cannot map to a known function class is
# rejected, because unknown functions include PostgreSQL's file and system
# functions (pg_read_file, pg_ls_dir, current_setting, lo_import, dblink,
# pg_sleep, ...), MySQL's file, hash, and lock helpers that are not on the
# allowlist (LOAD_FILE, BENCHMARK, GET_LOCK, sys_exec, ...), and any
# user-defined function on the source database.
ALLOWED_ANONYMOUS_FUNCTIONS = {
    "date_part",
    "to_date",
    "to_timestamp",
    "setseed",
    "now",
    "array_length",
    "array_to_string",
    "string_to_array",
    "jsonb_array_elements",
    "jsonb_each",
    "jsonb_extract",
    "jsonb_object_keys",
    "json_extract",
    "json_each",
    "json_tree",
    "json_array",
    "json_object",
    "strftime",
    "printf",
    "date",
    "datetime",
    "julianday",
    "unixepoch",
    "instr",
    "ltrim",
    "rtrim",
    "replace",
    "substr",
    "hex",
    "quote",
    "char",
    "unicode",
    "iif",
    "typeof",
    "sqlite_version",
    "inet_aton",
    "inet_ntoa",
    "is_ipv4",
    "is_ipv6",
    "bin_to_uuid",
    "uuid_to_bin",
    "crc32",
}


@dataclass
class CheckResult:
    ok: bool
    error: str | None = None
    statement: exp.Expression | None = None
    unknown_tables: list[str] = field(default_factory=list)
    unknown_columns: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)


def _suggest(name: str, options: list[str]) -> str | None:
    matches = difflib.get_close_matches(name, options, n=1, cutoff=0.6)
    return matches[0] if matches else None


# SQLAlchemy and sqlglot disagree on some dialect names.
SQLGLOT_DIALECTS = {"postgresql": "postgres"}


def sqlglot_dialect(dialect: str) -> str:
    return SQLGLOT_DIALECTS.get(dialect, dialect)


def parse_one(sql: str, dialect: str = "postgres") -> CheckResult:
    try:
        statements = sqlglot.parse(sql, read=sqlglot_dialect(dialect))
    except sqlglot.errors.ParseError as exc:
        return CheckResult(ok=False, error=f"SQL does not parse: {exc}")
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return CheckResult(ok=False, error="exactly one statement is allowed per query")
    statement = statements[0]
    if not isinstance(statement, (exp.Select, exp.Union)):
        return CheckResult(ok=False, error="only read-only SELECT queries are allowed")
    return CheckResult(ok=True, statement=statement)


def _function_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return (node.name or "").lower()
    try:
        return node.sql_name().lower()
    except Exception:
        return ""


def check_read_only(statement: exp.Expression) -> str | None:
    if statement.args.get("into") is not None:
        return "SELECT INTO is not allowed; only read-only SELECT queries are allowed"
    for node in statement.walk():
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in FORBIDDEN_FUNCTIONS:
                return f"function '{name}' is not allowed"
            if (
                isinstance(node, exp.Anonymous)
                and name
                and name not in ALLOWED_ANONYMOUS_FUNCTIONS
            ):
                return (
                    f"function '{name}' is not allowed; unknown or user-defined "
                    "functions are blocked by the read-only gate"
                )
        if isinstance(node, exp.Lock):
            return (
                "locking clauses (FOR UPDATE, FOR SHARE, LOCK IN SHARE MODE) "
                "are not allowed; only read-only SELECT queries are allowed"
            )
        if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop,
                            exp.Alter, exp.Merge, exp.TruncateTable, exp.Grant)):
            return "only read-only SELECT queries are allowed"
        if isinstance(node, exp.Command) and not isinstance(node, exp.Select):
            return "raw commands are not allowed"
    return None


def _table_name(node: exp.Table) -> str:
    parts = [p.name for p in node.parts if p.name]
    return ".".join(parts) if parts else node.name


def find_unknown_names(
    statement: exp.Expression,
    catalog_tables: dict[str, list[str]],
) -> CheckResult:
    """Check every table and column against the catalog.

    ``catalog_tables`` maps qualified table names (schema.table or table) to
    their column lists. CTE names and derived tables are exempt.
    """
    cte_names = {ct.alias_or_name.lower() for ct in statement.find_all(exp.CTE)}
    table_keys = list(catalog_tables.keys())
    unqualified_map: dict[str, list[str]] = {}
    for key, columns in catalog_tables.items():
        unqualified_map.setdefault(key.split(".")[-1].lower(), []).extend(columns)

    referenced: list[str] = []
    unknown_tables: list[str] = []
    for table in statement.find_all(exp.Table):
        name = _table_name(table)
        if name.lower() in cte_names:
            continue
        if isinstance(table.parent, exp.Subquery):
            continue
        referenced.append(name)
        if name.lower() not in cte_names and name.lower() not in {
            k.lower() for k in table_keys
        } and name.lower() not in unqualified_map:
            unknown_tables.append(name)

    table_columns: list[list[str]] = []
    for name in referenced:
        lowered = name.lower()
        matched = catalog_tables.get(name)
        if matched is None:
            for key, columns in catalog_tables.items():
                if key.lower() == lowered:
                    matched = columns
                    break
        if matched is None:
            matched = unqualified_map.get(lowered, [])
        table_columns.append(matched)

    all_columns = [c for cols in table_columns for c in cols]
    derived: set[str] = set()
    for subquery in statement.find_all(exp.Subquery):
        alias = subquery.alias
        if alias:
            for select in subquery.find_all(exp.Select):
                for projection in select.expressions:
                    if isinstance(projection, exp.Alias):
                        derived.add(projection.alias.lower())
    for cte in statement.find_all(exp.CTE):
        for select in cte.find_all(exp.Select):
            for projection in select.expressions:
                if isinstance(projection, exp.Alias):
                    derived.add(projection.alias.lower())

    unknown_columns: list[str] = []
    for column in statement.find_all(exp.Column):
        col_name = column.name
        if not col_name or col_name == "*":
            continue
        if col_name.lower() in derived:
            continue
        table_ref = column.table
        candidates: list[str] = []
        if table_ref:
            lowered = table_ref.lower()
            for name, cols in zip(referenced, table_columns, strict=False):
                base = name.split(".")[-1].lower()
                if base == lowered or name.lower() == lowered:
                    candidates = cols
                    break
        else:
            candidates = all_columns
        if candidates and col_name not in candidates and col_name.lower() not in {
            c.lower() for c in candidates
        }:
            unknown_columns.append(col_name)

    if unknown_tables or unknown_columns:
        hints = []
        for name in unknown_tables:
            suggestion = _suggest(name.split(".")[-1], table_keys)
            hint = f"table '{name}' is not in the catalog"
            if suggestion:
                hint += f"; closest catalog table: '{suggestion}'"
            hints.append(hint)
        for name in unknown_columns:
            suggestion = _suggest(name, all_columns)
            hint = f"column '{name}' is not in the catalog"
            if suggestion:
                hint += f"; closest catalog column: '{suggestion}'"
            hints.append(hint)
        return CheckResult(
            ok=False,
            error="; ".join(hints),
            unknown_tables=unknown_tables,
            unknown_columns=unknown_columns,
        )
    return CheckResult(ok=True, tables=list(dict.fromkeys(referenced)))


def check_sql(sql: str, dialect: str, catalog_tables: dict[str, list[str]]) -> CheckResult:
    parsed = parse_one(sql, dialect)
    if not parsed.ok:
        return parsed
    assert parsed.statement is not None
    read_only_error = check_read_only(parsed.statement)
    if read_only_error:
        return CheckResult(ok=False, error=read_only_error)
    names = find_unknown_names(parsed.statement, catalog_tables)
    if not names.ok:
        return names
    return CheckResult(ok=True, statement=parsed.statement, tables=names.tables)
