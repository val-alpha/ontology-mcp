# ontology-mcp ask: gates and rejections

Every rejection names its gate and the exact problem. None of them are
failures to retry unchanged.

## SQL gate

Checked by parsing the statement against the catalog before execution.

| Message pattern | Meaning | Fix |
|---|---|---|
| `only one SELECT statement` | Multiple statements or a non-SELECT | Send exactly one SELECT |
| `only read-only SELECT queries are allowed` | A write statement, `SELECT INTO`, or raw command | Recompose as a plain SELECT |
| `function 'x' is not allowed` | Unknown or user-defined function; the gate allows standard SQL functions only | Use a standard function (SUM, COUNT, AVG, MIN, MAX, LOWER, CAST, DATE_TRUNC, ...) |
| `table 'x' not in the catalog` (+ suggestion) | The table was never ingested or is misspelled | Use the suggested name, or `list_tables` |
| `column 'c' not found on table 't'` (+ suggestion) | Column misspelled or not on that table | Use the suggestion or `describe_table` |
| `ambiguous column` | Unqualified name matches several tables in the query | Qualify it with a table alias |

## Grounding gate

Message: `REJECTED: these tables never appeared in a retrieve or
describe_table result in this session: ...`

A table must surface through `retrieve`, `describe_table`, or
`find_join_path` before `run_sql` accepts it. `list_tables` does not count:
an overview of names is not grounds for querying. This is what keeps queries
grounded in ontology content. Surface the named tables with `retrieve`
(using their business terms), then recompose the query.

## Execution failures

`Execution error: <message>` is a sanitized view of the source database's
own error: connection failures are reported as a generic unreachable-database
message, and everything else keeps its useful text with credentials removed.
Read it: syntax the parser accepted but the engine rejects, permissions,
timeouts. Fix and retry; the timeout default is 30 seconds.

## Empty results

`The query ran and returned 0 rows` is a successful execution with no
matches. Before reporting "no data": loosen filters, check date ranges and
spelling of literal values, and confirm the population with the term's
certified description.

## Output caps

At most 100 rows execute (a LIMIT is appended when missing) and at most 20
rows by 80 characters per cell are shown per reply, with the executed SQL
echoed. For full detail, ask for aggregates or page through with LIMIT and
OFFSET in the query itself.
