"""S07 — deployment rendering, plan, consent gate and idempotent load (REQ-SQL-02,
REQ-LIVE-01/04/05). The Snowflake session is a fake: no account is contacted."""

import re

import pytest

from snowlab import deploy

ENV = {
    "SNOWLAB_ACCOUNT": "fictorg-labacct",
    "SNOWLAB_REGION_EXPECTED": "AWS_EU_CENTRAL_1",
    "SNOWLAB_PREFIX": "SNOWLAB",
    "SNOWLAB_USER": "SNOWLAB_RUNTIME",
    "SNOWLAB_PRIVATE_KEY_FILE": "C:/keys/never-read.p8",
    "SNOWLAB_PAT_FILE": "C:/keys/pat.txt",
}


def config(**over):
    return deploy.LiveConfig.from_env({**ENV, **over})


@pytest.mark.parametrize("bad", ["snowlab", "SNOW-LAB", "X" * 41, "SNOWLAB;DROP", "1LAB", ""])
def test_identifiers_are_validated_before_substitution(bad):
    with pytest.raises(deploy.InvalidIdentifier):
        deploy.validate_identifier(bad)


def test_rendered_sql_is_complete_ordered_and_non_destructive():
    plan = deploy.build_plan(config())
    files = [s.file for s in plan.statements]
    assert files == sorted(files)
    assert files[0].startswith("00_") and "09_cleanup_plan.sql" not in files
    text = "\n".join(s.sql for s in plan.statements)
    assert "{{" not in text
    assert not re.search(r"CREATE\s+OR\s+REPLACE", text, re.I)
    assert not re.search(r"\bDROP\b", text, re.I)
    agent = [s for s in plan.statements if "CREATE AGENT" in s.sql]
    assert len(agent) == 1 and "tool_not_accessible: reject" in agent[0].sql
    assert "SNOWLAB_DB.AI.SUPPLY_CHAIN_SV" in agent[0].sql


def test_bootstrap_statements_are_separated_from_runtime_deployment():
    plan = deploy.build_plan(config())
    boot = [s for s in plan.statements if s.file.startswith("00_")]
    rest = [s for s in plan.statements if not s.file.startswith("00_")]
    assert all(s.role == "BOOTSTRAP" for s in boot)
    assert all(s.role == "SNOWLAB_OWNER" for s in rest)
    assert not any("GRANT" in s.sql and "TO ROLE PUBLIC" in s.sql.upper() for s in plan.statements)
    assert not any("FUTURE" in s.sql.upper() for s in plan.statements)


def test_plan_lists_objects_caps_and_a_digest_that_changes_with_caps():
    p1 = deploy.build_plan(config())
    summary = p1.summary()
    assert summary["account"] == "fictorg-labacct" and summary["prefix"] == "SNOWLAB"
    assert {
        "SNOWLAB_DB",
        "SNOWLAB_WH",
        "SNOWLAB_ANALYST",
        "SNOWLAB_DB.AI.SUPPLY_CHAIN_AGENT",
        "SNOWLAB_DB.AI.PUBLIC_POLICY_SEARCH",
        "SNOWLAB_DB.AI.SUPPLY_CHAIN_SV",
    } <= set(summary["objects"])
    assert summary["caps"] == {"max_ai_requests": 8, "max_search_queries": 5, "max_retries": 1}
    assert "never-read.p8" not in str(summary) and "pat.txt" not in str(summary)
    p2 = deploy.build_plan(config(SNOWLAB_MAX_AI_REQUESTS="6"))
    assert p1.digest != p2.digest
    with pytest.raises(deploy.InvalidConfig):
        deploy.build_plan(config(SNOWLAB_MAX_AI_REQUESTS="9"))


def test_live_mode_fails_closed():
    with pytest.raises(deploy.LiveNotConfigured):
        deploy.LiveConfig.from_env({}).require_complete()
    plan = deploy.build_plan(config())
    with pytest.raises(deploy.LiveNotApproved):
        deploy.require_approval(plan, approval=None)
    with pytest.raises(deploy.LiveNotApproved):
        deploy.require_approval(plan, approval="0" * 64)
    deploy.require_approval(plan, approval=plan.digest)


class FakeSession:
    def __init__(self, existing_checksums=()):
        self.receipts = list(existing_checksums)
        self.inserted: dict[str, int] = {}
        self.statements: list[str] = []

    def query(self, sql, params=()):
        self.statements.append(sql)
        if "FROM SNOWLAB_DB.RAW.LOAD_RECEIPTS" in sql:
            return [(c,) for c in self.receipts]
        return []

    def executemany(self, sql, rows):
        table = sql.split("INSERT INTO ")[1].split(" ")[0]
        self.inserted[table] = self.inserted.get(table, 0) + len(rows)

    def execute(self, sql, params=()):
        self.statements.append(sql)
        if "INSERT INTO SNOWLAB_DB.RAW.LOAD_RECEIPTS" in sql:
            self.receipts.append(params[0])

    def transaction(self):
        import contextlib

        return contextlib.nullcontext()


def test_fixture_load_is_idempotent_and_conflicts_are_refused():
    plan = deploy.build_plan(config())
    s = FakeSession()
    first = deploy.load_fixture(s, plan)
    assert first["action"] == "loaded"
    assert s.inserted["SNOWLAB_DB.RAW.SHIPMENTS"] == 24
    assert s.inserted["SNOWLAB_DB.RAW.CARRIER_STATUS"] == 6
    assert all("%s" in st or "?" not in st for st in s.statements)
    again = deploy.load_fixture(s, plan)
    assert again["action"] == "skipped_same_checksum"
    assert s.inserted["SNOWLAB_DB.RAW.SHIPMENTS"] == 24
    with pytest.raises(deploy.Conflict):
        deploy.load_fixture(FakeSession(existing_checksums=["f" * 64]), plan)


def test_suspend_records_already_suspended_instead_of_failing():
    plan = deploy.build_plan(config())

    class Suspended(FakeSession):
        def execute(self, sql, params=()):
            if "ALTER WAREHOUSE" in sql:
                raise RuntimeError("Invalid state. Warehouse 'SNOWLAB_WH' cannot be suspended.")

    results = deploy.suspend(Suspended(), plan)
    assert {r["object"]: r["result"] for r in results} == {
        "SNOWLAB_DB.AI.PUBLIC_POLICY_SEARCH": "suspended",
        "SNOWLAB_WH": "already_suspended",
    }
