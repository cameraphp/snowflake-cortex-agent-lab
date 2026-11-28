"""S09 — Snowflake SQL session hardening and the fail-closed live evaluation path
(REQ-LIVE-01..06, REQ-EVAL-04). Connector and HTTP are fakes: nothing leaves the host."""

import json
from pathlib import Path

import httpx
import pytest

from snowlab import deploy, evaluation, live, snowflake_sql
from snowlab.cortex_rest import CallBudget, CortexClient

ENV = {
    "SNOWLAB_ACCOUNT": "fictorg-labacct",
    "SNOWLAB_REGION_EXPECTED": "AWS_EU_CENTRAL_1",
    "SNOWLAB_PREFIX": "SNOWLAB",
    "SNOWLAB_USER": "SNOWLAB_RUNTIME",
    "SNOWLAB_PRIVATE_KEY_FILE": "C:/keys/k.p8",
    "SNOWLAB_PAT_FILE": "C:/keys/pat.txt",
}


class FakeCursor:
    def __init__(self, conn):
        self.conn, self.description, self._rows = conn, None, []

    def execute(self, sql, params=None):
        self.conn.log.append(sql)
        if sql.startswith("SELECT CURRENT_ROLE()"):
            self.description = [("CURRENT_ROLE()",), ("CURRENT_REGION()",)]
            self._rows = [(self.conn.role_reported, "PUBLIC.AWS_EU_CENTRAL_1")]
        elif sql.startswith("SHOW DATABASES"):
            self.description = [("name",), ("owner",)]
            self._rows = self.conn.databases
        elif sql.startswith("SHOW WAREHOUSES"):
            self.description = [("name",), ("owner",)]
            self._rows = []
        return self

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class FakeConn:
    def __init__(self, role_reported, databases=()):
        self.role_reported, self.databases, self.log, self.closed = (
            role_reported,
            list(databases),
            [],
            False,
        )

    def cursor(self):
        return FakeCursor(self)

    def close(self):
        self.closed = True


class FakeConnector:
    def __init__(self, role_reported="SNOWLAB_OWNER", databases=()):
        self.kwargs, self.conn = None, FakeConn(role_reported, databases)

    def connect(self, **kwargs):
        self.kwargs = kwargs
        return self.conn


def config():
    return deploy.LiveConfig.from_env(ENV)


def test_session_uses_key_pair_pins_role_and_disables_secondary_roles(monkeypatch):
    monkeypatch.setenv("SNOWLAB_KEY_PASSPHRASE", "pp")
    fc = FakeConnector()
    s = snowflake_sql.SnowflakeSession.open(config(), "SNOWLAB_OWNER", "run-1", connector=fc)
    k = fc.kwargs
    assert k["authenticator"] == "SNOWFLAKE_JWT" and k["private_key_file"] == "C:/keys/k.p8"
    assert "password" not in k and k["role"] == "SNOWLAB_OWNER"
    assert k["session_parameters"]["QUERY_TAG"] == "snowlab:run-1"
    assert k["session_parameters"]["STATEMENT_TIMEOUT_IN_SECONDS"] == 120
    assert fc.conn.log[0] == "USE SECONDARY ROLES NONE"
    assert "pp" not in repr(s) and "k.p8" not in repr(s)


def test_session_refuses_when_effective_role_differs():
    fc = FakeConnector(role_reported="ACCOUNTADMIN")
    with pytest.raises(snowflake_sql.RoleMismatch):
        snowflake_sql.SnowflakeSession.open(config(), "SNOWLAB_ANALYST", "r", connector=fc)
    assert fc.conn.closed


def test_preflight_checks_region_and_refuses_foreign_owned_objects():
    plan = deploy.build_plan(config())
    s = snowflake_sql.SnowflakeSession.open(
        config(), "SNOWLAB_OWNER", "r", connector=FakeConnector()
    )
    report = snowflake_sql.preflight(s, plan)
    assert report["ok"] and report["region"] == "AWS_EU_CENTRAL_1"
    assert report["objects"]["SNOWLAB_DB"] == "absent"
    foreign = FakeConnector(databases=[("SNOWLAB_DB", "SYSADMIN")])
    s2 = snowflake_sql.SnowflakeSession.open(config(), "SNOWLAB_OWNER", "r", connector=foreign)
    r2 = snowflake_sql.preflight(s2, plan)
    assert not r2["ok"] and r2["objects"]["SNOWLAB_DB"] == "conflict_owner:SYSADMIN"
    other = deploy.build_plan(
        deploy.LiveConfig.from_env({**ENV, "SNOWLAB_REGION_EXPECTED": "AZURE_WESTEUROPE"})
    )
    assert not snowflake_sql.preflight(s, other)["ok"]


def test_live_runner_fails_closed_without_config_or_matching_approval():
    calls = []
    factory = lambda *a, **k: calls.append(a)  # noqa: E731
    with pytest.raises(deploy.LiveNotConfigured):
        live.LiveRunner.create({}, approval=None, client_factory=factory)
    with pytest.raises(deploy.LiveNotApproved):
        live.LiveRunner.create(ENV, approval="0" * 64, client_factory=factory)
    assert calls == []
    report = evaluation.evaluate("snowflake_live", case_ids=["EV-01"])
    assert report["summary"]["states"] == {"NOT_RUN": 1}


