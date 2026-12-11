---
name: ontology-mcp-ask
description: >-
  Answer business questions through a built ontology-mcp ontology. Use for
  routing questions through check_answerable, retrieve, find_join_path, and
  run_sql, interpreting coverage reports, rejection messages, and grounding
  gates; not for setup or for building ontology content.
license: Apache-2.0
metadata:
  version: "0.1.1"
  author: "Val Labs"
  tags:
    - ontology-mcp
    - mcp
    - grounded-queries
    - text-to-sql
---

# ontology-mcp grounded questions

## Purpose

Answer questions from the source database through the ontology, so that
answers rest on reviewed definitions instead of guessed column names, and
so that a missing concept is reported as missing rather than answered by
invention.

## When to use

- Any business question against a database whose ontology has been built.
- A previous answer was rejected, empty, or suspicious.
- Coverage or grounding gates blocked a query and the reason is unclear.

For setup use `ontology-mcp-setup`; for adding terms, joins, or metrics use
`ontology-mcp-build`.

## Prerequisites

A running server with a source configured and an ontology that covers the
question's concepts. If `check_answerable` reports near-zero coverage, the
ontology needs building first.

## Instructions

Follow this sequence; each step protects the next:

1. **`check_answerable`** with the user's question verbatim, before any
   rephrasing. Under 60 percent coverage: ask the user to clarify or state
   that the data does not cover the missing concepts. Do not guess what
   uncovered words mean.
2. **`retrieve`** with the user's business words, never physical column
   names. Certified results lead; prefer their definitions and metric SQL
   over inventing a formula. If the result is empty, try a more common
   word, or go back to step 1's coverage report to see which words are
   missing.
3. **`find_join_path`** when `retrieve` shows two tables but not how they
   connect. Its ON conditions are validated joins, ready to paste.
4. **`run_sql`** with a SELECT composed only from tables and columns shown
   by `retrieve` or `describe_table` in this session. Other tables are
   rejected by the grounding gate by design; surface them with `retrieve`
   first, never by routing around the gate.
5. **Check the result before presenting it**: row count (0 rows means the
   filters may be too strict), the echoed SQL (confirm it computes what the
   certified metric says), and truncation (output is capped at 20 rows in
   the reply; raise the query's own LIMIT only deliberately).

## Reading rejections

Rejections are named, specific, and intentional; full tables per gate are
in [gates-and-rejections.md](references/gates-and-rejections.md).

- `REJECTED: ...` from the SQL gate: a non-SELECT statement, an uncataloged
  table or column (with a closest-name suggestion), or an ambiguous column.
  Fix the named issue; do not retry unchanged.
- `REJECTED: these tables never appeared...` from the grounding gate: call
  `retrieve` for those tables, then compose the query from what it shows.
- `Execution error: ...` from the database itself: read the message; it is
  passed through for exactly that purpose.

## Limitations

- Lexical retrieval only: a question worded with none of the term's words
  or synonyms may miss. `check_answerable` exposes this; when it does,
  extend synonyms in the build phase rather than guessing.
- Results are capped (100 rows executed, 20 shown per reply). Ask for
  aggregates or narrower filters instead of full dumps.
- The server computes nothing semantic: unit conversions, denominators,
  and population choices are your responsibility, guided by certified
  metric descriptions.

## See also

- `ontology-mcp-build`: add coverage for missing concepts
- `ontology-mcp-setup`: server not running
- [gates-and-rejections.md](references/gates-and-rejections.md): the gates
  behind every rejection
