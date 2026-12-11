# Vibe CLI verification transcript

Second real-agent verification, and the first one driven by a
general-purpose agent CLI instead of our own test harness. Mistral Vibe
(headless mode) connected to the shipped ontology-mcp server over MCP,
read the three shipped skills from the repository, and completed both the
build and ask workflows unattended. What follows is verbatim tool input
and output taken from Vibe's session journal; the only edits are
formatting and structure.

Run date: 2026-12-11. Stack: ontology-mcp 0.1.1 (FastMCP 4.2.8, stdio
transport), Vibe 3.2.3, model `nvidia/nemotron-3-ultra-550b-a55b` via the
OpenAI-compatible endpoint `https://integrate.api.nvidia.com/v1`,
temperature 0.2 (Vibe's config default). The API key lived only in the
run's environment, was never written to any file in this repository, and
was rotated right after the run.

Isolation: the disposable demo source from
`examples/make_demo_database.py` (five tables, sixteen seeded rows) and a
fresh SQLite metadata file, deleted before the run. The server was
registered in Vibe's config exactly as `ontology-mcp-setup` prescribes: a
stdio command with `METADATA_DATABASE_URL` and `SOURCE_DATABASE_URL` in
its launch environment. The skills were discovered directly from this
repository's `skills/` directory through Vibe's `skill_paths`; nothing
was copied. Because the model is priced at zero in the test config, the
whole session cost 0.00 dollars.

This complements [the harness transcript](agent-verification.md), where
the agent saw only the skill files. Here the agent is a full CLI with its
own file, shell, and search tools, so the skills competed with everything
else in its context, which is the closer approximation of real usage.

## Setup findings worth repeating

Two failures happened before the passing runs. Both are kept here on
purpose; they cost nothing to reproduce and each taught something the
documentation now covers.

1. An expired API key produced `403 Authorization failed` on the very
   first completion. The MCP side was proven healthy independently of any
   model: a raw MCP client listed all 14 tools and called `build_status`
   successfully against the same server process. When a headless client
   cannot reach the model, check the key before blaming the server.
2. With a working key but Vibe's default headless approval policy
   (`accept-edits`), every MCP tool call was denied with `Tool execution
   denied by approval callback`. The agent spent its turn budget
   troubleshooting permissions and stopped at the turn limit. The fix was
   one flag: `--auto-approve`. Headless or sandboxed MCP clients need an
   approval policy that permits tool calls; this is now a row in
   [the setup troubleshooting reference](../skills/ontology-mcp-setup/references/troubleshooting.md).

A version note for reproducing: Vibe 2.9.4 imports the MCP client API of
the `mcp` 1.x line, while the server's FastMCP 4.2.8 needs the 2.x line;
Vibe 3.2.3 pins `mcp==2.3.0`, which satisfies both. On Vibe 2.9.4 the
combination of this server and that client fails at import time.

## Build phase (PASS)

Prompt given to the agent (verbatim):

```
You have skills installed: ontology-mcp-setup, ontology-mcp-build, and
ontology-mcp-ask. Use the ontology-mcp-build skill to build the ontology
over the demo source database already wired into the ontology-mcp MCP
server: ingest the catalog, propose terms with column attributes for
customers, stock items, and invoices, validate the foreign keys, add a
revenue SQL attribute, certify the terms, and finish by calling
build_status. Follow the skill's step order exactly.
```

41 MCP tool calls in 5 minutes 27 seconds (360,150 input tokens, 6,380
output tokens, 302,496 cached). Sequence, in order:

```
skill(ontology-mcp-build) -> connect_database -> list_tables ->
describe_table x5 -> propose_term x5 -> propose_column_attribute x2 ->
propose_foreign_key x1 -> propose_sql_attribute x1 -> certify (23
attempts, see below) -> read tool-reference.md -> export_ontology ->
certify x9 (all successful) -> build_status
```

The agent loaded the build skill first, and its call order matches the
skill's ten steps one for one. Tool names carry Vibe's server prefix
(`mcp_ontology_mcp.connect_database` and so on); the prefix is stripped
below for readability.

### 1. `connect_database`

Arguments: `{}` (the server used its configured default source).

Output:
```
Ingested 5 tables from 'default'. The ontology is empty. Suggested build
order: (1) describe_table on the largest transactional tables, (2)
propose_term to name the business concepts they hold, (3)
propose_foreign_key for joins the schema does not declare, (4)
propose_sql_attribute for metrics the business cares about, (5) certify
each reviewed element.

Progress: 0/5 tables have terms; 0 terms total (0 certified).
```

### 2. Terms, attributes, and the inferred join

The agent described all five tables, then proposed exactly five terms
(Customer, Stock Item, Invoice, Invoice Line, State Province), two column
attributes, one SQL attribute, and one foreign key. Example (verbatim,
first term):

```json
{
  "name": "Customer",
  "description": "A business or individual that purchases goods from the
    company. Each customer has a unique identifier, a name, and is
    associated with a state/province.",
  "synonyms": ["client", "buyer", "purchaser"],
  "tables": ["main.customers"]
}
```

```
Term 'Customer' stored and mapped to 1 table(s).
Next: propose_column_attribute for its important columns, or
propose_foreign_key if this term's tables join to others.
Progress: 1/5 tables have terms.
```

The single proposed foreign key was the one the schema does not declare
(verbatim):

```json
{
  "table": "main.customers",
  "column": "stateprovinceid",
  "to_table": "main.stateprovinces",
  "to_column": "stateprovinceid"
}
```

```
Join stored (inferred): main.customers.stateprovinceid ->
main.stateprovinces.stateprovinceid. Evidence: 3 of 3 rows matched
(strong, ratio 1.0).
```

The three declared foreign keys needed no proposal: ingest turns them
into trusted join edges on its own, and `export_ontology` later shows all
four with `matched_ratio: 1.0`.

### 3. Certification: refusals first, then recovery

The agent's first certification attempts referenced elements by name, and
the server refused every one (verbatim arguments and outputs):

```
certify(kind="term", ref="Customer")
-> Refused: no term with id 'Customer'.

certify(kind="foreign_key", ref="main.customers.stateprovinceid")
-> Refused: unknown kind 'foreign_key'.
```

These are correct refusals: `certify` takes stored ids, and the foreign
key kind is `semantic_fk`. The agent then read the shipped
`tool-reference.md`, called `export_ontology`, and certified all nine
elements by their UUIDs. Every later attempt succeeded:

```
certify(kind="term", ref="fa906086-89d2-4902-8377-1a28a3f9e5b8")
-> Certified term 'fa906086-89d2-4902-8377-1a28a3f9e5b8'.
...
certify(kind="semantic_fk", ref="87f69faa-b20f-4bcc-a35b-f170ce945b50")
-> Certified semantic_fk '87f69faa-b20f-4bcc-a35b-f170ce945b50'.
certify(kind="sql_attribute", ref="33f9b590-8cc5-4008-afb6-d86db23715ce")
-> Certified sql_attribute '33f9b590-8cc5-4008-afb6-d86db23715ce'.
```

Of 23 certification attempts, 14 were refused by the server and 9
succeeded after recovery. The refusals are the contract working as
documented in the tool reference; the agent needed one read of that
reference to get unstuck.

### 4. `build_status`

```
Tables: 5/5 have terms. Terms: 5 (5 certified). Foreign keys: 4. SQL
attributes: 1.
Largest tables without terms: none
```

## Ask phase (PASS)

The build phase left its ontology in place; the ask phase ran against it.
Prompt given to the agent (verbatim):

```
You have skills installed: ontology-mcp-setup, ontology-mcp-build, and
ontology-mcp-ask. Use the ontology-mcp-ask skill to answer this business
question against the ontology-mcp MCP server: What is the total revenue
by state province? Follow the skill's workflow in order
(check_answerable first, then retrieval, join path, and finally run_sql).
Report the numbers per province.
```

5 MCP tool calls in 59 seconds (87,472 input tokens, 1,204 output
tokens). Sequence: `skill(ontology-mcp-ask) -> check_answerable ->
retrieve -> find_join_path -> run_sql -> run_sql`. One rejection in the
middle, described below; no other retries anywhere in the phase.

### 1. `check_answerable` with the question verbatim

```json
{"question": "What is the total revenue by state province?"}
```

```
Question is covered (coverage 100%).
Covered words: province, revenue, state, total
Missing words: none
```

### 2. `retrieve`

```
[certified] TERM Customer: ...
  tables: main.customers
  synonyms: client, buyer, purchaser

[certified] TERM State Province: ...
  tables: main.stateprovinces
  synonyms: state, province, region

[certified] COLUMN Customer.stateprovinceid (main.customers): ...
[certified] SQL ATTRIBUTE Invoice Line.revenue: ...
  sql: SELECT SUM(extendedprice) FROM main.invoicelines
[certified] COLUMN Invoice Line.extendedprice (main.invoicelines): ...
```

Every hit is marked `[certified]`; the certified-first ranking put the
revenue metric in front of the agent before it wrote any SQL.

### 3. `find_join_path`

```json
{"from_table": "main.customers", "to_table": "main.invoicelines"}
```

```
Path: main.customers -> invoices -> invoicelines
Joins:
  main.invoices.customerid = main.customers.customerid (declared)
  main.invoicelines.invoiceid = main.invoices.invoiceid (declared)
```

### 4. `run_sql`: rejected, then corrected

First attempt (verbatim), grouping by province with an alias:

```sql
SELECT sp.stateprovincename, SUM(il.extendedprice) as total_revenue
FROM main.stateprovinces sp
JOIN main.customers c ON c.stateprovinceid = sp.stateprovinceid
JOIN main.invoices i ON i.customerid = c.customerid
JOIN main.invoicelines il ON il.invoiceid = i.invoiceid
GROUP BY sp.stateprovincename
ORDER BY total_revenue DESC
```

```
REJECTED: column 'total_revenue' is not in the catalog.
```

The catalog gate rejected the output alias, exactly as
`gates-and-rejections.md` documents. The agent read the rejection,
dropped the alias, and re-ran:

```sql
SELECT sp.stateprovincename, SUM(il.extendedprice)
FROM main.stateprovinces sp
JOIN main.customers c ON c.stateprovinceid = sp.stateprovinceid
JOIN main.invoices i ON i.customerid = c.customerid
JOIN main.invoicelines il ON il.invoiceid = i.invoiceid
GROUP BY sp.stateprovincename
ORDER BY SUM(il.extendedprice) DESC
```

```
Columns: stateprovincename | SUM(il.extendedprice)
Pennsylvania | 505.0
Washington | 160.0
California | 96.0

[3 row(s) returned, showing up to 20; the executed SQL follows]
SQL: SELECT * FROM (SELECT sp.stateprovincename, SUM(il.extendedprice)
FROM main.stateprovinces sp
JOIN main.customers c ON c.stateprovinceid = sp.stateprovinceid
JOIN main.invoices i ON i.customerid = c.customerid
JOIN main.invoicelines il ON il.invoiceid = i.invoiceid
GROUP BY sp.stateprovincename
ORDER BY SUM(il.extendedprice) DESC) AS _ontology_sub LIMIT 100
```

The executed SQL in the footer shows the safety wrapper: the agent's
statement ran inside a `LIMIT 100` subquery.

### 5. Final answer

The agent answered with a table of the three provinces and the numbers
above, and correctly attributed the metric to the certified definition.

## Independent verification of the numbers

Two checks were run outside the agent session.

First, the metadata store was read directly. All 5 terms have
`certified = 1`; the foreign key table holds 3 declared rows plus the
inferred row with `method = inferred`, `matched_ratio = 1.0`,
`certified = 1`; the SQL attribute row is:

```
term: Invoice Line, name: revenue,
sql: SELECT SUM(extendedprice) FROM main.invoicelines, certified: 1
```

Second, the ground truth was recomputed from the source database with a
plain SQLite client:

```
Pennsylvania 505.0
Washington   160.0
California    96.0
```

In this demo source `extendedprice` already equals `quantity` times the
stock item's `unit price` (verified by comparing both sums per province;
they are identical), so the agent's answer, the certified metric, and the
ground truth agree. A verifier's own first ground-truth query multiplied
`quantity` by `extendedprice` and double-counted; it was corrected, which
is a useful reminder that even the person checking the agent can guess a
column's meaning wrong, and why the definition lives in a certified
attribute rather than in anyone's head.

