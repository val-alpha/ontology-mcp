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
  parsed and checked (single read-only SELECT, no side-effect functions,
  table and column names gated against the catalog) before execution, and
  connections run with a statement timeout.
- The metadata store contains only the ontology (terms, attributes,
  validated joins, metric SQL) and the source catalog; it does not copy
  business data beyond small value samples shown in the ingest summary.
- Sample values from the source database are stored in the metadata store
  during `connect_database`. If your source contains PII, connect a
  read-only account limited to the tables you intend to expose, and place
  the metadata store accordingly.

## Known limitations (by design, for the MVP)

- Source connectors in this release target PostgreSQL and SQLite; other
  dialects may work through the SQLAlchemy inspector but are not verified.
- The server trusts the metadata store it starts with; protect the
  `METADATA_DATABASE_URL` accordingly. Anyone who can write to it can shape
  what the agent sees.
