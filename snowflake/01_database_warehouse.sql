-- 01 database, schemas, warehouse (run as {{P}}_OWNER). Re-runnable: IF NOT EXISTS
-- never replaces; preflight refuses if the names exist with another owner.
USE ROLE {{P}}_OWNER;
CREATE WAREHOUSE IF NOT EXISTS {{WH}}
  WAREHOUSE_SIZE = 'XSMALL' AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 120 STATEMENT_QUEUED_TIMEOUT_IN_SECONDS = 60
  COMMENT = 'snowlab lab warehouse (single cluster, X-Small)';
CREATE DATABASE IF NOT EXISTS {{DB}} COMMENT = 'snowlab lab database (synthetic logistics data)';
CREATE SCHEMA IF NOT EXISTS {{DB}}.RAW COMMENT = 'snowlab raw fixture tables; no runtime grants';
CREATE SCHEMA IF NOT EXISTS {{DB}}.GOVERNED COMMENT = 'snowlab analyst-visible governed views';
CREATE SCHEMA IF NOT EXISTS {{DB}}.OPS COMMENT = 'snowlab restricted operations views';
CREATE SCHEMA IF NOT EXISTS {{DB}}.AI COMMENT = 'snowlab semantic view, search service, agent';
