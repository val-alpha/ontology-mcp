# ontology-mcp build tool reference

All tools are MCP tools on one server. Table references use `schema.table`
form as shown by `list_tables` (bare names work when unambiguous).

## Build tools

### connect_database(name="default")
Ingests the source catalog: tables, columns, types, primary keys, declared
foreign keys, row estimates, value samples. Idempotent: a second call
refreshes the catalog and keeps all ontology elements. Returns progress
counts and the suggested build order.

### list_tables(name="default")
Every catalog table with row estimate, column count, and its term if one
exists. Tables shown here are marked as grounded for the session.

### describe_table(table, schema_name="")
Full view of one table: columns, types, PK/FK flags, sample values, mapped
term. Unknown names get a closest-match suggestion. Marked grounded.

### propose_term(name, description, synonyms=None, tables=None)
Stores a business concept and maps it to catalog tables. `name` must be
unique across the ontology. Refusals: duplicate name. Unknown table names
are skipped and reported, not silently dropped.

### propose_column_attribute(term, table, column, description)
Stores what one column means under a term. Refusals: term does not exist,
column not on the table.

### propose_foreign_key(table, column, to_table, to_column, method="inferred")
Proposes a join. The server executes the join against the source before
storing: `join_returns_rows=false` refuses the proposal; the stored record
keeps `matched_ratio` as evidence. `method='declared'` records a key the
schema already declares; `method='inferred'` records a deduced one.

### propose_sql_attribute(term, name, sql, description="")
Stores a metric SELECT under a term, unique per term. The SQL passes the
same gate as `run_sql` at storage time: read-only single SELECT, only
catalog tables and columns.

### certify(kind, ref)
Marks a reviewed element certified. `kind` is one of `term`,
`column_attribute`, `semantic_fk`, `sql_attribute`; `ref` is the id returned
when it was created. Certified elements rank first in `retrieve`.

### build_status(name="default")
Counts of tables with and without terms, terms, certified terms, foreign
keys, SQL attributes, and the largest tables still without terms.

### export_ontology()
Whole ontology as YAML: terms with tables, column attributes, validated
foreign keys, SQL attributes. For backup and review.

## Ask tools (used during verification of a build)

### retrieve(query, limit=10)
Lexical search over terms, column attributes, and SQL attributes;
certified results lead. Call it before `run_sql`, always.

### find_join_path(from_table, to_table)
Shortest chain of validated joins with ON conditions ready to paste. Fails
with guidance when no path exists.

### run_sql(sql, final=True)
Gated read-only execution. Rejections name the exact problem.

### check_answerable(question)
Token-level coverage report: which content words the ontology covers,
which it does not, and a recommendation when coverage is under 60 percent.

## Ids returned by proposals

`propose_term` returns a term id; other proposal tools return their own
element ids. Keep them when you plan to `certify`: `certify` needs the kind
plus that id.
