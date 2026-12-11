"""Read-only gate behavior for MySQL sources.

sqlglot parses MySQL's risky helpers (SLEEP, LOAD_FILE, BENCHMARK, locks) as
anonymous functions, and the MySQL-only output syntax (INTO OUTFILE, INTO
DUMPFILE, LOAD DATA) does not parse as a SELECT at all. Both routes must end
in a rejection with a useful message.
"""

from __future__ import annotations

from ontology_mcp.validation import check_sql

CATALOG = {"ontology_test.customers": ["customerid", "customername", "stateprovinceid"]}


def rejected(sql: str) -> str:
    result = check_sql(sql, "mysql", CATALOG)
    assert not result.ok, f"expected rejection, got ok for: {sql}"
    return result.error or ""


def allowed(sql: str) -> None:
    result = check_sql(sql, "mysql", CATALOG)
    assert result.ok, f"expected ok, got: {result.error}"


def test_rejects_sleep():
    assert "sleep" in rejected("SELECT SLEEP(5)").lower()


def test_rejects_load_file():
    assert "load_file" in rejected("SELECT LOAD_FILE('/etc/passwd')").lower()


def test_rejects_benchmark():
    assert "benchmark" in rejected("SELECT BENCHMARK(100000000, MD5('x'))").lower()


def test_rejects_get_lock():
    assert "get_lock" in rejected("SELECT GET_LOCK('key', 10)").lower()


def test_rejects_sys_exec():
    assert "sys_exec" in rejected("SELECT sys_exec('id')").lower()


def test_rejects_into_outfile():
    assert "parse" in rejected(
        "SELECT customername FROM ontology_test.customers INTO OUTFILE '/tmp/x'"
    ).lower()


def test_rejects_into_dumpfile():
    assert "parse" in rejected(
        "SELECT customername FROM ontology_test.customers INTO DUMPFILE '/tmp/x'"
    ).lower()


def test_rejects_load_data_infile():
    assert "parse" in rejected(
        "LOAD DATA INFILE '/tmp/x' INTO TABLE ontology_test.customers"
    ).lower()


def test_rejects_select_into_variable():
    rejected("SELECT customername INTO @out FROM ontology_test.customers")


def test_allows_plain_select():
    allowed("SELECT customername FROM ontology_test.customers")


def test_allows_mysql_scalar_functions():
    allowed("SELECT GROUP_CONCAT(customername) FROM ontology_test.customers")
    allowed("SELECT SUBSTRING_INDEX(customername, ' ', 1) FROM ontology_test.customers")
    allowed("SELECT FIND_IN_SET('x', customername) FROM ontology_test.customers")
    allowed("SELECT CONCAT(customername, '!') FROM ontology_test.customers")
    allowed("SELECT NOW(), CURDATE(), IFNULL(stateprovinceid, 0) FROM ontology_test.customers")
    allowed("SELECT DATE_FORMAT(NOW(), '%Y') FROM ontology_test.customers")
    allowed("SELECT JSON_EXTRACT('{\"a\": 1}', '$.a')")


def test_allows_mysql_anonymous_helpers():
    allowed("SELECT INET_ATON('1.2.3.4')")
    allowed("SELECT INET_NTOA(16909060)")
    allowed("SELECT IS_IPV4('1.2.3.4')")
    allowed("SELECT CRC32('abc')")
    allowed("SELECT BIN_TO_UUID(UUID_TO_BIN(UUID()))")


def test_rejects_unknown_table():
    error = rejected("SELECT name FROM mysql.user")
    assert "not in the catalog" in error


def test_rejects_write_statement():
    rejected("DELETE FROM ontology_test.customers")
    rejected("UPDATE ontology_test.customers SET customername = 'x'")
    rejected("DROP TABLE ontology_test.customers")
