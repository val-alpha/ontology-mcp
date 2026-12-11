"""End-to-end test: dummy source database, all 14 tools called like an agent.

Builds a small Wide World Importers-style SQLite database with seeded rows,
then drives the full ontology workflow through FastMCP's tool-call surface,
exactly as a connected agent would. Run with ``pytest -s`` to see the tool
transcript.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from ontology_mcp.config import get_settings
from ontology_mcp.server import create_server

DDL = """
CREATE TABLE stateprovinces (
    stateprovinceid INTEGER PRIMARY KEY,
    stateprovincename TEXT NOT NULL
);
CREATE TABLE customers (
    customerid INTEGER PRIMARY KEY,
    customername TEXT NOT NULL,
    stateprovinceid INTEGER NOT NULL
);
CREATE TABLE stockitems (
    stockitemid INTEGER PRIMARY KEY,
    stockitemname TEXT NOT NULL,
    unitprice REAL NOT NULL
);
CREATE TABLE invoices (
    invoiceid INTEGER PRIMARY KEY,
    customerid INTEGER NOT NULL REFERENCES customers(customerid),
    invoicedate TEXT NOT NULL
);
CREATE TABLE invoicelines (
    invoicelineid INTEGER PRIMARY KEY,
    invoiceid INTEGER NOT NULL REFERENCES invoices(invoiceid),
    stockitemid INTEGER NOT NULL REFERENCES stockitems(stockitemid),
    quantity INTEGER NOT NULL,
    extendedprice REAL NOT NULL
);
"""

ROWS = {
    "stateprovinces": [
        (1, "Pennsylvania"), (2, "California"), (3, "Washington"),
    ],
    "customers": [
        (7, "A Datum Corporation", 1), (8, "Tailspin Toys", 2),
        (9, "Wide World Importers", 3),
    ],
    "stockitems": [
        (50, "USB food flash drive - sushi roll", 32.0),
        (51, "USB food flash drive - ramen bowl", 32.0),
        (52, "Dinosaur plushie", 12.5),
    ],
    "invoices": [
        (100, 7, "2015-06-10"), (101, 8, "2015-06-21"), (102, 9, "2015-07-04"),
    ],
    "invoicelines": [
        (900, 100, 50, 15, 480.0), (901, 100, 52, 2, 25.0),
        (902, 101, 50, 3, 96.0), (903, 102, 51, 5, 160.0),
    ],
}


def build_dummy_source(path: Path) -> None:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(text(statement))
        names = {
            "stateprovinces": "stateprovinceid, stateprovincename",
            "customers": "customerid, customername, stateprovinceid",
            "stockitems": "stockitemid, stockitemname, unitprice",
            "invoices": "invoiceid, customerid, invoicedate",
            "invoicelines": "invoicelineid, invoiceid, stockitemid, quantity, extendedprice",
        }
        for table, values in ROWS.items():
            placeholders = ", ".join("?" for _ in values[0])
            conn.exec_driver_sql(
                f"INSERT INTO {table} ({names[table]}) VALUES ({placeholders})",
                values,
            )


@pytest.fixture()
def e2e(tmp_path: Path, monkeypatch):
    source_path = tmp_path / "source.db"
    build_dummy_source(source_path)
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{tmp_path}/ontology.db")
    monkeypatch.setenv("SOURCE_DATABASE_URL", f"sqlite:///{source_path}")
    get_settings.cache_clear()

    from ontology_mcp.db import ensure_schema, metadata_engine

    ensure_schema(metadata_engine())
    server = create_server()
    yield server
    get_settings.cache_clear()


def call(server, name: str, arguments: dict) -> str:
    result = asyncio.run(server.call_tool(name, arguments))
    assert not result.is_error, f"{name} failed: {result}"
    return result.content[0].text


def test_end_to_end_dummy_world(e2e, capsys):
    server = e2e

    def show(name: str, out: str) -> None:
        print(f"\n=== {name} ===\n{out}")

    # ---------------- build phase ----------------
    out = call(server, "connect_database", {"name": "demo"})
    show("connect_database", out)
    assert "Ingested 5 tables" in out

    out = call(server, "describe_table", {"table": "invoicelines"})
    show("describe_table", out)
    assert "FK ->" in out and "samples:" in out

    out = call(server, "describe_table", {"table": "main.invoicelines"})
    show("describe_table qualified (as shown by list_tables)", out)
    assert "main.invoicelines" in out and "FK ->" in out

    for term_name, desc, synonyms, tables in [
        ("State Province", ("A state where customers are located; revenue is often "
         "grouped by state province"), ["state", "region"], ["main.stateprovinces"]),
        ("Customer", ("An organization that buys our products; revenue is billed "
         "to customers"), ["buyer", "client"], ["main.customers"]),
        ("Stock Item", "A product we sell; stock items appear as lines on invoices",
         ["product", "item"], ["main.stockitems"]),
        ("Invoice", "A billing document issued to a customer", ["bill"], ["main.invoices"]),
        ("Invoice Line", ("A single billed item on an invoice; its extendedprice is "
         "the revenue contributed by the line"), ["line item", "sales line"],
         ["main.invoicelines"]),
    ]:
        out = call(server, "propose_term", {
            "name": term_name, "description": desc, "synonyms": synonyms, "tables": tables,
        })
        assert "stored" in out, out
    show("propose_term (x5)", "5 terms stored")

    out = call(server, "propose_column_attribute", {
        "term": "Invoice Line", "table": "main.invoicelines",
        "column": "extendedprice",
        "description": "Price times quantity for this line, before tax",
    })
    show("propose_column_attribute", out)
    assert "stored" in out

    for term, table, column, desc in [
        ("Stock Item", "main.stockitems", "stockitemname",
         "Human-readable product name, e.g. 'USB food flash drive - sushi roll'"),
        ("State Province", "main.stateprovinces", "stateprovincename",
         "US state name, e.g. 'Pennsylvania'"),
    ]:
        out = call(server, "propose_column_attribute", {
            "term": term, "table": table, "column": column, "description": desc,
        })
        assert "stored" in out, out

    out = call(server, "propose_foreign_key", {
        "table": "main.customers", "column": "stateprovinceid",
        "to_table": "main.stateprovinces", "to_column": "stateprovinceid",
        "method": "inferred",
    })
    show("propose_foreign_key (inferred, validated)", out)
    assert "Join stored (inferred)" in out and "rows matched" in out

    duplicate = call(server, "propose_foreign_key", {
        "table": "main.invoicelines", "column": "invoiceid",
        "to_table": "main.invoices", "to_column": "invoiceid",
        "method": "inferred",
    })
    show("propose_foreign_key (duplicate of declared)", duplicate)
    assert "already exists" in duplicate

    refused = call(server, "propose_foreign_key", {
        "table": "main.invoicelines", "column": "quantity",
        "to_table": "main.customers", "to_column": "customerid",
        "method": "inferred",
    })
    show("propose_foreign_key (refused)", refused)
    assert "Refused" in refused and "no rows" in refused

    out = call(server, "propose_sql_attribute", {
        "term": "Invoice Line", "name": "line_revenue",
        "sql": "SELECT SUM(extendedprice) FROM main.invoicelines",
        "description": "Revenue sums the extended price of invoice lines",
    })
    show("propose_sql_attribute", out)
    assert "stored" in out

    out = call(server, "build_status", {"name": "demo"})
    show("build_status", out)
    assert "5/5" in out

    out = call(server, "export_ontology", {})
    show("export_ontology (first lines)", out[:200])
    assert "Invoice Line" in out

    # ---------------- ask phase ----------------
    question = "What was revenue for the USB food flash drive in Pennsylvania in June 2015?"
    out = call(server, "check_answerable", {"question": question})
    show("check_answerable", out)
    assert "covered" in out

    out = call(server, "retrieve", {"query": "revenue USB food flash drive Pennsylvania"})
    show("retrieve", out)
    assert "Invoice Line" in out

    rejected_grounded = call(server, "run_sql", {"sql": (
        "SELECT * FROM main.invoices LIMIT 5"
    )})
    show("run_sql (table never surfaced)", rejected_grounded)
    assert "REJECTED" in rejected_grounded and "retrieve" in rejected_grounded

    out = call(server, "find_join_path", {
        "from_table": "main.invoicelines", "to_table": "main.stateprovinces",
    })
    show("find_join_path", out)
    assert "invoicelines -> invoices -> customers -> stateprovinces" in out

    out = call(server, "run_sql", {"sql": (
        "SELECT si.stockitemname, SUM(il.extendedprice) AS revenue "
        "FROM main.invoicelines il "
        "JOIN main.invoices i ON il.invoiceid = i.invoiceid "
        "JOIN main.customers c ON i.customerid = c.customerid "
        "JOIN main.stateprovinces sp ON c.stateprovinceid = sp.stateprovinceid "
        "JOIN main.stockitems si ON il.stockitemid = si.stockitemid "
        "WHERE sp.stateprovincename = 'Pennsylvania' "
        "GROUP BY si.stockitemname LIMIT 10"
    )})
    show("run_sql (valid)", out)
    assert "480.0" in out  # 15 units x 32.0, the June Pennsylvania line

    rejected_name = call(server, "run_sql", {"sql": (
        "SELECT extendprice FROM main.invoicelines LIMIT 5"
    )})
    show("run_sql (unknown column)", rejected_name)
    assert "REJECTED" in rejected_name and "extendedprice" in rejected_name

    out = call(server, "list_tables", {"name": "demo"})
    show("list_tables", out)
    for table in ("main.invoices", "main.invoicelines", "main.customers"):
        assert table in out


def test_list_tables_does_not_ground_tables(e2e):
    server = e2e
    from ontology_mcp import session as session_mod

    session_mod._shown.clear()
    call(server, "connect_database", {"name": "demo"})
    call(server, "list_tables", {})
    result = asyncio.run(server.call_tool(
        "run_sql", {"sql": "SELECT stateprovincename FROM main.stateprovinces"}
    ))
    text_out = result.content[0].text
    assert text_out.startswith("REJECTED"), (
        "list_tables must not satisfy the grounding gate; the agent must "
        "describe_table or retrieve first"
    )
    call(server, "describe_table", {"table": "stateprovinces"})
    assert call(server, "run_sql", {
        "sql": "SELECT stateprovincename FROM main.stateprovinces"
    }).startswith("Columns:")


def test_limit_wrapper_always_applied(e2e):
    server = e2e
    call(server, "connect_database", {"name": "demo"})
    call(server, "describe_table", {"table": "invoicelines"})
    out = call(server, "run_sql", {
        "sql": "SELECT extendedprice FROM main.invoicelines "
               "WHERE extendedprice > 0 AND 'please limit 5 rows' = 'please limit 5 rows' "
               "ORDER BY extendedprice",
    })
    assert "SELECT * FROM (" in out, "the LIMIT 100 wrapper must always wrap"


def test_connect_database_reports_sampling_failures(e2e, monkeypatch):
    server = e2e
    from ontology_mcp import source as source_mod

    real = source_mod.sample_table_values

    def failing(engine, dialect, schema_name, name):
        if name == "customers":
            return {}, "PermissionError: permission denied for table customers"
        return real(engine, dialect, schema_name, name)

    monkeypatch.setattr(source_mod, "sample_table_values", failing)
    out = call(server, "connect_database", {"name": "demo"})
    assert "sampling failed" in out.lower()
    assert "customers" in out


def test_unqualified_run_sql_after_describe_table(e2e):
    server = e2e
    call(server, "connect_database", {"name": "demo"})
    call(server, "describe_table", {"table": "invoicelines"})
    out = call(server, "run_sql", {
        "sql": "SELECT extendedprice FROM invoicelines WHERE invoicelineid = 900"
    })
    assert out.startswith("Columns:"), (
        "a table shown by describe_table must ground both its qualified and "
        "bare name, so unqualified SQL works"
    )
