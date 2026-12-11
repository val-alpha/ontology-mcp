---
name: ontology-mcp-setup
description: >-
  Install, configure, run, and connect the ontology-mcp MCP server. Use for
  first-time setup, choosing SQLite vs PostgreSQL for the metadata store,
  setting environment variables, wiring an MCP client, startup errors, and
  verifying the server answers tool calls.
license: Apache-2.0
metadata:
  version: "0.1.0"
  author: "Val Labs"
  tags:
    - ontology-mcp
    - mcp
    - setup
    - installation
---

# ontology-mcp setup

## Purpose

Get an ontology-mcp server running and connected to an AI agent over MCP,
without confusing "the process started" with "the agent can actually call the
tools".

## When to use

- First-time installation on a machine or container.
- An MCP client reports the server unavailable or the tool list is empty.
- Choosing or changing the metadata store (SQLite file vs PostgreSQL).
- Moving an ontology from one metadata store to another.

For building the ontology after the server runs, use `ontology-mcp-build`.
For answering business questions against a built ontology, use
`ontology-mcp-ask`.

## Prerequisites

- Python 3.12 or newer.
- Write access to the metadata store location.
- At least one source database to analyze. In this MVP the source must be a
  PostgreSQL database (the metadata store itself may be SQLite).

## Instructions

1. **Choose the metadata store.** SQLite needs no server and is right for one
   agent process on one machine. PostgreSQL is right when several agent
   processes must share one ontology, or when vector search may be added
   later. The tool surface is identical either way.
2. **Set exactly three environment variables** (see the table below). There
   are no API keys and no model configuration: the connected agent is the
   brain.
3. **Install and start the server.** `uv sync && uv run ontology-mcp`, or
   `pip install -e . && ontology-mcp`. It speaks MCP over stdio; it is not a
   network service.
4. **Register it in the MCP client** as a stdio server with the environment
   variables in its launch environment.
5. **Verify by execution, not by process check**: call `build_status` through
   the client. A successful structured answer (even "the ontology is empty")
   proves the pipeline end to end.

| Variable | Required | Purpose |
|---|---|---|
| `METADATA_DATABASE_URL` | yes | Where the ontology lives: `sqlite:////absolute/path/ontology.db` or `postgresql://user:pass@host:5432/ontology` |
| `SOURCE_DATABASE_URL` | no | Default source database to analyze, e.g. `postgresql://user:pass@host:5432/appdb` |
| `SQL_TIMEOUT_SECONDS` | no | Execution timeout for `run_sql`, default 30 |

## Example MCP client entry

```json
{
  "mcpServers": {
    "ontology-mcp": {
      "command": "uv",
      "args": ["run", "ontology-mcp"],
      "env": {
        "METADATA_DATABASE_URL": "sqlite:////var/lib/ontology-mcp/ontology.db",
        "SOURCE_DATABASE_URL": "postgresql://user:pass@localhost:5432/appdb"
      }
    }
  }
}
```

## Limitations

- The source database is read-only from the server's perspective: every
  executed statement is a gated SELECT. The server never writes to the
  source.
- One server process serves one source URL. To analyze a second database,
  run a second server instance with a different `SOURCE_DATABASE_URL` and
  metadata store (or a different connection label on the same store).

## Troubleshooting

Startup failures, connection errors, and empty tool lists are worked through
in [troubleshooting.md](references/troubleshooting.md).

## See also

- `ontology-mcp-build`: build terms, joins, and metrics after setup
- `ontology-mcp-ask`: answer questions against a built ontology
- Repository `README.md` and `docs/architecture.md`
