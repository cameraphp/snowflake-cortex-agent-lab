"""S10 — CLI contract, exit codes, consent gate at the command boundary, action ledger
commands and live role scenarios (REQ-CLI-01, REQ-SEC-01..03, REQ-ACT-01..03, REQ-RPT-01).
No live connection: SnowflakeSession.open is replaced by a tripwire."""

import json

import pytest

from snowlab import cli, deploy, snowflake_sql

LIVE_ENV = {
    "SNOWLAB_ACCOUNT": "fictorg-labacct",
    "SNOWLAB_REGION_EXPECTED": "AWS_EU_CENTRAL_1",
    "SNOWLAB_PREFIX": "SNOWLAB",
    "SNOWLAB_USER": "SNOWLAB_RUNTIME",
    "SNOWLAB_PRIVATE_KEY_FILE": "C:/keys/k.p8",
    "SNOWLAB_PAT_FILE": "C:/keys/pat.txt",
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    import os

    for k in list(os.environ):
        if k.startswith("SNOWLAB_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("SNOWLAB_RUNTIME", str(tmp_path / "rt"))
    monkeypatch.setenv("SNOWLAB_ENV_FILE", str(tmp_path / "absent.env"))
    monkeypatch.setenv("SNOWLAB_EVIDENCE_DIR", str(tmp_path / "evidence"))

    def tripwire(*a, **k):
        raise AssertionError("a live Snowflake session was opened")

    monkeypatch.setattr(snowflake_sql.SnowflakeSession, "open", tripwire)
    return tmp_path


def run(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def live_env(monkeypatch):
    for k, v in LIVE_ENV.items():
        monkeypatch.setenv(k, v)


def test_fixtures_validate_and_usage_errors(capsys):
    code, out = run(capsys, "fixtures", "validate")
    assert code == 0 and out["ok"] is True
    with pytest.raises(SystemExit) as e:
        cli.main(["ask", "--mode", "nonsense"])
    assert e.value.code == 2


def test_ask_local_reference_returns_grounded_answer(capsys):
    code, out = run(capsys, "ask", "--mode", "local_reference", "--case", "EV-01")
    assert code == 0 and out["facts"]["on_time_percent"] == 69.2
    assert out["provider"] == "local_reference" and out["live_cortex_calls"] == 0
    code, _ = run(capsys, "ask", "--mode", "local_reference", "--case", "EV-99")
    assert code == 4


def test_live_ask_fails_closed_without_config_or_approval(capsys, monkeypatch):
    code, out = run(capsys, "ask", "--mode", "snowflake_live", "--case", "EV-01")
    assert code == 6 and out == {
        "state": "NOT_RUN",
        "reason": "LIVE_NOT_RUN",
        "detail": out["detail"],
        "exit_code": 6,
    }
    assert "facts" not in out and "text" not in out
    live_env(monkeypatch)
    code, out = run(
        capsys, "ask", "--mode", "snowflake_live", "--case", "EV-01", "--approve-plan", "0" * 64
    )
    assert code == 3 and out["reason"] == "LIVE_NOT_RUN"


def test_evaluate_local_writes_report_and_live_records_not_run(capsys, isolated):
    code, out = run(capsys, "evaluate", "--mode", "local_reference")
    assert code == 0 and out["summary"]["states"] == {"PASS": 18}
    assert out["summary"]["label"] == "local reference harness result — not Cortex accuracy"
    assert (isolated / "rt" / "reports").is_dir()
    code, out = run(capsys, "evaluate", "--mode", "snowflake_live", "--case-set", "pilot")
    assert code == 6 and out["summary"]["states"] == {"NOT_RUN": 8}
    assert out["summary"]["eligible"] == 0


def test_snowflake_plan_is_offline_and_reports_approvability(capsys, monkeypatch, isolated):
    code, out = run(capsys, "snowflake", "plan")
    assert code == 0 and out["approvable"] is False and "SNOWLAB_ACCOUNT" in out["missing"]
    live_env(monkeypatch)
    code, out = run(capsys, "snowflake", "plan")
    assert code == 0 and out["approvable"] is True and len(out["digest"]) == 64
    assert out["summary"]["caps"]["max_ai_requests"] == 8
    rendered = list((isolated / "rt" / "plan").glob("*.sql"))
    assert len(rendered) == 7 and "k.p8" not in json.dumps(out)


@pytest.mark.parametrize("sub", ["preflight", "deploy", "validate", "suspend"])
def test_snowflake_live_commands_refuse_before_connecting(capsys, monkeypatch, sub):
    code, out = run(capsys, "snowflake", sub)
    assert code == 6
    live_env(monkeypatch)
    code, out = run(capsys, "snowflake", sub)
    assert code == 3 and out["reason"] == "LIVE_NOT_RUN"
    code, out = run(capsys, "snowflake", sub, "--approve-plan", "f" * 64)
    assert code == 3


def test_action_commands_enforce_persona_binding_and_idempotency(capsys):
    code, p = run(
        capsys,
        "actions",
        "propose",
        "--shipment",
        "S-2014",
        "--tier",
        "carrier_inquiry",
        "--persona",
        "analyst",
    )
    assert code == 0 and p["state"] == "proposed"
    pid, digest = p["proposal_id"], p["binding_digest"]
    code, info = run(capsys, "actions", "inspect", pid)
    assert code == 0 and info["binding_digest"] == digest
    code, _ = run(
        capsys,
        "actions",
        "approve",
        pid,
        "--persona",
        "analyst",
        "--operator",
        "op1",
        "--binding-digest",
        digest,
    )
    assert code == 3
    code, _ = run(
        capsys,
        "actions",
        "approve",
        pid,
        "--persona",
        "operations_manager",
        "--operator",
        "op1",
        "--binding-digest",
        "0" * 64,
    )
    assert code == 5
    code, _ = run(
        capsys,
        "actions",
        "approve",
        pid,
        "--persona",
        "operations_manager",
        "--operator",
        "op1",
        "--binding-digest",
        digest,
    )
    assert code == 0
    code, r1 = run(capsys, "actions", "record", pid)
    code2, r2 = run(capsys, "actions", "record", pid)
    assert (code, code2) == (0, 0) and r1["record_id"] == r2["record_id"] and r2["idempotent"]
    assert "FICTIONAL" in r1["note"]
    code, _ = run(capsys, "actions", "inspect", "esc-missing")
    assert code == 4


def test_mcp_smoke_command(capsys):
    code, out = run(capsys, "mcp-smoke")
    assert code == 0 and out["ok"] is True


def test_report_writes_versioned_sanitized_summary(capsys, isolated):
    run(capsys, "evaluate", "--mode", "local_reference")
    code, out = run(capsys, "report")
    assert code == 0
    md = (isolated / "evidence" / out["files"][0]).read_text(encoding="utf-8")
    assert "LIVE_NOT_RUN" in md and "not Cortex accuracy" in md
    assert str(isolated) not in md and "C:\\Users" not in md


def test_live_role_scenarios_cover_denials_and_allowances():
    plan = deploy.build_plan(deploy.LiveConfig.from_env(LIVE_ENV))
    checks = snowflake_sql.role_checks(plan)
    expect = {(c["role"], c["target"]): c["expect"] for c in checks}
    assert expect[("SNOWLAB_ANALYST", "SNOWLAB_DB.RAW.SHIPMENT_OPS")] == "denied"
    assert expect[("SNOWLAB_ANALYST", "SNOWLAB_DB.OPS.V_SHIPMENT_OPS_RESTRICTED")] == "denied"
    assert expect[("SNOWLAB_OPS", "SNOWLAB_DB.OPS.V_SHIPMENT_OPS_RESTRICTED")] == "allowed"
    assert expect[("SNOWLAB_ANALYST", "SNOWLAB_DB.GOVERNED.V_SHIPMENTS")] == "allowed"
    assert expect[("SNOWLAB_NOACCESS", "SNOWLAB_DB.GOVERNED.V_SHIPMENTS")] == "denied"

    governed = {
        f"SNOWLAB_DB.GOVERNED.{v}"
        for v in (
            "V_SHIPMENTS",
            "V_ORDERS",
            "V_WAREHOUSES",
            "V_INVENTORY_RISK_BASE",
            "V_CARRIER_STATUS",
        )
    }
    grants = {
        "SNOWLAB_ANALYST": governed,  # models snowflake/03 grants
        "SNOWLAB_OPS": governed | {"SNOWLAB_DB.OPS.V_SHIPMENT_OPS_RESTRICTED"},
        "SNOWLAB_NOACCESS": set(),
    }

    class Fake:
        def __init__(self, role):
            self.role = role

        def query(self, sql, params=None):
            target = sql.split(" FROM ")[1]
            if target not in grants[self.role]:
                raise RuntimeError("Object does not exist or not authorized.")
            return [(1,)]

    results = snowflake_sql.run_role_checks(plan, lambda role: Fake(role))
    assert all(r["state"] == "PASS" for r in results), results
