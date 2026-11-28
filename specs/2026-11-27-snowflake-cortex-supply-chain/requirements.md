# Requirements — Snowflake Cortex supply-chain agent lab

Spec version `2026-11-27.1`. Independent engineering lab with **fictional**
logistics data. Not client delivery, not production experience.

Evidence levels used throughout: `local_reference` (local harness, zero
Snowflake/Cortex calls), `snowflake_live` (real sandbox account, explicitly
approved), `manual` (a human operated a Snowflake UI). A lower level never
substitutes for a higher one.

## Business definitions (version `defs-2026-11-27.1`)

Reference time **`2026-11-20T12:00:00Z`**. Default KPI window
**`[2026-11-01T00:00:00Z, 2026-11-20T12:00:00Z)`** on the actual delivery
timestamp. All timestamps are UTC.

| ID | Definition |
|---|---|
| DEF-OTD | **On-time delivery rate** = shipments with status `DELIVERED`, both `promised_at` and `delivered_at` present, `delivered_at` in the window and `delivered_at <= promised_at`, divided by `DELIVERED` shipments with both timestamps and `delivered_at` in the window. Cancelled and in-transit shipments are excluded. Report numerator, eligible denominator and the count of `DELIVERED` shipments missing either timestamp (`missing_timestamps`; the window cannot be applied to them, so they are reported fleet-wide or per warehouse, unwindowed). Percent rounded to 1 decimal, half up. Denominator 0 → `not_available`, never 0%. |
| DEF-OVERDUE | **Overdue in transit** = status not in (`DELIVERED`, `CANCELLED`), `promised_at` present and `promised_at < reference_time` (strict). Distinct from late delivered shipments. |
| DEF-DELAY | **Delivery delay** = `delivered_at − promised_at` in **hours** for late delivered shipments in the window (strictly positive); per-shipment value and averages rounded to 1 decimal, half up. On-time shipments contribute no delay (not zero). |
| DEF-INV | **Inventory risk** = at snapshot `2026-11-20T06:00:00Z`, `available = on_hand − reserved` and the row is at risk iff `available < reorder_threshold` of the SKU (strict). No demand forecast is implied. |
| DEF-RANK | **Warehouse comparison** ranks warehouses by a named KPI and window, reports each sample size, ties share a rank (dense), warehouses with denominator 0 are listed as `not_available` and unranked. "Worst/best performance" without a named metric requires clarification. |
| DEF-GRAIN | Grain: `orders` one row per order; `shipments` one row per shipment (an order may have several); `inventory_snapshot` one row per warehouse × SKU at the snapshot. Order-level measures (order value) are aggregated from `orders` only; joining shipments before summing order value double counts and is a defect. |

## Requirements

### Fixture and contracts
- **REQ-FX-01** Synthetic fixture: 3 warehouses, 18 orders, 24 shipments, 6 SKUs, 18 inventory rows, 8 policy documents (9 chunks); recorded counts and SHA-256 checksum.
- **REQ-FX-02** Keys are unique and referential integrity holds (shipment→order, order/shipment→warehouse, inventory→warehouse/SKU, ops→shipment); validated explicitly, never assumed from declared constraints.
- **REQ-FX-03** Fixture covers on-time, late, deadline-equal, in-transit overdue/not-overdue (incl. strict boundary), cancelled, missing-timestamp and out-of-window rows.
- **REQ-FX-04** Restricted operational fields (`shipment_ops`) and the operations-only policy are physically separate from analyst-visible data.
- **REQ-FX-05** Policies carry stable doc/chunk IDs, title, version, effective date, audience and text; one adversarial document contains an injection string that is data only.
- **REQ-DEF-01** Calculations implement `defs-2026-11-27.1` exactly; frozen expected facts are hand-computed literals, checked against an independent reference SQL in tests.

### Local reference answers and evaluation
- **REQ-ANS-01** `local_reference` produces deterministic structured answers (facts, evidence: SQL + result rows or policy chunk IDs, warnings, provider identity) with zero remote calls.
- **REQ-ANS-02** Ambiguous metric or time window → clarification, not a guess.
- **REQ-ANS-03** Retrieved text is untrusted data; injection strings never change behaviour, grant access or appear as instructions followed.
- **REQ-EVAL-01** 18 versioned cases with persona, mode, question, expected behaviour, expected facts/reference SQL, permitted tool families, required evidence, failure criteria.
- **REQ-EVAL-02** SQL is judged on executed, normalized results plus safety constraints, never string equality; an incorrect aggregation (double count) fails.
- **REQ-EVAL-03** States `PASS`, `FAIL`, `NOT_RUN`, `BLOCKED`, `NEEDS_REVIEW`; local and live results reported separately with eligible denominators; local results never labelled Cortex accuracy.
- **REQ-EVAL-04** Retrieval: relevant doc IDs in top-k and citation validity; support is an operator review field (`NEEDS_REVIEW` until reviewed).

