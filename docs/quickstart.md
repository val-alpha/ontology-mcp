# Quickstart: from zero to a grounded answer

A complete walkthrough with a disposable demo database. Time: about ten
minutes. Everything runs on your machine; no API keys, no LLM inside the
server. Your MCP client's agent is the brain.

## 1. Install

```bash
git clone https://github.com/val-alpha/ontology-mcp.git
cd ontology-mcp
uv sync
```

or `pip install -e .` with Python 3.12 or newer.

## 2. Create the demo source database

```bash
python examples/make_demo_database.py
```

This writes `demo_source.db` next to your current directory: a miniature
Wide World Importers schema (provinces, customers, stock items, invoices,
invoice lines) with a handful of seeded rows, including a declared join
the schema does not explain and a revenue metric worth naming.

## 3. Configure and register the server

Point an MCP client at the server as a stdio process:

```json
{
  "mcpServers": {
    "ontology-mcp": {
      "command": "uv",
      "args": ["run", "ontology-mcp"],
      "env": {
        "METADATA_DATABASE_URL": "sqlite:////absolute/path/ontology-demo.db",
        "SOURCE_DATABASE_URL": "sqlite:////absolute/path/demo_source.db"
      }
    }
  }
}
```

Use absolute paths for both files (note the four slashes in `sqlite:////`).
The metadata file is created on first start; the source file is only ever
read. Any MCP client works; the entry above fits Claude Desktop, Cursor,
and Vibe Code's `mcp.json` shape.

## 4. Build the ontology (once per source)

Ask your agent, in one message:

> Build the ontology for this database: describe the largest tables,
> propose terms for the business concepts they hold, describe the
> important columns, and certify what you verified.

The agent should call `connect_database`, `list_tables`,
`describe_table`, then `propose_term` for concepts like Customer,
Stock Item, Invoice, and Invoice Line, add a synonym or two
(for example "product" for stock items), and finish with `build_status`.
The tool results guide it; the skills in `skills/` teach it the full
workflow.

## 5. Ask a question

> What was revenue per stock item for customers in Pennsylvania?

Behind the scenes the agent should call `check_answerable`, `retrieve`,
and `run_sql`, and answer from rows, not guesses. The expected shape of
the answer: revenue summed from `extendedprice` on invoice lines, joined
to invoices and customers, filtered to Pennsylvania.

## 6. See the gates refuse guesswork

Ask something with a word the ontology has never seen:

> What was the profit margin per region?

Low coverage or an unknown column gets rejected with the closest catalog
name suggested. That refusal is the design working: the agent must either
register the concept first (build phase) or tell you the data does not
cover it, instead of inventing a formula.

## 7. Reset

Delete `ontology-demo.db` and `demo_source.db` when done; nothing else
was written anywhere.

## Where to go next

- [Architecture](architecture.md): how the gates and phases work.
- [Tool reference](../skills/ontology-mcp-build/references/tool-reference.md):
  every tool's parameters and refusal conditions.
- The three skills in `skills/`: install them in your agent so it knows
  the workflows without a custom system prompt (see the README).
