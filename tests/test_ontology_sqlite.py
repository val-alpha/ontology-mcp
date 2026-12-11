"""End-to-end ontology flow over a SQLite metadata store (no server needed)."""

from pathlib import Path

import pytest
from sqlalchemy import create_engine

from ontology_mcp import ontology
from ontology_mcp.config import Settings
from ontology_mcp.db import ensure_schema
from ontology_mcp.search import retrieve_hits


@pytest.fixture()
def engine(tmp_path: Path):
    url = f"sqlite:///{tmp_path}/ontology.db"
    eng = create_engine(url, connect_args={"check_same_thread": False})
    ensure_schema(eng)
    return eng


def _seed_catalog(engine) -> tuple[str, str, str, str, str]:
    """Two tables, four columns, one declared join, as ingest would store them."""
    from ontology_mcp.db import new_id

    conn_id = ontology.get_or_create_connection(engine, "app", "sqlite:///app.db", "sqlite")
    with engine.begin() as conn:
        from sqlalchemy import text

        invoice_id = new_id()
        customer_id = new_id()
        conn.execute(
            text("INSERT INTO catalog_table (id, connection_id, schema_name, name, row_estimate) "
                 "VALUES (:i, :c, 'sales', 'invoices', 1000), (:j, :c, 'sales', 'customers', 100)"),
            {"i": invoice_id, "j": customer_id, "c": conn_id},
        )
        col_invoice = new_id()
        col_customer = new_id()
        col_name = new_id()
        col_fk = new_id()
        conn.execute(
            text("INSERT INTO catalog_column (id, table_id, name, datatype, sample_values) VALUES "
                 "(:a, :t1, 'invoiceid', 'INTEGER', '1; 2; 3'), "
                 "(:b, :t2, 'customerid', 'INTEGER', '7; 8'), "
                 "(:e, :t2, 'customername', 'TEXT', 'Acme; Globex'), "
                 "(:f, :t1, 'customerid', 'INTEGER', '7; 8')"),
            {"a": col_invoice, "b": col_customer, "e": col_name, "f": col_fk,
             "t1": invoice_id, "t2": customer_id},
        )
    return conn_id, invoice_id, customer_id, col_fk, col_customer


def test_full_build_and_ask_flow(engine):
    conn_id, invoice_table, _, fk_column, to_column = _seed_catalog(engine)

    status = ontology.build_status(engine, conn_id)
    assert status["tables_total"] == 2
    assert status["tables_with_terms"] == 0

    term = ontology.propose_term(
        engine, "Invoice", "A billing document issued to a customer",
        ["bill", "factur"], [invoice_table],
    )
    assert term["ok"]

    attribute = ontology.propose_column_attribute(
        engine, term["term_id"], fk_column, "Customer this invoice belongs to"
    )
    assert attribute["ok"]

    fk = ontology.propose_foreign_key(
        engine, fk_column, to_column, "declared", True, 1.0
    )
    assert fk["ok"]

    sql_attr = ontology.propose_sql_attribute(
        engine, term["term_id"], "invoice_count",
        "SELECT COUNT(*) FROM sales.invoices", "Number of invoices",
    )
    assert sql_attr["ok"]

    certified = ontology.certify(engine, "term", term["term_id"])
    assert certified["ok"]

    status = ontology.build_status(engine, conn_id)
    assert status["tables_with_terms"] == 1
    assert status["terms"] == 1
    assert status["terms_certified"] == 1
    assert status["foreign_keys"] == 1
    assert status["sql_attributes"] == 1

    hits = ontology.all_hits(engine)
    ranked = retrieve_hits("factur", hits)
    assert ranked and ranked[0].name == "Invoice"

    path = ontology.join_path(engine, "sales.invoices", "sales.customers")
    assert path["ok"]

    exported = ontology.export_yaml(engine)
    assert "Invoice" in exported
    assert "invoice_count" in exported


def test_duplicate_term_refused(engine):
    _, invoice_table, _, _, _ = _seed_catalog(engine)
    first = ontology.propose_term(engine, "Invoice", "first", [], [invoice_table])
    assert first["ok"]
    second = ontology.propose_term(engine, "Invoice", "second", [], [invoice_table])
    assert not second["ok"]
    assert "already exists" in second["error"]


def test_inferred_fk_without_rows_refused(engine):
    _, _, _, fk_column, _ = _seed_catalog(engine)
    result = ontology.propose_foreign_key(
        engine, fk_column, fk_column, "inferred", False, 0.0
    )
    assert not result["ok"]
    assert "not stored" in result["error"]


def test_sqlite_url_accepted_by_settings(monkeypatch):
    monkeypatch.setenv("METADATA_DATABASE_URL", "sqlite:////tmp/ontology.db")
    settings = Settings.from_env()
    assert settings.metadata_database_url.startswith("sqlite:///")
