# Architecture

## Two modes, one contract

Both modes produce the same answer shape: `status`, `facts`, `evidence`, `warnings`,
`tools_used` and `provider`. The deterministic checks in `evaluation.py` judge both. Results from
the two modes are always reported separately.

```
                 ┌──────────────── local_reference (zero network, zero paid calls) ────────────────┐
question ──► answers.classify ──► ReferenceBackend (SQLite governed views) ──► SQL evidence
 persona        (rule table)      LocalPolicyRetriever (public chunks only) ──► chunk evidence
                                  carrier_mcp_client ══stdio══► carrier_mcp_server (simulated)
                                  actions.Ledger (refuse; drafts need operations_manager approval)
                 └──────────────────────────────────────────────────────────────────────────────────┘

                 ┌──────────────── snowflake_live (consent gate: config + plan digest) ─────────────┐
question ──► live.LiveRunner ──► cortex_rest.CortexClient ──HTTPS/PAT──► Cortex Agent :run
 persona → role (X-Snowflake-Role pinned)         CallBudget (≤8 AI, ≤5 Search, 1 retry)
                                     Agent tools: LogisticsAnalyst → semantic view SUPPLY_CHAIN_SV
                                                  PolicySearch     → PUBLIC_POLICY_SEARCH
                                                  ShipmentStatus   → GET_SHIPMENT_STATUS (caller rights)
                 └──────────────────────────────────────────────────────────────────────────────────┘
```

The local classifier is a plain rule table. It is **not** a Cortex Agent, and the docs never call
it one. The Cortex Agent exists only as the spec in `snowflake/06_agent_setup.sql`.

## Snowflake objects (prefix `P`, default `SNOWLAB`)

| Schema | Objects | Runtime access |
|---|---|---|
| `P_DB.RAW` | 8 fixture tables + `LOAD_RECEIPTS` | none (owner only) |
| `P_DB.GOVERNED` | `V_SHIPMENTS`, `V_ORDERS`, `V_WAREHOUSES`, `V_INVENTORY_RISK_BASE`, `V_CARRIER_STATUS`, `V_PUBLIC_POLICY_CHUNKS` | SELECT for `P_ANALYST`/`P_OPS`, except the policy view (indexed by Search only) |
| `P_DB.OPS` | `V_SHIPMENT_OPS_RESTRICTED` | `P_OPS` only |
| `P_DB.AI` | `SUPPLY_CHAIN_SV`, `PUBLIC_POLICY_SEARCH`, `GET_SHIPMENT_STATUS`, `SUPPLY_CHAIN_AGENT` | USAGE/SELECT for `P_ANALYST`/`P_OPS` |
| warehouse `P_WH` | X-Small, initially suspended, auto-suspend 60 s, statement timeout 120 s | USAGE for runtime roles |

Roles: `P_OWNER` (held by the deploy user), and `P_ANALYST`, `P_OPS`, `P_NOACCESS` (held by the
runtime user). `00_bootstrap_roles.sql` is the only elevated step, and it runs separately.

## Module map

| Module | Responsibility |
|---|---|
| `fixtures.py` | read and validate the CSV fixture; checksum |
| `reference_backend.py` | SQLite schema + governed views; KPI functions per `defs-2026-11-27.1` |
| `sql_guard.py` | sqlglot AST guard (one read-only query, allowlisted objects/functions); result-based evaluation |
| `retrieval.py` | keyword retrieval over public chunks; injection-pattern flags |
| `answers.py` | intent rules → facts + evidence; refusal for action requests |
| `carrier_mcp_server.py` / `carrier_mcp_client.py` | official MCP SDK over stdio; bounded retry/timeout; output treated as data |
| `actions.py` | proposal → decision → fictional record; binding digest; idempotent |
| `evaluation.py`, `observability.py`, `evidence_report.py` | checks/states, sanitized JSONL, versioned summaries |
| `deploy.py` | config, rendered plan + digest, approval gate, idempotent load, validation, suspend |
| `snowflake_sql.py` | key-pair session, role pinning, `USE SECONDARY ROLES NONE`, preflight, role scenarios |
| `cortex_rest.py` | Analyst/Search/Agent REST, CallBudget, parsers (thinking discarded) |
| `live.py` | per-case agent run → answer shape; documented live fact rules |
| `cli.py` | commands and exit codes |

## Data flow for one live case

1. `LiveRunner.create` checks the configuration. Then it checks that the `--approve-plan` digest
   equals the digest of the plan built now. If either check fails, no client is built.
2. The persona maps to a role (`analyst` → `P_ANALYST`, `operations_manager` → `P_OPS`). The
   role is sent as `X-Snowflake-Role`.
3. `CallBudget.reserve("ai")` is written to disk *before* the request is sent.
4. The response is parsed:
   - Thinking blocks are counted and dropped.
   - Tool use and tool results, SQL, query IDs, citations and warnings are kept.
   - Unknown content types are recorded.
5. The parsed response is mapped to the answer shape and checked by the rubric rules. Cases that
   need manual mapping become `NEEDS_REVIEW`, and blocked calls become `BLOCKED`. Neither enters
   the denominator.
