# Snowflake documentation notes (read 2026-11-28)

Condensed from the official pages listed under Sources below. These notes
are the syntax authority **for this build**. Items marked *unverified* were not
on the pages read and must be confirmed at preflight (`DESCRIBE`/`SHOW`
output) before a live run. A page change after 2026-11-28 is not reflected.

## Semantic views ([1])
- `CREATE [OR REPLACE] SEMANTIC VIEW [IF NOT EXISTS] <name> TABLES (...) [RELATIONSHIPS (...)] [FACTS (...)] [DIMENSIONS (...)] [METRICS (...)] [COMMENT = '...'] [AI_SQL_GENERATION '...'] [AI_VERIFIED_QUERIES (...)]`.
- Clause order matters: FACTS before DIMENSIONS before METRICS. Logical table: `alias AS db.schema.obj PRIMARY KEY (cols) WITH SYNONYMS ('..') COMMENT = '..'`.
- Relationship: `name AS alias (cols) REFERENCES ref_alias`.
- Metric: `alias.name AS SUM(...) WITH SYNONYMS (...) COMMENT = '...'`; derived metrics omit the alias.
- Verified query: `name AS (QUESTION '...' [VERIFIED_AT ...] [VERIFIED_BY ...] SQL '...')` — this lab omits `VERIFIED_AT`/`VERIFIED_BY` (no observed human verification to record).
- Create privileges: CREATE SEMANTIC VIEW on schema, USAGE on db/schema, SELECT on sources. Query: `SELECT * FROM SEMANTIC_VIEW(sv DIMENSIONS ... METRICS ...)`. Query-privilege page not read: SELECT on the semantic view is *unverified* (granted in 03/04 scripts and checked at validation).

## Cortex Analyst REST ([2])
- `POST /api/v2/cortex/analyst/message`; headers `Authorization`, `Content-Type: application/json`, optional `X-Snowflake-Authorization-Token-Type`.
- Body: `messages[{role:"user", content:[{type:"text", text}]}]`, exactly one of `semantic_view` / `semantic_model_file` / `semantic_model` / `semantic_models`, `stream`.
- Response: `request_id`, `message.content[]` with `text`, `sql` (`statement`, `confidence.verified_query_used`), `suggestions` (page spells both `suggestion` and `suggestions`; the parser accepts both), `warnings[].message`, `response_metadata`.
- Snowflake recommends Cortex Agents for new work; the direct Analyst path is kept for SQL-result evaluation.

## Cortex Search ([3])
- `CREATE CORTEX SEARCH SERVICE [IF NOT EXISTS] <n> ON <col> ATTRIBUTES <cols> WAREHOUSE = <wh> TARGET_LAG = '<n> <unit>' [EMBEDDING_MODEL = '<m>'] [AUTO_SUSPEND = <s≥1800>] AS <query>`.
- **Owner's rights:** a role with USAGE on the service can query all indexed data regardless of its privileges on the source tables.
- Query: USAGE on service + db + schema. Suspend/resume/refresh: OPERATE. `ALTER CORTEX SEARCH SERVICE [IF EXISTS] <n> { SUSPEND | RESUME } [ { INDEXING | SERVING } ]` (no keyword = both).
- REST: `POST /api/v2/databases/<db>/schemas/<schema>/cortex-search-services/<svc>:query` with `query`, `columns`, `filter`, `limit` (≤1000). Response `results[]`, `request_id`.
- Costs (summary, not verbatim): refresh warehouse compute, embedding tokens for changed rows, serving per GB-month of indexed data **even when idle**, storage. Warehouse auto-suspend does not stop serving cost.
- Sources need change tracking; creation tries to enable it.

