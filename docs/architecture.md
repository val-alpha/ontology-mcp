# Architecture

ontology-mcp is a deterministic ontology engine served over MCP. The
connected AI agent performs every judgment call (naming concepts,
describing columns, proposing joins, writing metric SQL) with its own
model; the server stores, validates, and serves. No LLM and no API keys
live inside the server.

```
┌─────────────────┐     MCP (stdio)      ┌──────────────────────┐
│  AI agent       │ ◄──────────────────► │  ontology-mcp-server │
│  (own model)    │   14 tools           │  (one Python process)│
└─────────────────┘                      └──────────┬───────────┘
                                                    │
                                     ┌──────────────▼──────────────┐
                                     │ Metadata store              │
                                     │ PostgreSQL or SQLite file   │
                                     │ catalog + ontology          │
                                     └──────────────┬──────────────┘
                                                    │ read-only SQL
                                     ┌──────────────▼──────────────┐
                                     │ Source database             │
                                     │ (the data being analyzed)   │
                                     └─────────────────────────────┘
```

## Tool workflows

The two phases as the agent experiences them. Tool names are MCP calls;
diamonds are server decisions, and every refusal names its reason.

```mermaid
flowchart TB
    subgraph build ["Build phase (once per source)"]
        B1["connect_database"] --> B2["list_tables"]
        B2 --> B3["describe_table"]
        B3 --> B4["propose_term"]
        B4 --> B5["propose_column_attribute"]
        B4 --> B6["propose_foreign_key"]
        B6 --> V{"join returns rows?"}
        V -- "no" --> BR["refused: validation failed"]
        V -- "yes" --> BS["stored with matched-row ratio"]
        B4 --> B7["propose_sql_attribute"]
        B7 --> G{"SQL gate passes?"}
        G -- "no" --> BR2["refused: names the exact problem"]
        G -- "yes" --> BS
        BS --> B8["certify"]
        B8 --> B9["build_status"]
        B9 --> B10["export_ontology"]
    end
```

```mermaid
flowchart TB
    subgraph ask ["Ask phase (every question)"]
        A1["check_answerable"] --> C{"coverage >= 60%?"}
        C -- "no" --> CL["clarify with the user, or say the data does not cover it"]
        C -- "yes" --> A2["retrieve"]
        A2 --> A3["find_join_path"]
        A3 --> A4["run_sql"]
        A4 --> G{"gates pass? (parse, catalog, grounding)"}
        G -- "no" --> A2
        G -- "yes" --> A5["check row count and echoed SQL, then answer"]
    end
```

## Metadata schema (src/ontology_mcp/db.py)

Two layers, deliberately separate:

- **Physical catalog** (written only by `connect_database`):
  `connections`, `catalog_table`, `catalog_column` (types, keys,
  declared foreign keys, value samples).
- **Semantic layer** (written only through agent proposals):
  - `term`: a business concept with description, synonyms, and a
    certified flag.
  - `table_term`: which tables hold the concept (REPRESENTS).
  - `column_attribute`: what a column means under a term.
  - `semantic_fk`: a join edge with `method` (`declared` or
    `inferred`), whether the join was confirmed to return rows, and the
    matched-row ratio as evidence.
  - `sql_attribute`: reviewed metric SQL under a term.

## Build phase

1. `connect_database` ingests the catalog via the SQLAlchemy inspector.
   Declared foreign keys are stored immediately as trusted `declared`
   join edges (a schema fact, not an inference, mirroring how
   NVIDIA/auto-ontology merges declared keys first).
2. The agent reads the catalog with `list_tables` and `describe_table`,
   then names business concepts with `propose_term` and describes their
   columns with `propose_column_attribute`.
3. `propose_foreign_key` is the only way an inferred join enters the
   ontology: the server runs the join against the source, stores it with
   the matched-row ratio, and refuses joins that return no rows.
4. `propose_sql_attribute` stores reviewed metric SQL; the same SQL gate
   used by `run_sql` checks it first. `certify` marks reviewed elements,
   which then rank first in retrieval.

## Ask phase

1. `check_answerable` tokenizes the question and reports which content
   words the ontology covers; low coverage steers the agent toward
   clarifying rather than guessing.
2. `retrieve` searches terms, column attributes, and SQL attributes by
   token overlap with idf weighting, merged with exact-name ranking by
   reciprocal rank fusion. Certified hits lead ties. No embedding model:
   synonyms fill the lexical gap, and the schema leaves room for a local
   embedding layer later.
3. `find_join_path` runs BFS over validated join edges and grounds the
   tables it reveals.
4. `run_sql` is the gate that makes answers trustworthy, in order:
   parse with sqlglot (single read-only SELECT only), reject any table
   or column name the catalog does not have (with a closest-name
   suggestion), reject tables that never surfaced through `retrieve`,
   `describe_table`, or `find_join_path` in this session, then execute
   under a timeout and a row limit.

This document explains the mechanisms behind the tools that carry them.
`build_status`, `export_ontology`, and `certify` are thin: they read
counts, dump the semantic layer as YAML, and flip the certified flag
respectively. For the per-tool contract (parameters, refusals, stored
evidence), see the
[tool reference](../skills/ontology-mcp-build/references/tool-reference.md);
for what each execution gate checks and every rejection message, see
[gates and rejections](../skills/ontology-mcp-ask/references/gates-and-rejections.md).

## Deliberate limitations

- One source database per server process (`SOURCE_DATABASE_URL`).
- Retrieval is lexical; "omzet" finds "Revenue" only if a synonym was
  registered during the build.
- No query history analysis and no automatic compilation: the ontology
  is exactly what the agent proposed and the server validated.

## Acknowledgements

Independently inspired by
[NVIDIA/auto-ontology](https://github.com/NVIDIA/auto-ontology)
(Apache-2.0). The core ideas this project borrows: physical catalog
separated from the semantic layer, joins validated against the data
before being trusted, catalog-gated SQL execution, and certified
definitions ranked first in retrieval. All code here is original; no
source was copied.
