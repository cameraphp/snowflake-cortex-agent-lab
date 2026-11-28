# Plan — Snowflake Cortex supply-chain agent lab (spec 2026-11-27.1)

One implementation agent. The build went in test-first slices (S01–S10). Each slice recorded a red
receipt before its implementation and a green receipt after (`evidence/receipts/`). The build
stages are listed below. BUILD_REPORT.md was updated after each stage.

| Stage | Slices | Requirements | Outcome |
|---|---|---|---|
| 1 Environment, requirements, fixture contracts | S01 | REQ-FX-01..05, REQ-DEF-01 | done |
| 2 Local answers, evaluation, stdio MCP | S02–S06 | REQ-SQL-01, REQ-ANS-01..03, REQ-MCP-01..04, REQ-ACT-01..03, REQ-EVAL-01..04, REQ-OBS-01/02 | done |
| 3 Native Snowflake SQL/REST adapters, deployment plan | S07–S09 | REQ-SQL-02, REQ-LIVE-01..06 | done (contract-tested with fakes; not executed live) |
| 4 Role/security scenarios, CLI, ledger commands, reports | S10 | REQ-SEC-01..03, REQ-CLI-01, REQ-RPT-01 | done |
| 5 Runbooks, Phase B authorization request | — | REQ-LIVE-* (execution) | prepared; `LIVE_NOT_RUN` pending approval |
| Phase C remote MCP connector | — | optional | `BLOCKED_PREREQUISITE` |

## Design decisions

- **The local backend is SQLite with governed views.** It mirrors the Snowflake `GOVERNED` schema
  and is labelled "not a Snowflake emulator". KPI functions return their SQL evidence.
- **SQL guard.** The guard uses the sqlglot Snowflake-dialect AST. It allows only one read-only
  query, on allowlisted objects and functions, and fails closed on anything unparsed
  (`SEMANTIC_VIEW(...)`, `CALL`). Evaluation compares executed, normalized results, never SQL
  text.
- **Independent oracle.** `evaluation/reference_queries.sql` queries RAW tables and is checked
  against the frozen, hand-computed facts.
- **MCP.** The server and client use the official Python SDK 2.x (`MCPServer`) over stdio.
  Deliberate errors raise `ToolError`, and results are typed with pydantic so that
  `structured_content` is present. Any answer that uses MCP output is labelled
  `client_composition`.
- **Ledger.** It is SQLite with `BEGIN IMMEDIATE`. Each approval binds the payload, shipment and
  snapshot digest, and recording is idempotent. Only `draft_escalation` exists, and records are
  marked FICTIONAL.
- **Live consent.** Live mode needs complete `.env` configuration and a `--approve-plan` digest.
  The digest is the SHA-256 of the plan summary (account, region, prefix, objects, auth mode,
  caps) plus every rendered statement. Change anything and the approval is void.
- **Caps.** A persistent `CallBudget` per plan digest reserves budget *before* each attempt. It
  allows at most one retry, only on 429/503. Timeouts are unknown outcomes: they are counted and
  not retried.
- **Deployment.** Ordered files, all `IF NOT EXISTS` with no `CREATE OR REPLACE`. Preflight
  detects foreign-owned objects with the same name. The fixture load is keyed by checksum in
  `RAW.LOAD_RECEIPTS`. A manifest records what this lab created. Suspension covers Search
  serving and indexing as well as the warehouse. Cleanup is a commented plan only.
- **Search runs with owner's rights.** That is why the service indexes only the public projection
  (`V_PUBLIC_POLICY_CHUNKS`), and why no model-generated filter is used as a security boundary.
- **Identities.** A runtime user holds the analyst/ops/noaccess roles and a deploy user holds the
  owner role. The bootstrap role (roles and account grants) runs separately, using `--bootstrap`
  or manual execution.

## Deviations from the brief (recorded, not hidden)

- **No `AI_VERIFIED_QUERIES` in the semantic view.** The SQL form inside that clause was not
  confirmed from the pages read, and no human verification was observed to attribute.
  `AI_SQL_GENERATION` instructions carry the definitions instead.
- **REST auth is PAT only.** A key-pair JWT for REST is not implemented. SQL uses key-pair.
- **Two agent-spec keys are unverified.** The generic tool `type: procedure` and the Analyst
  `execution_environment.query_timeout` must be confirmed with `DESCRIBE AGENT` at validation.
