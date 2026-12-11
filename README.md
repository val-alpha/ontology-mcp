# ontology-mcp

[![CI](https://github.com/val-alpha/ontology-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/val-alpha/ontology-mcp/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

An MCP server that builds and serves a business ontology over your SQL
databases: terms, validated joins, and catalog-gated text-to-SQL tools for
any AI agent.

No API keys, no LLM inside; your connected agent is the brain.

Maintained by **Val Labs**. We work at scientist scale: every result is held
to technical, academic, and enterprise grade, verified by real execution
(tests, lint, runnable transcripts), never by claim, and reported with its
evidence. Documentation follows the same discipline: clean prose, no
unverified claims.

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
- At least one source database to analyze (PostgreSQL, MySQL, or SQLite; all
  three are verified by the end-to-end tests)

## Configuration

Three environment variables, nothing else:

| Variable | Purpose | Example |
|---|---|---|
| `METADATA_DATABASE_URL` | Where the ontology lives: a PostgreSQL URL or a SQLite file URL | `postgresql://user:pass@localhost:5432/ontology` or `sqlite:////var/lib/ontology-mcp/ontology.db` |
| `SOURCE_DATABASE_URL` | Optional default source database to analyze | `postgresql://user:pass@localhost:5432/appdb`, `mysql://user:pass@localhost:3306/appdb`, or `sqlite:////path/app.db` |
| `SQL_TIMEOUT_SECONDS` | Execution timeout for `run_sql` (default 30) | `30` |

With SQLite, no metadata server is needed at all: the file is created on
first start. Choose PostgreSQL when you plan to share one ontology across
several agent processes or to add vector search later; the schema and tool
surface are identical.

For MySQL and MariaDB sources, a plain `mysql://` URL is normalized to the
bundled PyMySQL driver (`mysql+pymysql://`), so no extra install is needed.
`SQL_TIMEOUT_SECONDS` is applied on MySQL through the session variable
`max_execution_time` (MySQL 8) or `max_statement_time` (MariaDB), whichever
the server accepts.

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

## Agent skills

The repository ships agent-facing skills that teach a connected agent the
workflows above, the same way the tools' descriptions do, in more depth.
Each skill is a folder with a `SKILL.md` (frontmatter: name, description,
license, metadata) and reference files a harness can load on demand:

- [`skills/ontology-mcp-setup`](skills/ontology-mcp-setup/SKILL.md):
  install, configure, connect an MCP client, and troubleshoot startup.
- [`skills/ontology-mcp-build`](skills/ontology-mcp-build/SKILL.md): build
  terms, validated joins, metric SQL, and certification, with the full
  validation rules in its references.
- [`skills/ontology-mcp-ask`](skills/ontology-mcp-ask/SKILL.md): answer
  questions through `check_answerable`, `retrieve`, `find_join_path`, and
  the gated `run_sql`, with every rejection explained.

Point your agent harness at these folders (or copy them into its skill
directory) and it will know the build and ask workflows without a custom
system prompt.

### Install in Claude Code

The repository root is a Claude Code plugin marketplace. In Claude Code:

```
/plugin marketplace add val-alpha/ontology-mcp
/plugin install ontology-mcp@ontology-mcp
```

The three skills load as `/ontology-mcp:ontology-mcp-setup`,
`/ontology-mcp:ontology-mcp-build`, and `/ontology-mcp:ontology-mcp-ask`,
and Claude can also invoke them on its own when a task matches. To test
locally before installing: `claude plugin validate .`, then
`claude plugin marketplace add .`.

### Install in Vibe Code (CLI, VS Code extension, Desktop)

Vibe reads the same Agent Skills format. Two ways:

- **As a plugin** (skills appear as slash commands): clone the repository,
  then link or copy it into the plugins directory and run `/reload-plugins`:

  ```bash
  git clone https://github.com/val-alpha/ontology-mcp.git
  ln -s "$(pwd)/ontology-mcp" ~/.vibe/plugins/ontology-mcp
  ```

- **As plain skills**: point `skill_paths` at the clone's `skills/` folder
  in `~/.vibe/config.toml`:

  ```toml
  skill_paths = ["/path/to/ontology-mcp/skills"]
  ```

  or copy the three skill folders into `~/.vibe/skills/`.

For other agent harnesses, copy the skill folders into whatever directory
the harness scans for `SKILL.md` files, or reference them from a system
prompt; the format follows the open Agent Skills standard.

### Verify the skills with a real agent

`scripts/test_agent_skills.py` drives the tools with a tool-calling LLM
that sees nothing but the skills: no workflow instructions in the prompt.
It fails if the agent does not follow the build and ask sequences on its
own. Run it from a machine with outbound network access; the API key
comes from the environment only:

```bash
export AGENT_API_KEY=...   # OpenAI-compatible endpoint, Mistral by default
python scripts/test_agent_skills.py
```

The harness uses a disposable demo database by default; pass `--real-db`
to test against `SOURCE_DATABASE_URL` instead.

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

## Limitations

The short list; the full reasoning is in
[Deliberate limitations](docs/architecture.md#deliberate-limitations) and
[Known limitations](SECURITY.md#known-limitations-by-design-for-the-mvp):

- One source database per server process (`SOURCE_DATABASE_URL`).
- Retrieval is lexical only: a question worded with none of a term's
  registered words or synonyms may miss. No embeddings in this version.
- Source ingest is verified for PostgreSQL, MySQL, and SQLite; other
  SQLAlchemy dialects may work through the inspector but are unverified.
- On MySQL, other databases on the same server (schemas) are cataloged when
  the connecting account can list them; system schemas (`mysql`,
  `performance_schema`, `information_schema`, `sys`) are always skipped.
- The server validates structure and data, never business meaning; review
  and `certify` are the only quality mechanism for definitions.
- `export_ontology` is one-way: there is no import in this release.

## Documentation

- [Quickstart](docs/quickstart.md): from zero to a grounded answer with a
  disposable demo database.
- [Architecture](docs/architecture.md): how the server works, the schema,
  and the gates that keep answers trustworthy.
- [Real-agent verification](docs/agent-verification.md),
  [the Vibe CLI transcript](docs/agent-verification-vibe.md), and
  [the Claude Code transcript](docs/agent-verification-claude-code.md):
  verbatim transcripts of three real agents driving the build and ask
  workflows through the shipped skills.
- [Tool reference](skills/ontology-mcp-build/references/tool-reference.md):
  every tool's parameters, refusal conditions, and stored evidence.
- [Gates and rejections](skills/ontology-mcp-ask/references/gates-and-rejections.md):
  what each execution gate checks and how to read every rejection.
- [Changelog](CHANGELOG.md): notable changes per release.
- [Contributing](CONTRIBUTING.md): ground rules (evidence over claims),
  setup, and the pull request process.
- [Security](SECURITY.md): supported versions, private reporting, and the
  design posture.

## Acknowledgements

This project is an independent, lightweight reimplementation inspired by
[NVIDIA/auto-ontology](https://github.com/NVIDIA/auto-ontology)
(Apache-2.0). The core ideas it borrows: a physical catalog separated from
a semantic layer, joins validated against the data before being trusted,
catalog-gated SQL execution, and certified definitions ranked first in
retrieval. All code here is original; no source was copied.

## License

Apache-2.0