## Cortex Agents ([4], [5], [6])
- `CREATE AGENT [IF NOT EXISTS] <n> [COMMENT = '...'] FROM SPECIFICATION $$<yaml>$$`. Spec ≤100,000 bytes. "Successful creation doesn't guarantee valid tool specifications."
- Spec keys used: `models.orchestration`, `orchestration.budget.{seconds,tokens}`, `orchestration.tool_not_accessible` (`accept`|`reject`), `instructions.{response,orchestration,sample_questions}`, `tools[].tool_spec.{type,name,description,input_schema}`, `tool_resources.<name>`.
- Tool types: `cortex_analyst_text_to_sql` (resource `semantic_view`, `execution_environment`), `cortex_search` (`search_service`, `max_results`, `id_column`, `title_column`), `generic` (custom function/procedure: `type`, `identifier`, `execution_environment {type: warehouse, warehouse}`). `data_to_chart` is on by default; `web_search` needs ACCOUNTADMIN enablement (not used).
- *Unverified:* the Analyst `execution_environment.query_timeout` key and `type: procedure` for a generic tool (page showed `type: function`). The custom tool must return a single value (one row, one column); `RETURNS TABLE` fails at runtime. Result cap 32 KB.
- Missing tool privilege is a **warning** with `tool_not_accessible: accept`; this lab sets `reject` and still treats any warning as a partial answer.
- Run: `POST /api/v2/databases/{db}/schemas/{schema}/agents/{name}:run`, body `messages`, `stream:false`, `tool_choice`; header `Accept: application/json`. Response: `role`, `content[]` (`text`, `thinking`, `tool_use`, `tool_result`, `table`, `chart`, ...), `warnings[]`, `metadata.{run_id, thread_id, usage.tokens_consumed[]}`, `status`. Analyst tool results carry `sql`, `query_id`, `result_set`; search evidence appears as `cortex_search_citation` annotations (`doc_id`, `doc_title`, `text`). Exact search `tool_result` structure *unverified*; the parser accepts the documented annotation shape and records unknown shapes.
- Privileges for callers: USAGE on agent + db + schema, USAGE on each tool warehouse, USAGE on search service, procedure, semantic view sources.
- Database roles: `SNOWFLAKE.CORTEX_USER` (all covered AI features; granted to PUBLIC by default — revoking it is account-wide and **out of scope**), `SNOWFLAKE.CORTEX_AGENT_USER` (Agents, CoWork, Cortex Code), `SNOWFLAKE.CORTEX_ANALYST_USER` (needed for Analyst tools; not included in CORTEX_AGENT_USER).
- REST auth: PAT, key-pair JWT, OAuth, session token. `X-Snowflake-Role` sets the primary role.

## Remote MCP connectors ([7])
- `CREATE API INTEGRATION <i> API_PROVIDER = external_mcp API_ALLOWED_PREFIXES = ('https://...') API_USER_AUTHENTICATION = (TYPE = OAUTH2 | OAUTH_DYNAMIC_CLIENT, OAUTH_CLIENT_ID, OAUTH_CLIENT_SECRET, OAUTH_TOKEN_ENDPOINT, OAUTH_CLIENT_AUTH_METHOD, OAUTH_AUTHORIZATION_ENDPOINT, OAUTH_ALLOWED_SCOPES, OAUTH_REFRESH_TOKEN_VALIDITY) ENABLED = TRUE`.
- `CREATE EXTERNAL MCP SERVER <s> WITH DISPLAY_NAME = '...' URL = '...' API_INTEGRATION = <i>`; attach with `mcp_servers: - server_spec: name: "db.schema.s"` in the agent spec.
- OAuth only; callback `https://identity.snowflake.com/oauth2/callback`; tools capability only. Privileges: CREATE EXTERNAL MCP SERVER on schema; USAGE on server and integration. External servers are not verified by Snowflake.

## Sources (consulted 2026-11-28)
1. Semantic views SQL — https://docs.snowflake.com/en/user-guide/views-semantic/sql
2. Cortex Analyst REST API — https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-analyst/rest-api
3. Cortex Search overview — https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-search/cortex-search-overview
4. Cortex Agents setup — https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-setup
5. Cortex Agents run — https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-run
6. Cortex Agents manage — https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-manage
7. Cortex Agents MCP connectors — https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp-connectors

Not read in this build (referenced only): Snowflake CoWork getting started, Cortex Code. Their
steps in `docs/cowork-and-cortex-code.md` are a checklist to verify, not observed behaviour.