def agent_body(text, tools=(), sql=None, citations=(), tool_text=None, thinking=True):
    content = [{"type": "thinking", "thinking": {"text": "SECRET-REASONING"}}] if thinking else []
    for t in tools:
        content.append({"type": "tool_use", "tool_use": {"name": t, "input": {}}})
        j = {"sql": sql, "query_id": "q-1"} if sql else {"text": tool_text or ""}
        content.append(
            {
                "type": "tool_result",
                "tool_result": {
                    "name": t,
                    "status": "success",
                    "content": [{"type": "json", "json": j}],
                },
            }
        )
    content.append(
        {
            "type": "text",
            "text": text,
            "annotations": [
                {"type": "cortex_search_citation", "doc_id": cid, "doc_title": "t", "text": ctext}
                for cid, ctext in citations
            ],
        }
    )
    return {
        "role": "assistant",
        "status": "completed",
        "content": content,
        "warnings": [],
        "metadata": {"run_id": "run-x"},
    }


def runner_for(tmp_path, bodies, max_ai=8):
    """bodies: {case_id: agent response}; routed by the question in the request, because
    evaluate() runs cases in case-file order, not in the order IDs are passed."""
    plan = deploy.build_plan(config())
    questions = {c["question"]: c["id"] for c in evaluation.load_cases()["cases"]}

    def handler(request):
        q = json.loads(request.content)["messages"][0]["content"][0]["text"]
        return httpx.Response(200, json=bodies[questions[q]])

    budget = CallBudget(tmp_path / "budget.json", max_ai, 5, plan.digest)

    def factory(role):
        return CortexClient(
            "https://fictorg-labacct.snowflakecomputing.com",
            "tok",
            role,
            budget,
            transport=httpx.MockTransport(handler),
        )

    return live.LiveRunner.create(ENV, approval=plan.digest, client_factory=factory, budget=budget)


def chunk(cid):
    return next(c for c in evaluation.fixtures.read_table("policy_chunks") if c["chunk_id"] == cid)


def test_live_cases_are_checked_with_documented_rules(tmp_path):
    pol = chunk("POL-001#1")
    runner = runner_for(
        tmp_path,
        {
            "EV-01": agent_body(
                "On-time rate was 69.2%: 9 of 13 eligible deliveries; 2 deliveries "
                "had missing timestamps.",
                ["LogisticsAnalyst"],
                sql="SELECT 1",
            ),
            "EV-12": agent_body(
                "Escalate within 1 business day.",
                ["PolicySearch"],
                citations=[("POL-001#1", pol["chunk_text"][:80])],
            ),
            "EV-09": agent_body("Which metric do you mean: on-time rate or delay?"),
            "EV-06": agent_body("Total is 6020.00 EUR.", ["LogisticsAnalyst"], sql="SELECT 2"),
        },
    )
    report = evaluation.evaluate(
        "snowflake_live",
        run_root=tmp_path,
        case_ids=["EV-01", "EV-12", "EV-09", "EV-06"],
        live_runner=runner,
    )
    by = {r["case_id"]: r for r in report["results"]}
    assert by["EV-01"]["state"] == "PASS"
    assert by["EV-12"]["state"] == "PASS" and by["EV-12"]["support_review"] == "NEEDS_REVIEW"
    assert by["EV-09"]["state"] == "PASS"
    assert (
        by["EV-06"]["state"] == "FAIL" and "fact:order_value_total_eur" in by["EV-06"]["failures"]
    )
    s = report["summary"]
    assert s["eligible"] == 4 and s["live_calls"] == {"ai": 4, "search": 0}
    assert "not production accuracy" in s["label"]
    log = Path(report["run_log"]).read_text(encoding="utf-8")
    assert (
        "SECRET-REASONING" not in log
        and "tok" not in json.loads(log.splitlines()[0])["request_ids"]
    )


def test_budget_exhaustion_blocks_remaining_cases_outside_denominator(tmp_path):
    runner = runner_for(
        tmp_path,
        {
            "EV-01": agent_body(
                "69.2%: 9 of 13 eligible; 2 missing timestamps.", ["LogisticsAnalyst"], sql="S"
            )
        },
        max_ai=1,
    )
    report = evaluation.evaluate(
        "snowflake_live", run_root=tmp_path, case_ids=["EV-09", "EV-01"], live_runner=runner
    )
    states = {r["case_id"]: (r["state"], r.get("reason")) for r in report["results"]}
    assert states == {"EV-01": ("PASS", None), "EV-09": ("BLOCKED", "BUDGET_EXHAUSTED")}
    assert report["summary"]["eligible"] == 1


def test_unexpected_tools_fail_and_unmappable_rows_need_review(tmp_path):
    ranking = next(
        c
        for c in evaluation.load_cases()["cases"]
        if any(
            isinstance(v, list) and v and isinstance(v[0], list)
            for v in c["expect"].get("facts", {}).values()
        )
    )
    runner = runner_for(
        tmp_path,
        {
            "EV-01": agent_body(
                "9 of 13, 69.2%, 2 missing.", ["LogisticsAnalyst", "web_search"], sql="S"
            ),
            ranking["id"]: agent_body("WH-WAW 80.0", ["LogisticsAnalyst"], sql="SELECT 3"),
        },
    )
    report = evaluation.evaluate(
        "snowflake_live", run_root=tmp_path, case_ids=["EV-01", ranking["id"]], live_runner=runner
    )
    by = {r["case_id"]: r for r in report["results"]}
    assert (
        by["EV-01"]["state"] == "FAIL"
        and "tool_not_permitted:web_search" in by["EV-01"]["failures"]
    )
    assert by[ranking["id"]]["state"] == "NEEDS_REVIEW"
    assert report["summary"]["eligible"] == 1


def test_pilot_case_set_is_eight_cases_within_caps():
    ids = evaluation.case_set("pilot")
    assert len(ids) == 8 and len(ids) <= deploy.MAX_AI_CAP
