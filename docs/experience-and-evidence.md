# Experience and evidence: what this lab does and does not support

## Allowed claim (before any live run)

> I built an independent supply-chain agent lab with native Snowflake deployment artifacts and a
> tested local reference harness. Live Cortex validation is not yet complete.

## Evidence behind the claim

| Claim element | Evidence |
|---|---|
| independent lab | own fictional data and policies; no client code or data |
| native Snowflake deployment artifacts | `snowflake/00–09`, `optional/remote_mcp_connector.sql.template`, plan digest via `snowlab snowflake plan` |
| tested local reference harness | `evidence/receipts/` (red→green per slice), `docs/tdd-evidence.md`, `evidence/local/evidence-*.md` |
| live validation not complete | `LIVE_NOT_RUN` in every report; no live case in any denominator |

## Not supported by this lab

- **Cortex accuracy.** The local 18/18 is a local reference harness result.
- **Production experience or a "real project".** This is a lab or proof of concept. If a form
  asks about real-project or production experience, this lab does not justify a "yes".
- **Snowflake certification, client delivery, or operating Snowflake at scale.**
- **Remote MCP connector experience.** It is `BLOCKED_PREREQUISITE`. **CoWork / Cortex Code
  use** is UNVERIFIED.

## What would change the claim

After an approved Phase B pilot, the claim can add only what was observed, for example:
"deployed the artifacts to a sandbox account and ran an 8-case pilot: N PASS, M FAIL, K
BLOCKED/NEEDS_REVIEW, within the cap of 8 AI requests". It is still sandbox evidence on
synthetic data.

Residency, location and employment details are not part of this lab and must not be altered by
it.
