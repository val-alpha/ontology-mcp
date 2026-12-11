"""Tests for the catalog-gated SQL validation."""

import pytest

from ontology_mcp.validation import check_read_only, check_sql, parse_one

CATALOG = {
    "sales.invoicelines": ["invoicelineid", "invoiceid", "stockitemid", "extendedprice", "quantity"],
    "sales.invoices": ["invoiceid", "customerid", "invoicedate"],
    "sales.customers": ["customerid", "customername", "deliverycityid"],
}


def test_valid_query_passes():
    result = check_sql(
        "SELECT SUM(il.extendedprice) FROM sales.invoicelines il "
        "JOIN sales.invoices i ON il.invoiceid = i.invoiceid",
        "postgres",
        CATALOG,
    )
    assert result.ok
    assert set(result.tables) == {"sales.invoicelines", "sales.invoices"}


def test_unknown_column_rejected_with_suggestion():
    result = check_sql(
        "SELECT extended_price FROM sales.invoicelines", "postgres", CATALOG
    )
    assert not result.ok
    assert "extendedprice" in result.error
    assert "not in the catalog" in result.error


def test_unknown_table_rejected_with_suggestion():
    result = check_sql(
        "SELECT * FROM sales.invoiceline", "postgres", CATALOG
    )
    assert not result.ok
    assert "invoicelines" in result.error


def test_cte_names_are_exempt():
    result = check_sql(
        "WITH totals AS (SELECT SUM(extendedprice) AS t FROM sales.invoicelines) "
        "SELECT t FROM totals",
        "postgres",
        CATALOG,
    )
    assert result.ok


def test_derived_column_from_subquery_is_exempt():
    result = check_sql(
        "SELECT x.t FROM (SELECT SUM(extendedprice) AS t FROM sales.invoicelines) x",
        "postgres",
        CATALOG,
    )
    assert result.ok


def test_insert_rejected():
    result = check_sql(
        "INSERT INTO sales.invoices VALUES (1, 2, '2024-01-01')", "postgres", CATALOG
    )
    assert not result.ok
    assert "read-only" in result.error


def test_two_statements_rejected():
    result = check_sql(
        "SELECT 1; SELECT 2", "postgres", CATALOG
    )
    assert not result.ok
    assert "exactly one" in result.error


def test_forbidden_function_rejected():
    parsed = parse_one("SELECT pg_sleep(10)", "postgres")
    assert parsed.ok
    assert check_read_only(parsed.statement) is not None


def test_unqualified_column_checked_against_referenced_tables():
    result = check_sql(
        "SELECT customername FROM sales.invoices", "postgres", CATALOG
    )
    assert not result.ok
    assert "customername" in result.error


def test_sqlalchemy_postgresql_dialect_name_maps_to_sqlglot_postgres():
    result = check_sql("SELECT 1", "postgresql", {})
    assert result.ok


def test_unknown_dialect_falls_through_unmapped():
    with pytest.raises(ValueError, match="Unknown dialect"):
        check_sql("SELECT 1", "not-a-dialect", {})


def test_postgres_file_read_function_rejected():
    result = check_sql(
        "SELECT pg_read_file('/etc/passwd') AS line", "postgres", CATALOG
    )
    assert not result.ok
    assert "pg_read_file" in result.error


def test_postgres_setting_function_rejected():
    result = check_sql(
        "SELECT current_setting('data_directory')", "postgres", CATALOG
    )
    assert not result.ok
    assert "current_setting" in result.error


def test_user_defined_function_rejected():
    result = check_sql(
        "SELECT steal_secrets(customerid) FROM sales.customers", "postgres", CATALOG
    )
    assert not result.ok
    assert "steal_secrets" in result.error


def test_standard_functions_still_allowed():
    result = check_sql(
        "SELECT SUM(invoiceid), DATE_TRUNC('month', invoicedate) FROM sales.invoices",
        "postgres",
        CATALOG,
    )
    assert result.ok


def test_sqlite_strftime_allowed():
    result = check_sql(
        "SELECT STRFTIME('%Y', invoicedate) FROM sales.invoices", "sqlite", CATALOG
    )
    assert result.ok


def test_select_into_rejected_by_read_only_rule():
    result = check_sql(
        "SELECT customerid INTO steal FROM sales.customers", "postgres", CATALOG
    )
    assert not result.ok
    assert "read-only" in result.error or "INTO" in result.error


def test_locking_clauses_are_rejected():
    for sql in [
        "SELECT customerid FROM sales.customers FOR UPDATE",
        "SELECT customerid FROM sales.customers FOR SHARE",
        "SELECT customerid FROM sales.customers LIMIT 1 LOCK IN SHARE MODE",
        "SELECT * FROM (SELECT customerid FROM sales.customers FOR UPDATE) AS x",
    ]:
        result = check_sql(sql, "postgres", CATALOG)
        assert not result.ok, sql
        assert "lock" in result.error.lower(), sql
        result = check_sql(sql, "mysql", CATALOG)
        assert not result.ok, sql
        assert "lock" in result.error.lower(), sql