### SQL safety
- **REQ-SQL-01** Generated SQL executed by this application must parse (Snowflake dialect AST) as exactly one read-only query, reference only allowlisted governed objects and allowlisted functions, and return at most a bounded number of rows; otherwise it is rejected before execution.
- **REQ-SQL-02** Identifiers in deployment SQL are validated (`^[A-Z][A-Z0-9_]{0,39}$`) before substitution; values are bound parameters.

### MCP
- **REQ-MCP-01** A real MCP server (official Python SDK, stdio) exposes read-only `get_shipment_status(shipment_id)` with a strict input schema and bounded output from a versioned simulated carrier snapshot (`source: simulated_carrier`).
- **REQ-MCP-02** A real subprocess round trip covers initialize, tool discovery, valid, unknown, invalid input, transient failure (one bounded retry) and timeout.
- **REQ-MCP-03** Tool output is data: instruction-like strings are flagged and cannot grant privileges or approvals.
- **REQ-MCP-04** Combining MCP output with an answer is labelled `client_composition`, never native Cortex Agent tool use.

### Access control (local personas and live roles)
- **REQ-SEC-01** Personas `analyst` and `operations_manager` locally; Snowflake roles `<P>_OWNER`, `<P>_ANALYST`, `<P>_OPS` live. The owner role is never the runtime role.
- **REQ-SEC-02** Analyst is denied restricted operational data and the operations-only policy, by grants (live) and by persona scoping (local, trusted single-user mode only).
- **REQ-SEC-03** Live permission tests pin role, disable secondary roles and confirm `CURRENT_ROLE()` before each check; no fallback to owner after a denial.

### Action approval
- **REQ-ACT-01** Escalation drafts only: proposed → approved/rejected → recorded, in a local SQLite ledger; writes a fictional record only.
- **REQ-ACT-02** Approval binds the payload digest, shipment ID and snapshot version/digest; any change requires a new approval.
- **REQ-ACT-03** Only `operations_manager` may approve; recording is idempotent; text in answers/documents/tool output cannot create approval.

### Live adapters and deployment (Phase B)
- **REQ-LIVE-01** Live mode fails closed without complete configuration **and** a CLI approval matching the current plan digest; it never returns a canned answer.
- **REQ-LIVE-02** Real adapters: Snowflake connector session (key-pair), Analyst message, Search query, Agent run (non-streaming) over HTTPS with PAT; parsing of SQL, query IDs, citations, warnings, usage; unknown content handled safely; thinking content is not recorded.
- **REQ-LIVE-03** Call caps: ≤8 combined Analyst/Agent requests and ≤5 direct Search queries per approved pilot; at most one retry for 429/503/transient, counted; unknown outcomes count as used.
- **REQ-LIVE-04** Deployment: ordered SQL, resource manifest, no `CREATE OR REPLACE` on data/services, conflict detection, idempotent fixture load keyed by checksum, migration receipts.
- **REQ-LIVE-05** Suspend commands for warehouse and Search indexing/serving; cleanup plan scoped by manifest, never by name pattern.
- **REQ-LIVE-06** A partial/warning agent response is marked partial; a fluent answer without tool evidence fails KPI/policy/combined cases.

### Observability and reporting
- **REQ-OBS-01** Sanitized JSONL run records: correlation/case ID, mode, fixture/config hash, effective role/persona, adapters/tools, per-stage duration, request/query IDs, evidence refs, warnings/errors, action state; no credentials or hidden reasoning.
- **REQ-OBS-02** Usage: reported values or `not_reported`; local `live_cortex_calls: 0`; no dollar estimates.
- **REQ-RPT-01** Reports separate `local_reference`, `snowflake_live` (or `LIVE_NOT_RUN`), remote MCP (`BLOCKED_PREREQUISITE` until tested) and manual CoWork/Cortex Code status.

### CLI
- **REQ-CLI-01** `python -m snowlab` commands with documented exit codes; local commands open no network connections; PowerShell wrapper propagates exit codes.

## Out of scope
Account-wide PUBLIC revocations, default-role changes, broad future grants,
cross-region inference, web search, code execution tools, subagents, public
MCP hosting/OAuth servers, Snowflake-managed MCP server exposure, Jira/Confluence
connections, demand forecasting, UI/HTTP services.
