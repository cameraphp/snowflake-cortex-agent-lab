# Security and cost controls

## Boundaries are grants, not prompts

- **Restricted data.** Restricted operational fields sit in `OPS.V_SHIPMENT_OPS_RESTRICTED`, and
  only `P_OPS` is granted it. No runtime role has any grant on `RAW`. Agent instructions only
  supplement the grants. They are never the control.
- **Search runs with owner's rights.** Any role with USAGE on a Cortex Search service can
  retrieve everything that service indexes. So the service source query reads only
  `V_PUBLIC_POLICY_CHUNKS` (audience `analyst`). The operations-only document (POL-007) is never
  indexed, and no model-generated filter is relied on.
- **The status procedure is `EXECUTE AS CALLER`.** It reads with the invoker's grants and
  returns one VARCHAR. It is read-only and simulated, not an external carrier API.
- **The agent spec** uses `tool_not_accessible: reject` and has a budget of 60 s / 16,000
  tokens. It has three tools and no web search, code execution, subagents or MCP servers.
- **Live permission checks** pin the primary role and run `USE SECONDARY ROLES NONE`. They then
  confirm `CURRENT_ROLE()`, and a mismatch closes the session. After a denial they never fall
  back to the owner role. The scenarios are in `snowflake_sql.role_checks`: analyst on
  RAW/OPS/policy view is denied, ops on the OPS view is allowed, and noaccess on GOVERNED is
  denied.
- **Out of scope** (account-wide, never done):
  - revoking `CORTEX_USER` from PUBLIC
  - default-role changes
  - future grants
  - global AI or cross-region enablement
  - choosing an admin as the runtime identity

## Untrusted content

- Policy text, carrier notes and tool output are data. Injection patterns are flagged
  (`untrusted_instruction_detected`), and the injected instruction is redacted from answer
  text.
- No code path lets content change persona, role, grants or approvals. The MCP client reports
  `privileges_changed: false`, and the ledger takes decisions only from the CLI with persona
  `operations_manager` and the inspected binding digest.
- The local SQL guard accepts one read-only SELECT on allowlisted objects and functions, and
  fails closed on anything it cannot parse.

## Credentials

- `.env`, `*.p8`, `*.pem` and `live-config*.toml` are git-ignored. `.env.example` holds
  placeholders only.
- SQL uses key-pair auth (`SNOWFLAKE_JWT`). The passphrase is read from the environment
  variable named in `.env`, never from the file. REST uses a programmatic access token read from
  a file.
- Tokens and paths never appear in plans, reprs, results, logs or reports. The run-log sanitizer
  redacts credential-shaped keys and `Bearer` strings. It drops `thinking`/`reasoning` keys,
  because hidden reasoning is not observability evidence.

## Consent and fail-closed behaviour

| Situation | Result |
|---|---|
| Live mode, configuration incomplete | `LIVE_NOT_RUN`, exit 6, no connection |
| Configuration complete, no `--approve-plan` or wrong digest | `LIVE_NOT_RUN`, exit 3, no connection |
| Any plan input changes (account, region, prefix, caps, any SQL statement) | new digest; the old approval is void |
| Budget exhausted | case `BLOCKED` (`BUDGET_EXHAUSTED`), exit 3 for `ask`; nothing sent |
| Same-named object owned by another role | preflight conflict, exit 5, no deployment |

## Cost controls (live)

- **Warehouse:** X-Small, single cluster, `INITIALLY_SUSPENDED`, `AUTO_SUSPEND = 60`,
  statement timeout 120 s, queue timeout 60 s.
- **AI calls:** at most 8 Analyst/Agent requests per approved plan, retries included. A
  persistent budget file is keyed by the plan digest, and budget is reserved before sending.
  Unknown outcomes (timeouts) count and are not retried. At most one retry, on 429/503 only.
- **Search:** at most 5 direct Search queries. The service costs serving per GB-month even when
  idle, plus refresh compute and embedding tokens. Warehouse auto-suspend does **not** stop
  serving. `snowlab snowflake suspend` suspends Search indexing and serving, then the warehouse.
  It also runs automatically after a failed deploy.
- **Usage:** reported as returned (token counts from agent metadata) or as `not_reported`. No
  dollar estimates are made.
- **Cleanup:** `09_cleanup_plan.sql` is commented and is never executed by snowlab. Drop only
  what `.lab-runtime/live/manifest.json` records as `created_by_this_lab`. Never drop by name
  pattern.
