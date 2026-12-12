---
name: ontology-mcp-build
description: >-
  Build and curate the ontology over a source database through MCP. Use for
  ingesting a catalog, describing tables, proposing terms, column attributes,
  foreign keys, metric SQL, certifying reviewed elements, tracking build
  progress, and exporting the ontology; not for setup or for answering
  questions.
license: Apache-2.0
metadata:
  version: "0.1.2"
  author: "Val Labs"
  tags:
    - ontology-mcp
    - ontology
    - glossary
    - sql-attributes
    - catalog
---

# ontology-mcp build and modeling

## Purpose

Build a semantic layer over a real database without confusing "the server
stored a proposal" with "the proposal is correct business meaning". The
server validates structure and data (joins are executed before storage, SQL
is parsed and gated), but only you can judge whether a term means what the
business means by it.

## When to use

- A source database was just connected and the ontology is empty.
- Questions fail coverage checks because concepts are missing.
- Joins or metrics need to be named once so every future answer computes
  them the same way.

For setup problems use `ontology-mcp-setup`. For answering questions
against the built ontology use `ontology-mcp-ask`.

## Prerequisites

A running server with `SOURCE_DATABASE_URL` set, and `connect_database`
already called for the source (or call it as step 1 below).

## Instructions

Build in this order; each step feeds the next:

1. **`connect_database`** once per source. It ingests tables, columns, keys,
   declared foreign keys, and value samples. Re-calling it refreshes the
   catalog and keeps every existing ontology element.
2. **`list_tables`** to plan: row estimates show which tables matter most.
3. **`describe_table`** on the largest transactional tables before proposing
   anything about them. Sample values often reveal meaning that names hide.
4. **`propose_term`** for each business concept the tables hold. Write the
   description in the business's own words; retrieval matches questions
   against it. Add synonyms users actually say, because lexical retrieval is
   the only recall mechanism.
5. **`propose_column_attribute`** for columns whose meaning is not obvious
   from the name.
6. **`propose_foreign_key`** for joins the schema does not declare. The
   server runs the join against the source first: joins returning no rows
   are refused, and the stored record keeps the matched-row ratio as
   evidence. Check that ratio before trusting a partial match.
7. **`propose_sql_attribute`** for metrics the business cares about. One
   reviewed SELECT per metric means every future answer computes it the same
   way, instead of each query reinventing the formula.
8. **`certify`** each element you have actually checked against the data.
   Certified elements rank first in `retrieve`.
9. **`build_status`** to find the largest tables still without terms.
10. **`export_ontology`** for backup and review before major changes.

## Rules

- Propose the smallest correct element; do not pre-model concepts no
  question has needed yet.
- Never certify unreviewed elements. Certification is a claim that the
  definition was checked against the data.
- A refused proposal is information, not an obstacle: refusals name the
  exact problem (unknown table, join returning no rows, non-SELECT
  statement, uncataloged column).
- State meaning-changing proposals to the user before storing them; do not
  silently rewrite the glossary.

## Limitations

- The server validates structure and data, never business meaning: a wrong
  description or a wrong metric formula stores without complaint as long as
  the SQL parses against the catalog. Review followed by `certify` is the
  only quality mechanism for meaning.
- Import does not exist in this MVP: `export_ontology` is one-way. Moving
  the ontology to a new metadata store means re-ingesting and rebuilding.
- Term names are unique and there is no rename tool: to fix a name, review
  the export and re-propose the term.
- Source ingest is verified for PostgreSQL and SQLite; other SQLAlchemy
  dialects may work through the inspector but are unverified.

## Tool details

Exact parameters, refusal conditions, and stored evidence per tool are in
[tool-reference.md](references/tool-reference.md). Validation rules the
server enforces are in [validation-rules.md](references/validation-rules.md).

## See also

- `ontology-mcp-ask`: answer questions using what you built
- `ontology-mcp-setup`: server not running or source not configured
