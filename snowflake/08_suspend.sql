-- 08 suspend lab-owned compute and search (run as {{P}}_OWNER on completion or error).
-- Suspends both Search layers (indexing and serving); warehouse auto-suspend alone does not
-- stop Search serving cost. Suspending an already suspended warehouse returns an error that
-- `snowlab snowflake suspend` records as "already_suspended".
USE ROLE {{P}}_OWNER;
ALTER CORTEX SEARCH SERVICE IF EXISTS {{DB}}.AI.PUBLIC_POLICY_SEARCH SUSPEND;
ALTER WAREHOUSE IF EXISTS {{WH}} SUSPEND;
