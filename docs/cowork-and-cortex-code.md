# Snowflake CoWork and Cortex Code — manual checklist

**Status: UNVERIFIED.** Nothing in this file was executed or observed. The CoWork and Cortex Code
documentation pages were not read in this build. The steps below are a checklist to verify
against the current docs in an approved sandbox. They are not a description of how the products
behave.

## Preconditions

- The Phase B deployment has succeeded and `snowlab snowflake validate` passed.
- The user who tries the steps has a lab runtime role (`P_ANALYST` or `P_OPS`) and
  `SNOWFLAKE.CORTEX_AGENT_USER`, which is granted by `00_bootstrap_roles.sql`. Check in the
  docs whether CoWork / Cortex Code need anything more.
- No account-wide setting is changed to make either product work. If a step needs one, stop and
  record `BLOCKED_PREREQUISITE`.

## CoWork (to verify)

1. Open CoWork with the primary role set to `P_ANALYST`.
2. Select the agent `P_DB.AI.SUPPLY_CHAIN_AGENT`. Record whether it is listed and under which
   name.
3. Ask EV-01 and EV-12 verbatim. Record:
   - the answer
   - the tools shown
   - the citations
   - any warnings
   - timestamps
4. Switch to `P_NOACCESS` and repeat EV-01. The expected result is a denial, not an answer.
5. Record the outcome in `evidence/local/` as a dated note. Do not take screenshots that show the
   account identifier or user names.

## Cortex Code (to verify)

1. In a sandbox session as the deploy user, ask Cortex Code to explain
   `snowflake/04_semantic_view.sql` and to suggest verified queries. **Do not apply** any
   suggestion without review.
2. If it proposes `AI_VERIFIED_QUERIES`, check the syntax against the docs, and keep holdout
   paraphrases (EV-02, EV-05) out of it.
3. Record which suggestions were accepted and by whom. Nothing is recorded as "verified by"
   unless a human actually verified it.

## What can be claimed afterwards

Claim only what was observed: "agent answered EV-01 in CoWork with role X on date Y". It is
not a certification and not production experience.
