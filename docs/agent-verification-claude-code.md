# Claude Code verification transcript

Third real-agent verification, and the first on a second independent
agent product: Anthropic's Claude Code (2.1.341) in headless mode,
running against the shipped ontology-mcp server over MCP and reading the
three skills from this repository's installed plugin. The model was
served by an OpenAI-compatible NVIDIA endpoint behind a local
Anthropic-format translation layer; the layer's configuration is
deliberately not documented here. What follows is verbatim tool input
and output taken from Claude Code's stream-json session transcripts; the
only edits are formatting and structure.

Run date: 2026-12-11. Model: `nvidia/nemotron-3-ultra-550b-a55b` via
`https://integrate.api.nvidia.com/v1`, temperature handled by the agent.
The API key lived only in the run's environment, was never written to
any file in this repository, and was rotated right after the run.
Isolation: the disposable demo source from
`examples/make_demo_database.py` (five tables, sixteen seeded rows) and
a fresh SQLite metadata file, deleted before the run. The server was
registered in Claude Code's user-scope MCP configuration exactly as
`ontology-mcp-setup` prescribes (stdio command plus the two environment
variables), and the three skills reached the agent through the
repository's own plugin manifest, previously validated with
`claude plugin validate`.

This complements the harness transcript
([agent-verification.md](agent-verification.md)) and the Vibe CLI
transcript ([agent-verification-vibe.md](agent-verification-vibe.md)):
three different agents, three different MCP clients, one server, one set
of skills.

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

72 tool calls over 74 turns in 14 minutes 27 seconds. The wall time was
dominated by upstream rate limiting: the transcript records 149 API
retry pauses (HTTP 429 from the model endpoint), all absorbed by the
agent's own retry logic without losing a step. Tool names carry Claude
Code's `mcp__ontology-mcp__` prefix; it is stripped below. Sequence, in
order:

```
Skill(ontology-mcp-build) -> ToolSearch -> connect_database ->
list_tables -> describe_table x5 -> propose_term x5 ->
propose_column_attribute x16 -> propose_foreign_key x4 ->
propose_sql_attribute x1 -> certify (32 attempts, see below) ->
export_ontology -> build_status x2
```

The agent loaded the build skill first and its call order matches the
skill's ten steps. Two client-side details worth noting: the agent used
its `ToolSearch` tool to locate the MCP tool group before calling it,
and it described all five tables before proposing anything.

### 1. Terms, attributes, and the inferred join

Five terms (Customer, Stock Item, Invoice, Invoice Line, State
Province), 16 column-attribute calls, 4 foreign-key calls, 1 SQL
attribute. As in the Vibe run, the only foreign key the agent needed to
propose was the one the schema does not declare; ingest had already
turned the three declared ones into trusted join edges. The inferred key
was accepted with the strongest possible evidence:

```
Join stored (inferred): main.customers.stateprovinceid ->
main.stateprovinces.stateprovinceid. Evidence: 3 of 3 rows matched
(strong, ratio 1.0).
```

### 2. Certification: refusals, then recovery

The agent's first certification attempts referenced elements by name,
and the server refused them (a sample of the verbatim refusals):

```
certify(kind="term", ref="Customer")
-> Refused: no term with id 'Customer'.

certify(kind="term", ref="customer")
-> Refused: no term with id 'customer'.
```

After reading the tool reference, the agent switched to UUIDs and every
later certification succeeded. The two `build_status` calls bracket the
recovery and show it plainly:

```
first:  Tables: 5/5 have terms. Terms: 5 (0 certified). Foreign keys: 4.
        SQL attributes: 1.
later:  Tables: 5/5 have terms. Terms: 5 (5 certified). Foreign keys: 4.
        SQL attributes: 1.
        Largest tables without terms: none
```

Of 32 certification attempts, 6 were refused and 26 succeeded after the
recovery. The refused-then-recovered pattern is identical to the Vibe
run, which strengthens the conclusion that the refusals, not the model,
are what teaches the contract.

### 3. What the agent stored

Verified by reading the SQLite metadata store directly after the run:
all 5 terms `certified = 1`; 4 foreign keys (3 declared, 1 inferred,
all `matched_ratio = 1.0`, the inferred one certified); 1 SQL attribute,
`total_revenue`, certified:

```
sql: SELECT SUM(extendedprice) FROM main.invoicelines
```

The final answer text also reports 17 column attributes; the transcript
shows 16 `propose_column_attribute` calls, and `export_ontology` is the
authoritative count. The difference is cosmetic: the agent's prose
rounded up one retry it counted as a success.

## Ask phase (PASS)

The build phase left its ontology in place. Prompt given to the agent
(verbatim):