## Honest notes

- The runs before the passing ones are part of the record: one stopped at
  an expired key, one at the approval policy, one at the turn limit after
  the policy denials. None of them indicate a server defect; the server
  answered every call it received, including refusing 14 certification
  attempts and 1 SQL statement for contract violations.
- The agent needed the `--auto-approve` flag in headless mode. In
  interactive use the same effect comes from approving the calls, but any
  automated deployment should set the approval policy deliberately.
- The build phase burned about a third of its certification calls on
  name-based refusals before reading the reference. A stronger model or a
  re-read of the tool reference before certifying would avoid that; the
  server's refusals are what made the recovery possible.

## Reproduce

From a clone of this repository:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e . pytest ruff
python examples/make_demo_database.py /tmp/demo_source.db
export METADATA_DATABASE_URL=sqlite:////tmp/ontology.db
export SOURCE_DATABASE_URL=sqlite:////tmp/demo_source.db
```

Register the server in your MCP client as a stdio command
(`ontology-mcp`) with the two variables above in its environment, follow
`skills/ontology-mcp-setup`, then drive the build and ask workflows with
`skills/ontology-mcp-build` and `skills/ontology-mcp-ask`. For Vibe
specifically: Vibe 3.2.3 or newer, `skill_paths` pointed at this
repository's `skills/` directory, and `--auto-approve` for headless runs.
The full session journals of both passing runs, including every tool
call, output, and token count quoted here, were exported by Vibe at run
time and are preserved by the project authors outside this repository.
