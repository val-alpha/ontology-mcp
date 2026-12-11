"""Unit tests for database error redaction (error projection boundary)."""

from __future__ import annotations

from ontology_mcp.source import execution_error_message, redact_db_error


def test_url_with_credentials_is_redacted():
    message = (
        "connection to server failed for "
        "postgresql://admin:s3cret@db.internal:5432/app"
    )
    redacted = redact_db_error(message)
    assert "s3cret" not in redacted
    assert "db.internal" not in redacted
    assert "[redacted-url]" in redacted


def test_key_value_credentials_are_redacted():
    redacted = redact_db_error("connection failed with password=hunter2 and user=bob")
    assert "hunter2" not in redacted
    assert "password=[redacted]" in redacted


def test_useful_error_text_is_kept():
    redacted = redact_db_error("column 'profit' does not exist on table 'invoices'")
    assert "column 'profit' does not exist" in redacted


def test_connection_failure_becomes_generic_message():
    message = (
        "(psycopg.OperationalError) connection is bad: connection to server "
        'on socket "/var/run/postgresql/.s.PGSQL.5432" failed: Connection refused'
    )
    text = execution_error_message(Exception(message))
    assert "socket" not in text
    assert "5432" not in text
    assert "unreachable" in text


def test_statement_timeout_stays_useful():
    text = execution_error_message(
        Exception("canceling statement due to statement timeout")
    )
    assert "statement timeout" in text


def test_sqlite_missing_table_error_stays_useful():
    text = execution_error_message(Exception("no such table: customers"))
    assert "no such table: customers" in text


def test_sample_table_values_reports_read_failure():
    from sqlalchemy import create_engine

    from ontology_mcp.source import sample_table_values

    engine = create_engine("sqlite://")
    values, error = sample_table_values(engine, "sqlite", "main", "does_not_exist")
    assert values == {}
    assert error is not None
    assert "does_not_exist" in error


def test_mysql_connection_failure_becomes_generic_message():
    message = (
        "(pymysql.err.OperationalError) (2003, \"Can't connect to MySQL "
        "server on '127.0.0.1:13399'\")"
    )
    projected = execution_error_message(Exception(message))
    assert "unreachable" in projected
    assert "127.0.0.1" not in projected
    assert "13399" not in projected


def test_mysql_auth_failure_becomes_generic_message():
    message = (
        "(pymysql.err.OperationalError) (1045, \"Access denied for user "
        "'ontology_agent'@'127.0.0.1' (using password: YES)\")"
    )
    projected = execution_error_message(Exception(message))
    assert "unreachable" in projected
    assert "ontology_agent" not in projected
    assert "127.0.0.1" not in projected


def test_mysql_gone_away_becomes_generic_message():
    message = '(pymysql.err.OperationalError) (2006, "MySQL server has gone away")'
    projected = execution_error_message(Exception(message))
    assert "unreachable" in projected
    assert "MySQL server has gone away" not in projected
