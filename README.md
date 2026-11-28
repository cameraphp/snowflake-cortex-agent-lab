# snowflake-cortex-agent-lab

> Independent supply-chain AI lab targeting Snowflake Cortex Analyst, Cortex Search and Cortex
> Agents. The local reference harness and stdio MCP integration are tested. **Live
> Snowflake/Cortex validation has not been run.**

An independent lab about governed supply-chain questions on **synthetic** logistics data. It answers
KPI, policy, shipment-status and combined questions, cites its evidence, refuses what the role may
not see, and keeps operational actions behind a human approval ledger.

It has two halves:

1. **A tested local reference harness** (`local_reference`). It uses Python, an SQLite reference
   backend, keyword policy retrieval, a real stdio MCP server/client for a simulated carrier, and
   18 frozen evaluation cases with deterministic checks. It makes **zero** Snowflake, Cortex or
   other paid model calls.
2. **Native Snowflake deployment artifacts** (`snowflake/00–09`): roles and grants, governed views,
   a semantic view for Cortex Analyst, a Cortex Search service over public policies only, a
   read-only caller-rights status procedure, and a Cortex Agent spec. There are also real live
   adapters (connector session, Analyst/Search/Agent REST) behind a fail-closed consent gate.

> **Status:** I built an independent supply-chain agent lab with native Snowflake deployment
> artifacts and a tested local reference harness. Live Cortex validation is not yet complete.
>
> - Local: 18/18 PASS. This is a *local reference harness result — not Cortex accuracy*.
> - Live: **`LIVE_NOT_RUN`**. No account was contacted and no AI call was made.
> - Remote MCP connector: **`BLOCKED_PREREQUISITE`**.
> - CoWork / Cortex Code: **UNVERIFIED**, because those manual steps were not executed and their
>   documentation was not consulted.
> - Manual grounding/support review of EV-12, EV-13 and EV-17: **pending**. No reviewer scores
>   exist, so there is no qualitative approval.
> - Not validated against Snowflake:
>   - The semantic view has no verified queries.
>   - Two agent-spec fields are unconfirmed: the generic tool `type: procedure` and the Analyst
>     `execution_environment.query_timeout`.
>   - Live fact checks are token-presence rules on the answer text, not executed-result
>     equivalence. Row-shaped results go to manual review.
>
>   The artifacts are not production-ready and not deployment-tested.

The SQLite backend is **not a Snowflake emulator**. It mirrors the governed schema so that the
definitions, checks and failure modes can be tested offline. Nothing here is production work, a
certification or client experience. The data is fictional, and so are the warehouse names, contact
aliases and policies.

## Quick start (Windows PowerShell)

```powershell
cd snowflake-cortex-agent-lab
.\scripts\lab.ps1 setup      # .venv + pinned deps from requirements.lock (no global installs)
.\scripts\lab.ps1 check      # ruff format --check, ruff check, pytest (live tests deselected)
.\scripts\lab.ps1 demo       # fixtures validate, 18 local cases, MCP smoke, evidence report
.\scripts\lab.ps1 ask --mode local_reference --case EV-13
```

To run without the wrapper, use `.venv\Scripts\python.exe -m snowlab <command>`. Docker is not
needed.

## Commands and exit codes

| Command | What it does | Network |
|---|---|---|
| `fixtures validate` | counts, keys, referential integrity, checksum | none |
| `ask --mode local_reference --case EV-01` (or `--question … --persona …`) | structured answer: facts, evidence, warnings | none (stdio subprocess for status) |
| `evaluate --mode local_reference [--case-set pilot\|all] [--case ID]` | 18 cases, run log JSONL, report JSON | none |
| `mcp-smoke` | real MCP subprocess: initialize, discovery, valid/unknown/invalid/transient/timeout | none |
| `actions propose\|inspect\|approve\|reject\|record\|list` | fictional escalation ledger (SQLite) | none |
| `snowflake plan` | renders SQL, lists objects, grants, auth, caps, shutdown; prints the plan digest | none |
| `snowflake preflight\|deploy [--bootstrap]\|validate\|suspend --approve-plan <digest>` | live; fail closed | Snowflake |
| `ask --mode snowflake_live --case ID --approve-plan <digest>` | one Cortex Agent run | Snowflake |
| `evaluate --mode snowflake_live --case-set pilot --approve-plan <digest>` | 8-case pilot within caps | Snowflake |
| `report` | sanitized, versioned summary in `evidence/local/` (never overwrites) | none |

Exit codes:

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | internal error |
| 2 | usage / invalid config |
| 3 | refused (no matching approval, wrong persona/role, cap reached) |
| 4 | not found |
| 5 | conflict (binding digest, stale approval, foreign-owned object, failed validation) |
| 6 | live not configured (`LIVE_NOT_RUN`) |
| 8 | evaluation finished with FAIL cases |

`lab.ps1` returns these codes unchanged.

If you select live mode without complete `.env` configuration **and** a `--approve-plan` digest
that matches the current plan, you get `{"state": "NOT_RUN", "reason": "LIVE_NOT_RUN"}` and exit 6
or 3. It never returns a canned answer. Credentials on disk are not consent.

## Layout

```
data/                    synthetic fixture (CSV + carrier snapshot + definitions.json)
src/snowlab/             CLI and modules (no top-level mcp.py; the SDK is not shadowed)
  reference_backend.py   SQLite governed views + KPI functions (defs-2026-11-27.1)
  sql_guard.py           sqlglot AST guard: one read-only SELECT on allowlisted objects/functions
  retrieval.py answers.py  local policy retrieval and answer composition
  carrier_mcp_server.py carrier_mcp_client.py   stdio MCP (simulated carrier, read-only)
  actions.py             proposal → approval → fictional record ledger
  evaluation.py observability.py evidence_report.py
  deploy.py snowflake_sql.py cortex_rest.py live.py   Phase B adapters (gated)
snowflake/00–09*.sql     ordered deployment; optional/remote_mcp_connector.sql.template
evaluation/              cases.json (18), reference_queries.sql (independent oracle), rubric.json
specs/2026-11-27-snowflake-cortex-supply-chain/   requirements, plan, validation
docs/                    architecture, security/cost, TDD evidence, use cases, runbooks, handoff
evidence/receipts/       red/green test receipts; evidence/local/ sanitized summaries (tracked)
.lab-runtime/            local-only run logs, reports, ledger, rendered plan (git-ignored;
                         regenerate with `lab.ps1 demo` / `snowlab snowflake plan`)
```

## What the local harness proves, and what it does not

**It does prove:**
- The definitions (on-time rate with denominator and missing-timestamp count, strict overdue,
  delay hours, order-grain value, inventory risk) are computed exactly and agree with an
  independent oracle query.
- The grain trap (6020.00 vs 3840.00) is caught.
- Clarification is asked for ambiguous metrics or windows.
- Restricted data is withheld from the analyst persona.
- Injected text in policies or tool output is flagged and not followed.
- No approval can come from answer text.
- The MCP round trip is real.

**It does not prove** anything about Cortex Analyst SQL quality, Search ranking, Agent
orchestration, Snowflake grants in practice, latency or cost. That needs the approved
Phase B pilot (see `docs/demo-runbook.md`).

## Sources

The Snowflake syntax used here comes from the official documentation consulted on 2026-11-28.
The list and the unverified items are in `docs/snowflake-doc-notes.md`. Re-check the pages before
a live run.

## License

No license has been chosen. That decision is the owner's. Until a license is added, all rights are
reserved by default.
