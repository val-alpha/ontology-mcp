# ontology-mcp setup troubleshooting

## Server exits at startup

| Symptom | Cause | Fix |
|---|---|---|
| `METADATA_DATABASE_URL is required` | The variable is not in the server process environment | Set it in the MCP client's `env` block, not only in your shell; a client may not inherit your shell environment |
| `METADATA_DATABASE_URL must be a postgresql:// or sqlite:/// URL` | Unsupported scheme, e.g. `mysql://` | Use a `postgresql://` or `sqlite:///` URL |
| SQLite file cannot be created | Directory does not exist or is not writable | Create the directory first; use an absolute path in the URL (`sqlite:////abs/path/ontology.db`, four slashes total) |
| PostgreSQL connection refused | Server down, wrong host/port, or credentials | Verify the URL by connecting with any PostgreSQL client before blaming ontology-mcp |
| `SQL_TIMEOUT_SECONDS must be an integer` / `must be positive` | Non-numeric or non-positive value | Set a positive integer, e.g. `30` |

## Client-side symptoms

| Symptom | Cause | Fix |
|---|---|---|
| Tool list empty | Server failed to start; check the client's MCP stderr log | Fix the startup error above, then reconnect |
| `connect_database` says no source configured | `SOURCE_DATABASE_URL` unset | Set it, restart the server, call `connect_database` again |
| Tool calls time out on large queries | Default 30 s `run_sql` timeout exceeded | Raise `SQL_TIMEOUT_SECONDS`, or make the query narrower with filters and LIMIT |
| `Tool execution denied by approval callback` on every MCP call in a headless or sandboxed client | The client's approval policy only auto-approves some tools and cannot prompt a human | Set the client's approval policy to permit tool calls for automated runs (Vibe: `--auto-approve` in headless mode, or an approval policy that allows the MCP server's tools) |

## Verify after any fix

Call `build_status` through the client. Any structured answer proves the
server, metadata store, and MCP transport all work. Only after that check
should you judge whether the ontology content is what you expect.

## Moving the ontology

To move from SQLite to PostgreSQL (or between files): `export_ontology` on
the old store, point `METADATA_DATABASE_URL` at the new store, restart, then
re-ingest with `connect_database` and rebuild. The export is for review and
backup; the server does not import it back in this MVP.
