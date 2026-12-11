# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/val-alpha/ontology-mcp/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/val-alpha/ontology-mcp/releases/tag/v0.1.0
