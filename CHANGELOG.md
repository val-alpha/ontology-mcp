# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.2] - 2026-12-12

### Added

- MySQL and MariaDB source support. `SOURCE_DATABASE_URL` accepts a
  `mysql://` URL (normalized to the bundled PyMySQL driver, `mysql+pymysql://`),
  and a plain `mysql://` URL needs no extra install. Catalog ingest, sampling,
  join validation, and the grounding gate run against MySQL the same way they
  run against PostgreSQL and SQLite; backtick quoting and the connected
  database as default schema are handled. MySQL system schemas (`mysql`,
  `performance_schema`, `information_schema`, `sys`) are never cataloged.
- Live gate tests against a real MySQL-compatible server
  (`tests/test_mysql_live.py`, enabled by `MYSQL_TEST_URL`), covering the full
  build-plus-ask workflow and the SQL gate rejections listed below.
- `SQL_TIMEOUT_SECONDS` now also applies to MySQL sources, through the
  session variable `max_execution_time` (MySQL 8) or `max_statement_time`
  (MariaDB).

### Security

- The SQL gate now rejects MySQL's file, lock, and shell helpers with a named
  rejection: `LOAD_FILE`, `BENCHMARK`, `GET_LOCK` and its siblings, and
  `sys_exec` / `sys_eval` get their own message instead of the generic
  unknown-function one. Verified live on MariaDB and in CI against MySQL 8.0.
- Locking clauses are no longer executable through `run_sql`: `FOR UPDATE`,
  `FOR SHARE`, and `LOCK IN SHARE MODE` are rejected by the read-only gate,
  including inside subqueries. Before the fix, a security-audit probe executed
  them against a live MariaDB source, acquiring row locks through the
  read-only tool surface.
- `connect_database` now reports source-connection failures as a sanitized
  message instead of raising the raw driver error to the agent. Before the
  fix, a wrong password surfaced the driver text with the database user and
  host (`Access denied for user 'user'@'host'`). MySQL failure modes
  (`1045` auth, `2003` connect, `2006` gone-away) now project to the generic
  unreachable-database message, same as PostgreSQL.
- MySQL's output syntax fails closed: `SELECT ... INTO OUTFILE`, `INTO
  DUMPFILE`, and `LOAD DATA INFILE` do not parse as SELECT statements, so the
  gate refuses them before any execution. Verified live on MariaDB and in CI
  against MySQL 8.0.

## [0.1.1] - 2026-12-11

### Security

- The SQL gate now rejects unknown and user-defined functions. Verified
  end to end on a live PostgreSQL source: before the fix,
  `run_sql("SELECT pg_read_file('/etc/passwd')")` returned the file's
  contents when the source account had the privileges; now the gate refuses
  it (and `pg_ls_dir`, `current_setting`, and user-defined functions) with
  a named rejection. Standard SQL functions (SUM, COUNT, DATE_TRUNC, ...)
  are unaffected.
- `list_tables` no longer satisfies the grounding gate. Before the fix, one
  `list_tables` call let `run_sql` execute against any catalog table the
  agent never surfaced through `retrieve` or `describe_table`.
- Database driver errors are sanitized before they reach the agent:
  connection failures are projected as a generic unreachable-database
  message (the raw driver text carries the server's socket, host, and port),
  and all other messages have URLs and credential assignments stripped.

### Fixed

- A table surfaced through `describe_table`, `retrieve`, or `find_join_path`
  is now queryable in `run_sql` with or without its schema prefix. Before,
  an unqualified name was refused by the grounding gate even though the
  agent had followed the workflow.
- The automatic `LIMIT 100` row limit is now always applied. A `LIMIT`-like
  word inside a string literal used to suppress the wrapper, so the whole
  result set was fetched into memory before truncation.
- `connect_database` now reports value-sampling failures (for example a
  table the connecting role may not read) instead of ingesting silently
  without samples.

### Changed

- `run_sql` results show the exact wrapped SQL that executed (with the
  `LIMIT 100` subquery), not the pre-wrap text.

## [0.1.0] - 2026-12-11

### Added

- Deterministic ontology MCP server: 14 tools over two phases.
  - Build: `connect_database`, `list_tables`, `describe_table`,
    `propose_term`, `propose_column_attribute`, `propose_foreign_key`
    (join-validated against the source data),
    `propose_sql_attribute`, `certify`, `build_status`, `export_ontology`.
  - Ask: `retrieve` (lexical search with idf weighting, RRF merge,
    certified results first), `find_join_path` (BFS over validated join
    edges), `run_sql` (read-only gate: unknown names rejected with
    closest-name suggestions, session grounding), `check_answerable`
    (coverage report).
- Catalog ingest for PostgreSQL and SQLite sources: tables, columns,
  keys, declared foreign keys (stored as trusted join edges), value
  samples, and exact row counts for SQLite.
- Metadata store on PostgreSQL or SQLite, selected by
  `METADATA_DATABASE_URL`; schema bootstrapped on startup.
- Agent-facing documentation in the MCP surface itself: descriptions on
  all 14 tools and all 31 parameters, server instructions covering the
  build and ask workflows, and factual guidance embedded in tool results.
- Test suite: unit tests for the SQL gate, retrieval, and session
  grounding; SQLite integration tests for the ontology flow; a full
  end-to-end test over a dummy source database driving all 14 tools
  through the MCP call surface.
- CI on GitHub Actions: lint, tests on Python 3.12 and 3.13, and an
  em-dash documentation audit.

### Fixed

- `describe_table` now accepts the qualified names `list_tables` shows
  (`schema.table`); previously only bare names resolved.
- SQL gate maps the SQLAlchemy dialect name `postgresql` to the sqlglot
  name `postgres`; on PostgreSQL sources the gate previously crashed
  instead of returning a structured rejection. Found by running the
  server against a real PostgreSQL instance.

### Design notes

- No LLM and no API keys inside the server: the connected agent performs
  every judgment call with its own model.
- No embedding model: retrieval is lexical over names, descriptions, and
  synonyms; the schema leaves room for a local embedding layer later.
- Independently inspired by NVIDIA/auto-ontology (Apache-2.0); all code
  is original.

### Known limitations

- One source database per server process (`SOURCE_DATABASE_URL`).
- Retrieval is lexical only; no embeddings and no query-history analysis.
- Source ingest is verified for PostgreSQL and SQLite; other SQLAlchemy
  dialects are unverified.
- No import: `export_ontology` is one-way, so moving metadata stores means
  rebuilding.
- The server validates structure and data, never business meaning.

[Unreleased]: https://github.com/val-alpha/ontology-mcp/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/val-alpha/ontology-mcp/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/val-alpha/ontology-mcp/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/val-alpha/ontology-mcp/releases/tag/v0.1.0
