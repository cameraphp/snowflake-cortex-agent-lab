-- 05 Cortex Search over the PUBLIC policy projection only (run as {{P}}_OWNER).
-- Owner rights: any role with USAGE on this service can retrieve everything it indexes,
-- regardless of source-table grants. The source query itself excludes the operations-only
-- document; no model-generated filter is relied on. No operations-only service is created.
-- Costs: refresh compute, embedding tokens for changed rows, and serving per GB-month even
-- when idle. Warehouse auto-suspend does not stop serving: use 08_suspend.sql.
USE ROLE {{P}}_OWNER;
CREATE CORTEX SEARCH SERVICE IF NOT EXISTS {{DB}}.AI.PUBLIC_POLICY_SEARCH
  ON CHUNK_TEXT
  ATTRIBUTES DOC_ID, TITLE, VERSION
  WAREHOUSE = {{WH}}
  TARGET_LAG = '1 day'
  AUTO_SUSPEND = 1800
  COMMENT = 'snowlab public policy chunks (analyst audience only)'
  AS SELECT CHUNK_ID, DOC_ID, TITLE, VERSION, EFFECTIVE_DATE, CHUNK_TEXT
     FROM {{DB}}.GOVERNED.V_PUBLIC_POLICY_CHUNKS;
GRANT USAGE ON CORTEX SEARCH SERVICE {{DB}}.AI.PUBLIC_POLICY_SEARCH TO ROLE {{P}}_ANALYST;
GRANT USAGE ON CORTEX SEARCH SERVICE {{DB}}.AI.PUBLIC_POLICY_SEARCH TO ROLE {{P}}_OPS;
