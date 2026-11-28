# BUILD_REPORT — snowflake-cortex-agent-lab

Status: **Phase A COMPLETE (local).** Phase B prepared, `LIVE_NOT_RUN` (no account, no approval). Phase C `BLOCKED_PREREQUISITE`.

- Environment: Windows 11, Python 3.13.7 (`.venv`), Docker 29.9.3 (not used), PowerShell 5.1. No Git root; project folder created 2026-11-28.
- Pinned: mcp 2.3.0, sqlglot 30.35.0, httpx 0.29.0, snowflake-connector-python 5.2.0 (optional), pytest 9.2.0, ruff 0.17.6; full tree in `requirements.lock`.
- Specs: `specs/2026-11-27-snowflake-cortex-supply-chain/requirements.md` (defs-2026-11-27.1).
- Fixture: data/*.csv, policies, simulated carrier snapshot.
- S01 fixture/KPI contract: red (9 failed, NotImplementedError stubs) → green (9 passed). Receipts in `evidence/receipts/`.
- Live: `LIVE_NOT_RUN`.

- S02 SQL guard: first red INVALID (collection error, kept) → behavioural red (19 failed) → green (19).
- S03 local answers/retrieval/oracle: red (13) → green (13); test literal corrected 12→11 before green.
- S04 MCP stdio: red (5 errors at fixture setup, NotImplementedError) → green (5) after two real fixes (ToolError, typed output).
- S05 ledger: red (11) → green (11). S06 evaluation: red (4 failed, 3 errors, 1 characterization pass) → green (8) after a sanitizer fix.
- Local evaluation: 18/18 PASS on deterministic checks (local reference harness, not Cortex accuracy); 3 support reviews pending.

- Stage 3: snowflake/00–09 SQL + optional remote MCP template written (not executed anywhere).
- S07 deploy plan/consent/idempotent load: red (12) → green (12).
- S08 Cortex REST adapter (MockTransport): red (8) → green (8).
- S09 SQL session + live runner gate (fake connector/HTTP): red (8) → 2 failures caused by a
  defect in my test fake (responses queued in ID order; evaluate runs in case-file order) →
  fake fixed to route by question → green (8). Disclosed in docs/tdd-evidence.md.
- Deviation: semantic view ships without AI_VERIFIED_QUERIES (SQL form inside the clause not
  confirmed; no observed human verification). Recorded as a limitation.

- Stage 4: S10 CLI/exit codes/ledger commands/role scenarios: red (13) → green (13); see docs/tdd-evidence.md.
  scripts/lab.ps1, evaluation/rubric.json, tests/live (gated, 4 deselected/skipped) written.
  Deploy identity separated from runtime identity (SNOWLAB_DEPLOY_USER); S07/S09/S10 rerun 33 passed.
- Last validated (2026-11-28 ~04:15Z): ruff format/check clean; full suite 106 passed, 4 live deselected;
  `lab.ps1 demo` exit 0 (18/18 local PASS, MCP smoke 8/8 checks); live ask/evaluate exit 6 LIVE_NOT_RUN.
  Evidence summary: evidence/local/evidence-eval-2026-11-27.1-20261128.{md,json}.
- Stage 5 written: README.md, specs plan.md + validation.md, docs/tdd-evidence.md, doc-notes sources.

- Stage 5: all docs written (architecture, security-and-cost-controls, tdd-evidence, business-use-cases,
  cowork-and-cortex-code, demo-runbook, delivery-handoff, experience-and-evidence), README, plan.md,
  validation.md. requirements.lock regenerated with `pip freeze --exclude-editable`: identical, no `-e` line.

## Final local results (2026-11-28)
- `scripts/lab.ps1 check`: exit 0 — ruff format/check clean; **106 passed, 4 live deselected**.
- `scripts/lab.ps1 demo`: exit 0 — fixtures valid; **18/18 PASS** (*local reference harness result — not
  Cortex accuracy*; 3 support reviews pending: EV-12, EV-13, EV-17); MCP smoke 8/8 checks; summary
  `evidence/local/evidence-eval-2026-11-27.1-20261128-2.{md,json}` (the `-2` file is the final run; the first
  file is from the earlier stage-4 demo and is kept, not overwritten).
- `evaluate --mode snowflake_live --case-set pilot` (no config): exit 6, 8 × NOT_RUN, eligible 0.

## Pre-publication local checks (2026-11-28, publication phase)
- `scripts/lab.ps1 check`: exit 0 — 34 files already formatted, ruff check passed, **106 passed, 4 deselected**
  (the `live` marker is deselected by default via `-m 'not live'` in pyproject).
- `scripts/lab.ps1 demo`: exit 0 — 18/18 PASS (local harness, not Cortex accuracy), 3 support reviews pending
  (EV-12, EV-13, EV-17), MCP smoke `ok: true` with 8/8 checks; summary
  `evidence/local/evidence-eval-2026-11-27.1-20261128-3.{md,json}` appended (earlier summaries kept).
- A `pytest -m live tests/live` invocation was also run once during this phase: 4 skipped at the approval
  fixture (`SNOWLAB_LIVE_APPROVAL` not set); no connection was attempted.
- No code changes were needed. README gained a verification banner and disclosure of the unconfirmed spec
  fields, the pending reviews and the token-presence live checks.

## Status by area
| Area | Status |
|---|---|
| Live Snowflake / Cortex | **LIVE_NOT_RUN** — zero connections, zero AI calls |
| Remote MCP connector | **BLOCKED_PREREQUISITE** (template only) |
| CoWork / Cortex Code | **UNVERIFIED** (checklist only; docs not read) |
| Snowflake resources | none created; nothing running; nothing to suspend or clean up |
| Git / publication | at build completion (2026-11-28): no project git init, commit, push, remote or publication; no license chosen |

## Limitations
SQLite is not a Snowflake emulator; live fact checks are token-presence rules (row-shaped facts →
NEEDS_REVIEW); semantic view without AI_VERIFIED_QUERIES; REST auth PAT only; generic tool
`type: procedure` and Analyst `query_timeout` unverified; local personas are a trusted single-user model.

## Phase B authorization request (needed before any live action)
Provide or confirm:
1. Sandbox account identifier (non-production) and expected region (e.g. `AWS_EU_CENTRAL_1`); no
   cross-region inference enablement.
2. Resource prefix (default `SNOWLAB`) → `SNOWLAB_DB` (RAW/GOVERNED/OPS/AI), `SNOWLAB_WH` (X-Small,
   initially suspended, auto-suspend 60 s), roles `SNOWLAB_OWNER/_ANALYST/_OPS/_NOACCESS`, semantic view,
   Search service (public policies only), status procedure, agent. Full list + grants: `snowlab snowflake plan`.
3. Identities: runtime user (analyst/ops/noaccess roles) and a separate deploy user (owner role), each
   with an encrypted key-pair; a PAT for the runtime user; the bootstrap role for `00_bootstrap_roles.sql`
   (or you run that file yourself).
4. Caps: ≤ 8 Analyst/Agent requests incl. retries, ≤ 5 direct Search queries, 1 retry on 429/503 only,
   unknown outcomes counted.
5. Shutdown: `snowlab snowflake suspend` (Search indexing+serving, warehouse) at the end or on error;
   cleanup only via `09_cleanup_plan.sql` for manifest-recorded objects, run by you.
6. Approval: the plan digest printed by `snowlab snowflake plan` after `.env` is filled.
Commands: `docs/demo-runbook.md` section B.
