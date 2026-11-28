-- 00 BOOTSTRAP (elevated; run once by the operator with {{BOOTSTRAP_ROLE}}, e.g. USERADMIN/SECURITYADMIN).
-- Separate approval. Creates lab roles only; no PUBLIC revocations, default-role
-- changes, future grants or account-wide AI settings.
USE ROLE {{BOOTSTRAP_ROLE}};
CREATE ROLE IF NOT EXISTS {{P}}_OWNER COMMENT = 'snowlab lab: deploys/owns lab objects; never the runtime role';
CREATE ROLE IF NOT EXISTS {{P}}_ANALYST COMMENT = 'snowlab lab: analyst runtime role';
CREATE ROLE IF NOT EXISTS {{P}}_OPS COMMENT = 'snowlab lab: operations-manager runtime role';
CREATE ROLE IF NOT EXISTS {{P}}_NOACCESS COMMENT = 'snowlab lab: negative-test role with no lab grants';
GRANT ROLE {{P}}_OWNER TO USER {{DEPLOY_USER}};
GRANT ROLE {{P}}_ANALYST TO USER {{RUNTIME_USER}};
GRANT ROLE {{P}}_OPS TO USER {{RUNTIME_USER}};
GRANT ROLE {{P}}_NOACCESS TO USER {{RUNTIME_USER}};
-- account-level privileges needed by the lab owner role (requires a role allowed to grant them)
GRANT CREATE DATABASE ON ACCOUNT TO ROLE {{P}}_OWNER;
GRANT CREATE WAREHOUSE ON ACCOUNT TO ROLE {{P}}_OWNER;
-- Cortex database roles (docs read 2026-11-28). CORTEX_USER is granted to PUBLIC by
-- default in many accounts; revoking it is account-wide and OUT OF SCOPE.
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_USER TO ROLE {{P}}_OWNER;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_AGENT_USER TO ROLE {{P}}_ANALYST;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_ANALYST_USER TO ROLE {{P}}_ANALYST;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_AGENT_USER TO ROLE {{P}}_OPS;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_ANALYST_USER TO ROLE {{P}}_OPS;
