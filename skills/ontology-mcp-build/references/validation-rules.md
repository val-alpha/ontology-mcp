# ontology-mcp validation rules

What the server enforces at proposal and execution time, so you can predict
refusals instead of discovering them by trial.

## SQL gate (propose_sql_attribute and run_sql)

Enforced by parsing the statement with sqlglot against the catalog:

1. Exactly one statement, and it must be a SELECT. Anything else
   (INSERT, UPDATE, DELETE, DDL, multiple statements) is refused.
2. Every table named must exist in the catalog for this connection.
3. Every column named must exist on its table in the catalog. Unknown
   names are rejected with the closest catalog name as a suggestion.
4. Unqualified column names must resolve to exactly one table in the
   query; ambiguous names are refused.
5. `run_sql` additionally appends `LIMIT 100` when the query has none, and
   truncates output to 20 rows by 80 characters per cell; the executed SQL
   is echoed in the result.

## Grounding gate (run_sql only)

Every table in the query must have appeared in a `retrieve`,
`describe_table`, `list_tables`, or `find_join_path` result in this
session. Tables the agent never surfaced are rejected by name. This keeps
queries grounded in ontology content the agent has actually seen, and it
is the reason `retrieve` must be called before `run_sql`.

## Join validation (propose_foreign_key)

The proposed join is executed against the source before storage:

- An inner join returning zero rows refuses the proposal.
- The stored record keeps `join_returns_rows` and `matched_ratio`
  (matched rows over left-table rows). A ratio of 1.0 is a clean
  relationship; below 0.9 the result is labeled partial. Treat low ratios
  as a question about data quality, not as a failure to work around.

## Term rules

- Term names are unique across the ontology; duplicates are refused.
- A term may map to several tables.
- Synonyms matter: lexical retrieval is the only recall mechanism, so a
  concept whose synonyms do not match how users speak will be missed by
  `retrieve` and by `check_answerable` coverage.

## What the server does NOT judge

The server never judges business meaning. It can store a wrong description,
a wrong metric formula (as long as the SQL parses and names catalog
objects), or a join with a low match ratio. Human or agent review, followed
by `certify`, is the only quality mechanism for meaning.
