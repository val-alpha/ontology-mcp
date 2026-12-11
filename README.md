# ontology-mcp

An MCP server that builds and serves a business ontology over your SQL
databases: terms, validated joins, and catalog-gated text-to-SQL tools for
any AI agent.

No API keys, no LLM inside; your connected agent is the brain.

## How it works

The server is a deterministic ontology engine. Every judgment call that
would normally need a language model (naming business terms, describing
columns, proposing joins, writing metric SQL) is made by the AI agent
connected over MCP, using its own model. The server stores, validates, and
serves:

- **Build phase** (once per database): the agent ingests the catalog, then
  proposes terms, column attributes, foreign keys, and metric SQL. The
  server validates every proposal against the real data before storing it.
- **Ask phase** (every question): the agent calls `retrieve` to find terms,
  attributes, and join paths, then `run_sql`, which rejects queries naming
  tables or columns the catalog does not have (with closest-name
  suggestions) and only executes read-only queries.

## Requirements

- Python 3.12+
- A metadata store: PostgreSQL, or a local SQLite file (created automatically)
- At least one source database to analyze (PostgreSQL in this MVP)

## Configuration

Three environment variables, nothing else:

| Variable | Purpose | Example |
|---|---|---|
| `METADATA_DATABASE_URL` | Where the ontology lives: a PostgreSQL URL or a SQLite file URL | `postgresql://user:pass@localhost:5432/ontology` or `sqlite:////var/lib/ontology-mcp/ontology.db` |
| `SOURCE_DATABASE_URL` | Optional default source database to analyze | `postgresql://user:pass@localhost:5432/appdb` |
| `SQL_TIMEOUT_SECONDS` | Execution timeout for `run_sql` (default 30) | `30` |

With SQLite, no metadata server is needed at all: the file is created on
first start. Choose PostgreSQL when you plan to share one ontology across
several agent processes or to add vector search later; the schema and tool
surface are identical.

## Running

```bash
uv sync
uv run ontology-mcp
```

Or with pip:

```bash
pip install -e .
python -m ontology_mcp
```

Connect any MCP client (Cursor, Claude Desktop, your own agent harness) to
the resulting stdio server.

## MCP tools

Build phase:

- `connect_database`: ingest tables, columns, keys, and value samples
- `list_tables`: catalog overview with per-table term coverage
- `describe_table`: columns, types, keys, samples, related terms
- `propose_term`: name a business concept and map it to a table
- `propose_column_attribute`: describe a column under a term
- `propose_foreign_key`: propose a join; validated by running it
- `propose_sql_attribute`: store reviewed metric SQL under a term
- `certify`: mark reviewed elements as certified
- `build_status`: build progress across the catalog
- `export_ontology`: dump the ontology as YAML

Ask phase:

- `retrieve`: search terms, attributes, and metrics (certified first)
- `find_join_path`: shortest join path between two tables
- `run_sql`: catalog-gated, read-only SQL execution
- `check_answerable`: how much of a question the ontology covers

## Design

- **Deterministic server**: retrieval is PostgreSQL full-text search over
  names, descriptions, and synonyms, merged with substring search by
  reciprocal rank fusion. No embedding model, no API key; synonyms close
  most of the gap, and an optional local embedding layer can be added later
  without changing the tool surface.
- **Validated inference**: a proposed join is only stored after the server
  runs it and confirms it returns rows.
- **Gated execution**: `run_sql` parses the query, checks every table and
  column name against the catalog (rejecting unknown names with
  suggestions), verifies tables were surfaced by `retrieve` in this
  session, and enforces read-only, timeout-bounded execution.
- **Guidance in results**: tool responses carry factual, situation-specific
  hints (empty-result suggestions, closest-name corrections, build
  progress) so the agent learns the workflow without a system prompt.

## Acknowledgements

This project is an independent, lightweight reimplementation inspired by
[NVIDIA/auto-ontology](https://github.com/NVIDIA/auto-ontology)
(Apache-2.0). The core ideas it borrows: a physical catalog separated from
a semantic layer, joins validated against the data before being trusted,
catalog-gated SQL execution, and certified definitions ranked first in
retrieval. All code here is original; no source was copied.

## License

Apache-2.0
