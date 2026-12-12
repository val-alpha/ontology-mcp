"""Live MySQL gate and workflow tests.

These run only when MYSQL_TEST_URL points at a disposable MySQL or MariaDB
database, e.g.::

    MYSQL_TEST_URL="mysql://user:pass@127.0.0.1:3306/ontology_test" python -m pytest tests/test_mysql_live.py -v

The test creates its own tables and drops them afterwards; never point it at
a database you care about.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from ontology_mcp.config import get_settings
from ontology_mcp.server import create_server
from ontology_mcp.source import pymysql_url

MYSQL_URL = os.environ.get("MYSQL_TEST_URL", "")


def _engine(url: str):
    return create_engine(pymysql_url(url))

pytestmark = pytest.mark.skipif(
    not MYSQL_URL,
    reason="MYSQL_TEST_URL is not set; live MySQL tests skipped",
)

DDL = """
CREATE TABLE IF NOT EXISTS stateprovinces (
    stateprovinceid INTEGER PRIMARY KEY,
    stateprovincename VARCHAR(200) NOT NULL
);
CREATE TABLE IF NOT EXISTS customers (
    customerid INTEGER PRIMARY KEY,
    customername VARCHAR(400) NOT NULL,
    stateprovinceid INTEGER NOT NULL,
    FOREIGN KEY (stateprovinceid) REFERENCES stateprovinces(stateprovinceid)
);
CREATE TABLE IF NOT EXISTS invoices (
    invoiceid INTEGER PRIMARY KEY,
    customerid INTEGER NOT NULL,
    invoicedate DATE NOT NULL,
    FOREIGN KEY (customerid) REFERENCES customers(customerid)
);
"""

ROWS = {
    "stateprovinces": ["stateprovinceid, stateprovincename", [
        (1, "Pennsylvania"), (2, "California"), (3, "Washington"),
    ]],
    "customers": ["customerid, customername, stateprovinceid", [
        (7, "A Datum Corporation", 1), (8, "Tailspin Toys", 2),
        (9, "Wide World Importers", 3),
    ]],
    "invoices": ["invoiceid, customerid, invoicedate", [
        (100, 7, "2015-06-10"), (101, 8, "2015-06-21"), (102, 9, "2015-07-04"),
    ]],
}

TABLES = ["invoices", "customers", "stateprovinces"]


def reset_source() -> None:
    engine = _engine(MYSQL_URL)
    with engine.begin() as conn:
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(text(statement))
        for table, (columns, values) in ROWS.items():
            conn.execute(text(f"DELETE FROM {table}"))
            placeholders = ", ".join("%s" for _ in values[0])
            conn.exec_driver_sql(
                f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                values,
            )


@pytest.fixture()
def live(tmp_path: Path, monkeypatch):
    reset_source()
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{tmp_path}/ontology.db")
    monkeypatch.setenv("SOURCE_DATABASE_URL", MYSQL_URL)
    get_settings.cache_clear()

    from ontology_mcp.db import ensure_schema, metadata_engine

    ensure_schema(metadata_engine())
    server = create_server()
    yield server
    engine = _engine(MYSQL_URL)
    with engine.begin() as conn:
        for table in TABLES:
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
    get_settings.cache_clear()


def call(server, name: str, arguments: dict) -> str:
    result = asyncio.run(server.call_tool(name, arguments))
    assert not result.is_error, f"{name} failed: {result}"
    return result.content[0].text


def rejected(server, sql: str) -> str:
    out = call(server, "run_sql", {"sql": sql})
    assert out.startswith("REJECTED"), f"expected REJECTED, got: {out}"
    return out


def test_full_workflow_and_gates(live):
    server = live

    out = call(server, "connect_database", {"name": "mysql-demo"})
    assert out.startswith("Ingested"), out
    assert "'mysql-demo'" in out, out

    out = call(server, "list_tables", {})
    assert "stateprovinces.customers" in out or "customers" in out, out

    out = call(server, "describe_table", {"table": "customers"})
    assert "FK ->" in out and "samples:" in out, out

    out = call(server, "propose_term", {
        "name": "Customer",
        "description": "An organization that buys our products",
        "synonyms": ["buyer", "client"],
        "tables": ["customers"],
    })
    assert "stored" in out, out

    out = call(server, "propose_foreign_key", {
        "table": "invoices", "column": "customerid",
        "to_table": "customers", "to_column": "customerid",
        "method": "declared",
    })
    assert "already exists" in out.lower() or "join stored" in out.lower(), out

    out = call(server, "propose_foreign_key", {
        "table": "stateprovinces", "column": "stateprovinceid",
        "to_table": "customers", "to_column": "stateprovinceid",
        "method": "inferred",
    })
    assert "join stored" in out.lower() and "evidence" in out.lower(), out

    out = call(server, "retrieve", {"query": "Which customers have invoices?"})
    assert out, out

    out = call(server, "run_sql", {
        "sql": "SELECT c.customername FROM ontology_test.customers c "
               "WHERE c.stateprovinceid = 1",
    })
    assert "A Datum Corporation" in out, out

    out = call(server, "run_sql", {
        "sql": "SELECT customername FROM customers WHERE customerid = 7",
    })
    assert "A Datum Corporation" in out, out

    assert "sleep" in rejected(server, "SELECT SLEEP(5)").lower()
    assert "load_file" in rejected(
        server, "SELECT LOAD_FILE('/etc/passwd')"
    ).lower()
    assert "benchmark" in rejected(
        server, "SELECT BENCHMARK(100000000, MD5('x'))"
    ).lower()
    assert "lock" in rejected(
        server, "SELECT customername FROM customers FOR UPDATE"
    ).lower()
    assert "lock" in rejected(
        server, "SELECT customername FROM customers LIMIT 1 LOCK IN SHARE MODE"
    ).lower()
    assert "parse" in rejected(
        server,
        "SELECT customername FROM customers INTO OUTFILE '/tmp/steal'",
    ).lower()
    assert "parse" in rejected(
        server,
        "SELECT customername FROM customers INTO DUMPFILE '/tmp/steal'",
    ).lower()
    rejected(server, "LOAD DATA INFILE '/tmp/x' INTO TABLE customers")
    assert "not in the catalog" in rejected(
        server, "SELECT user FROM mysql.user"
    )


def test_timeout_session_var_applied(live):
    from ontology_mcp import server as server_mod

    ref = server_mod._require_source()
    with ref.engine.connect() as conn:
        try:
            value = float(conn.execute(text("SELECT @@max_execution_time")).scalar())
        except Exception:
            value = float(conn.execute(text("SELECT @@max_statement_time")).scalar())
    assert value > 0
