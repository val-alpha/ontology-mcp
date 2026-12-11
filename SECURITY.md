# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes |

## Reporting a vulnerability

Do not report security vulnerabilities through public GitHub issues.

Use GitHub's private vulnerability reporting on this repository
(Security tab, "Report a vulnerability"), or contact the maintainers
directly if you cannot use it. Include: what is affected, how to reproduce,
and the impact. You will get an acknowledgment within 7 days and a status
update at least every 14 days until the issue is resolved.

## Scope and design posture

- The server holds **no API keys and no credentials beyond the two database
  URLs** in its environment (`METADATA_DATABASE_URL`,
  `SOURCE_DATABASE_URL`). Nothing is stored in code or configuration files.
- Access to the source database is **read-only by design**: queries are
  parsed and checked (single read-only SELECT, no `SELECT INTO`, only
  standard SQL functions; unknown and user-defined functions are rejected
  because they include PostgreSQL's file and system functions, table and
  column names gated against the catalog) before execution, and
  connections run with a statement timeout and a forced row limit.
- The SQL gate names MySQL's file, lock, and shell helpers as forbidden
  functions (`LOAD_FILE`, `BENCHMARK`, `GET_LOCK` and its siblings,
  `sys_exec`, `sys_eval`), rejects locking clauses (`FOR UPDATE`, `FOR
  SHARE`, `LOCK IN SHARE MODE`) so the read-only surface cannot acquire row
  locks, and MySQL's output syntax (`INTO OUTFILE`, `INTO DUMPFILE`,
  `LOAD DATA INFILE`) fails closed because it does not parse as a SELECT.
- Driver errors are **sanitized before they reach the agent**: connection
  and authentication failures (including MySQL's `1045`/`2003`/`2006`)
  are projected as a generic unreachable-database message (the raw
  text carries the server's socket, host, and port), and all other messages
  have URLs and credential assignments stripped.
- The metadata store contains only the ontology (terms, attributes,
  validated joins, metric SQL) and the source catalog; it does not copy
  business data beyond small value samples shown in the ingest summary.
- Sample values from the source database are stored in the metadata store
  during `connect_database`. If the connecting role may not read a table,
  the sampling failure is reported in the `connect_database` result instead
  of being swallowed. If your source contains PII, connect a read-only
  account limited to the tables you intend to expose, and place the
  metadata store accordingly.

## Known limitations (by design, for the MVP)

- Source connectors in this release target PostgreSQL, MySQL, and SQLite;
  other dialects may work through the SQLAlchemy inspector but are not
  verified. MySQL behavior is verified in CI against a real MySQL 8.0
  service, and live against MariaDB. On MySQL, `SQL_TIMEOUT_SECONDS` maps to
  `max_execution_time` (MySQL 8) or `max_statement_time` (MariaDB); on a
  server that accepts neither, the connection works but runs without a
  server-side cap.
- The server trusts the metadata store it starts with; protect the
  `METADATA_DATABASE_URL` accordingly. Anyone who can write to it can shape
  what the agent sees.
