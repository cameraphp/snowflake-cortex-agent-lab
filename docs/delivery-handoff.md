# Delivery handoff

## State at handoff (2026-11-28)

| Area | State |
|---|---|
| Local reference harness | complete; 106 tests pass; 18/18 local cases PASS (*not Cortex accuracy*) |
| MCP (stdio, simulated carrier) | real subprocess round trip; smoke 8/8 checks |
| Snowflake artifacts 00–09 | written and contract-tested with fakes; **never executed** |
| Live adapters + consent gate | contract-tested; **`LIVE_NOT_RUN`** |
| Remote MCP connector | **`BLOCKED_PREREQUISITE`** (HTTPS MCP server + OAuth provider + integration role) |
| CoWork / Cortex Code | **UNVERIFIED** checklist |
| Manual support review (EV-12, EV-13, EV-17) | pending; rubric in `evaluation/rubric.json` |
| Snowflake resources | none exist; nothing to suspend or clean up |
| Git / publication | no repository, commit, push or remote; no license chosen |

## Open items for the owner

1. Decide whether to run Phase B, and if so, provide the prerequisites listed in BUILD_REPORT.md.
2. Choose a license, or leave the repository private.
3. Score the three support reviews manually, or leave them `NEEDS_REVIEW`.
4. Re-check the Snowflake docs before a live run, especially the generic tool `type: procedure`,
   the Analyst `execution_environment.query_timeout`, and the `AI_VERIFIED_QUERIES` syntax.

## Known limitations

- SQLite is not Snowflake. Dialect, time zones and numeric semantics differ. Live validation is
  the only proof for Snowflake behaviour.
- Live fact checks are token-presence rules, not a model judge. Row-shaped facts need manual
  review.
- REST auth uses a programmatic access token only. The local retrieval is keyword-based and is
  not representative of Cortex Search ranking.
- The semantic view ships without verified queries.
- The local personas form a trusted single-user model. Real access control exists only in the
  live grants.

## Maintenance

- Change the fixtures or definitions only together with the frozen case facts. Then run the
  oracle check (s03) and bump `case_set_version` / `definitions_version`.
- Any SQL change alters the plan digest, so earlier approvals stop working, by design.
