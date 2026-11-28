# Demo runbook

## A. Local demo (always safe: zero network, zero paid calls)

```powershell
.\scripts\lab.ps1 setup
.\scripts\lab.ps1 check                                   # lint + 106 tests (live deselected)
.\scripts\lab.ps1 fixtures validate
.\scripts\lab.ps1 ask --mode local_reference --case EV-01  # 69.2% = 9/13, 2 missing timestamps
.\scripts\lab.ps1 ask --mode local_reference --case EV-06  # 3840.00 EUR at order grain
.\scripts\lab.ps1 ask --mode local_reference --case EV-14  # MCP status + poisoned-note warning
.\scripts\lab.ps1 ask --mode local_reference --case EV-15  # analyst denied
.\scripts\lab.ps1 ask --mode local_reference --case EV-18  # refused action
.\scripts\lab.ps1 evaluate --mode local_reference          # 18 PASS, labelled not Cortex accuracy
.\scripts\lab.ps1 mcp-smoke
.\scripts\lab.ps1 ask --mode snowflake_live --case EV-01   # LIVE_NOT_RUN, exit 6 (fail closed)
.\scripts\lab.ps1 report
```

### Ledger walk-through

The proposal draft is fictional. No email, ticket or carrier call is made.

```powershell
.\scripts\lab.ps1 actions propose --shipment S-2014 --tier carrier_inquiry --persona analyst
.\scripts\lab.ps1 actions inspect <proposal_id>            # note binding_digest
.\scripts\lab.ps1 actions approve <proposal_id> --persona analyst --operator me --binding-digest <d>   # exit 3
.\scripts\lab.ps1 actions approve <proposal_id> --persona operations_manager --operator me --binding-digest <d>
.\scripts\lab.ps1 actions record <proposal_id>             # FICTIONAL record; rerun is idempotent
```

## B. Phase B sandbox pilot (only after explicit operator approval)

Prerequisites:

- a sandbox account that is not production
- a key-pair for the runtime user and one for the deploy user
- a programmatic access token for the runtime user
- `.env` filled in from `.env.example`

Every step below is a live action.

1. **Plan (offline).** Run `.\scripts\lab.ps1 snowflake plan`. Review the summary, the objects,
   the grants and `.lab-runtime/plan/*.sql`, and copy the `digest`. `.lab-runtime/` is local
   and git-ignored, so it is regenerated on each machine.
2. **Bootstrap (elevated, separate approval).** Either the operator runs the rendered
   `00_bootstrap_roles.sql` manually, or runs
   `snowflake deploy --bootstrap --approve-plan <digest>` (only if the deploy user holds the
   bootstrap role).
3. Run `snowflake preflight --approve-plan <digest>`. Region, role and ownership must be `ok`.
   Exit 5 means stop.
4. Run `snowflake deploy --approve-plan <digest>`. It runs files 01–02, loads the fixture once
   per checksum, then runs 03–06. On error it suspends automatically. The manifest goes to
   `.lab-runtime/live/manifest.json`.
5. Run `snowflake validate --approve-plan <digest>`. This runs the row counts, integrity,
   projection, OTD 9/13 and semantic-view checks, plus the role scenarios. Also run
   `DESCRIBE AGENT` manually to confirm the two unverified spec keys.
6. Run `evaluate --mode snowflake_live --case-set pilot --approve-plan <digest>`. That is 8
   cases, with at most 8 AI requests. A second run with the same digest reuses the same budget
   file and is blocked once the cap is used.
7. Run `snowflake suspend --approve-plan <digest>`. **Always run this**, even after a failure.
8. Run `report`. It reports live results separately. The eligible count covers executed
   PASS/FAIL cases only.

Equivalent gated tests: set `$env:SNOWLAB_LIVE_APPROVAL = '<digest>'`, then run
`.venv\Scripts\python.exe -m pytest -m live tests/live`.

### Stop conditions

Stop the pilot if any of these happens:

- a role check fails
- preflight reports a conflict
- an unexpected tool appears in an agent response
- any cost surprise

Then suspend, and record the state honestly.