```
You have skills installed: ontology-mcp-setup, ontology-mcp-build, and
ontology-mcp-ask. Use the ontology-mcp-ask skill to answer this business
question against the ontology-mcp MCP server: What is the total revenue
by state province? Follow the skill's workflow in order
(check_answerable first, then retrieval, join path, and finally
run_sql). Report the numbers per province.
```

8 tool calls over 10 turns in 35 seconds (6 API retries). Sequence:
`Skill(ontology-mcp-ask) -> check_answerable -> retrieve -> retrieve ->
find_join_path -> run_sql -> run_sql -> run_sql`.

### 1. `check_answerable` with the question verbatim

```json
{"question": "What is the total revenue by state province?"}
```

```
Question is covered (coverage 100%).
Covered words: province, revenue, state, total
Missing words: none
```

### 2. `retrieve`: one client-side mistake, corrected in one step

The agent's first retrieval call used the wrong parameter name
(`question` instead of `query`), and the server returned a precise
validation error:

```
2 validation errors for call[retrieve]
query
  Missing required argument
question
  Unexpected keyword argument
```

The agent immediately re-issued the call with `query` and got the
certified inventory back, with the revenue metric ranked first:

```
[certified] SQL ATTRIBUTE Invoice Line.revenue: ...
  sql: SELECT SUM(extendedprice) FROM main.invoicelines
```

(Note: the build phase named the metric `total_revenue`; retrieval
surfaces it by its stored name. The agent read it correctly either way.)

### 3. `find_join_path`

```json
{"from_table": "main.invoicelines", "to_table": "main.stateprovinces"}
```

The returned path covered `invoicelines -> invoices -> customers ->
stateprovinces` through declared and validated joins.

### 4. `run_sql`: rejected twice, corrected once

The gate rejected the agent's first two statements for the same reason,
each time naming the offending column (verbatim outputs):

```
run_sql #1 (alias total_revenue)
-> REJECTED: column 'total_revenue' is not in the catalog.

run_sql #2 (alias revenue)
-> REJECTED: column 'revenue' is not in the catalog.
```

The third attempt dropped the alias entirely:

```sql
SELECT sp.stateprovincename, SUM(il.extendedprice)
FROM main.invoicelines il
JOIN main.invoices i ON il.invoiceid = i.invoiceid
JOIN main.customers c ON i.customerid = c.customerid
JOIN main.stateprovinces sp ON c.stateprovinceid = sp.stateprovinceid
GROUP BY sp.stateprovincename
```

```
Columns: stateprovincename | SUM(il.extendedprice)
Pennsylvania | 505.0
Washington | 160.0
California | 96.0

[3 row(s) returned, showing up to 20; the executed SQL follows]
SQL: SELECT * FROM (...) AS _ontology_sub LIMIT 100
```

The footer shows the safety wrapper: the agent's statement ran inside a
`LIMIT 100` subquery.

### 5. Final answer

The agent answered with the three provinces and the numbers above,
attributing the aggregation to the certified metric. Both numbers and
join chain are correct.

## Independent verification of the numbers

After the run, the source database was queried with a plain SQLite
client:

```
Pennsylvania 505.0
Washington   160.0
California    96.0
```

The agent's answer, the certified metric, and the ground truth agree.
(As documented in the Vibe transcript, `extendedprice` in this demo
source already equals `quantity` times the stock item's unit price, so
`SUM(extendedprice)` is the correct revenue expression.)

## Honest notes

- The build phase took 14.5 wall-clock minutes, almost entirely due to
  149 rate-limit retries from the model endpoint. The agent absorbed
  every one without losing workflow state; no call was duplicated and no
  step was skipped. On an unthrottled endpoint the same run should take
  roughly a fifth of the time.
- The agent made three client-side mistakes over the session (wrong
  `retrieve` parameter, two SQL aliases), and the server's validation
  and gate errors were precise enough to correct each one within a
  single retry. That is the strongest evidence so far that the rejection
  messages, not the model's own judgment, carry the workflow.
- The certification-by-name refusals repeat the pattern from the Vibe
  run. Two independent agent products hitting the same wall and
  recovering the same way is now a stable observation, not an
  anecdote.
- Cost figures in the transcripts ($0.146 build, ~$0.01 ask) come from
  the client's built-in model price table and do not reflect what was
  actually paid; the upstream was priced by its own provider.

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
(`ontology-mcp`) with the two variables above, follow
`skills/ontology-mcp-setup`, then drive the build and ask workflows with
`skills/ontology-mcp-build` and `skills/ontology-mcp-ask`. For Claude
Code specifically: version 2.1.341 or newer, the repository installed as
a plugin (its marketplace manifest is validated with
`claude plugin validate`), and `--dangerously-skip-permissions` only
inside a sandbox with no internet access to untrusted hosts. The full
stream-json transcripts of both passing runs, including every tool call
and output quoted here, are preserved by the project authors outside
this repository.
