"""Unit tests for MySQL source plumbing that need no running server."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from ontology_mcp.config import get_settings
from ontology_mcp.server import _source_for, _sources
from ontology_mcp.source import pymysql_url, qualified_sql_name, quote_ident


def test_pymysql_url_normalizes_plain_mysql_scheme():
    assert pymysql_url("mysql://user:pw@localhost:3306/appdb") == (
        "mysql+pymysql://user:pw@localhost:3306/appdb"
    )
    assert pymysql_url("mysql+pymysql://user:pw@localhost/db") == (
        "mysql+pymysql://user:pw@localhost/db"
    )
    assert pymysql_url("postgresql://user:pw@localhost/db") == (
        "postgresql://user:pw@localhost/db"
    )


@pytest.fixture(autouse=True)
def _settings(tmp_path, monkeypatch):
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{tmp_path}/settings.db")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_mysql_url_normalized_to_pymysql_driver():
    ref = _source_for("mysql://user:pw@localhost:3306/appdb")
    assert ref.dialect == "mysql"
    assert ref.engine.url.drivername == "mysql+pymysql"
    assert ref.engine.url.database == "appdb"


def test_mysql_explicit_pymysql_url_kept():
    ref = _source_for("mysql+pymysql://user:pw@localhost:3306/appdb")
    assert ref.engine.url.drivername == "mysql+pymysql"


def test_source_cache_reuses_engine():
    first = _source_for("mysql://cache-test@localhost/db1")
    second = _source_for("mysql://cache-test@localhost/db1")
    assert first.engine is second.engine
    assert "mysql://cache-test@localhost/db1" in _sources


def test_quote_ident_mysql_backticks():
    assert quote_ident("mysql", "customers") == "`customers`"
    assert quote_ident("mysql", "we`ird") == "`we``ird`"


def test_qualified_name_mysql():
    assert (
        qualified_sql_name("mysql", "appdb", "customers")
        == "`appdb`.`customers`"
    )
    assert qualified_sql_name("mysql", None, "customers") == "`customers`"


def test_inspector_tables_sqlite_keeps_main_label(tmp_path):
    from ontology_mcp.source import _inspector_tables

    path = tmp_path / "s.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE things (id INTEGER PRIMARY KEY, n TEXT)")
    tables = _inspector_tables(engine, "sqlite")
    assert tables == [("main", "things", 0)]


def test_connect_database_sanitizes_source_connection_failure(tmp_path, monkeypatch):
    import asyncio

    from ontology_mcp.db import ensure_schema, metadata_engine
    from ontology_mcp.server import create_server

    monkeypatch.setenv(
        "SOURCE_DATABASE_URL", "mysql+pymysql://u:p@127.0.0.1:1/nodb"
    )
    get_settings.cache_clear()
    ensure_schema(metadata_engine())
    server = create_server()
    result = asyncio.run(server.call_tool("connect_database", {"name": "x"}))
    assert not result.is_error, result
    text = result.content[0].text
    assert "unreachable" in text
    assert "127.0.0.1" not in text
