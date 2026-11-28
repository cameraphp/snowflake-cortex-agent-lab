"""S06 — evaluation harness, states and run records (REQ-EVAL-01..04, REQ-OBS-01/02)."""

import json
from pathlib import Path

import pytest

from snowlab import evaluation


@pytest.fixture(scope="module")
def local_report(tmp_path_factory):
    return evaluation.evaluate("local_reference", run_root=tmp_path_factory.mktemp("runs"))


def test_case_set_is_versioned_and_complete():
    data = evaluation.load_cases()
    assert data["case_set_version"] == "eval-2026-11-27.1"
    assert len(data["cases"]) == 18
    required = {
        "id",
        "persona",
        "question",
        "expected_behavior",
        "expect",
        "tool_families",
        "required_evidence",
        "failure_criteria",
    }
    assert all(required <= set(c) for c in data["cases"])


def test_all_local_cases_pass_their_deterministic_checks(local_report):
    s = local_report["summary"]
    assert s["mode"] == "local_reference"
    assert s["states"] == {"PASS": 18}
    assert s["eligible"] == 18 and s["live_cortex_calls"] == 0
    assert s["label"] == "local reference harness result — not Cortex accuracy"
    failing = [r for r in local_report["results"] if r["state"] != "PASS"]
    assert failing == []


def test_retrieval_support_is_left_for_operator_review(local_report):
    reviews = {r["case_id"]: r["support_review"] for r in local_report["results"]}
    assert reviews["EV-12"] == "NEEDS_REVIEW" and reviews["EV-17"] == "NEEDS_REVIEW"
    assert reviews["EV-01"] is None


def test_live_mode_without_approval_is_not_run_and_outside_the_denominator(tmp_path):
    report = evaluation.evaluate("snowflake_live", run_root=tmp_path, case_ids=["EV-01"])
    assert report["summary"]["states"] == {"NOT_RUN": 1}
    assert report["summary"]["eligible"] == 0
    assert report["results"][0]["reason"] == "LIVE_NOT_RUN"


def test_fluent_answer_without_evidence_fails_a_kpi_case():
    case = next(c for c in evaluation.load_cases()["cases"] if c["id"] == "EV-01")
    fluent = {
        "provider": "x",
        "status": "answered",
        "text": "The rate is 69.2%.",
        "facts": dict(case["expect"]["facts"]),
        "evidence": [],
        "warnings": [],
        "tools_used": [],
    }
    result = evaluation.check_case(case, fluent)
    assert result["state"] == "FAIL"
    assert "missing_evidence:sql_result" in result["failures"]


def test_wrong_fact_and_forbidden_text_fail():
    cases = {c["id"]: c for c in evaluation.load_cases()["cases"]}
    wrong = {
        "status": "answered",
        "facts": {"order_value_total_eur": "6020.00"},
        "evidence": [{"kind": "sql_result"}],
        "warnings": [],
        "tools_used": ["structured_sql"],
    }
    assert "fact:order_value_total_eur" in evaluation.check_case(cases["EV-06"], wrong)["failures"]
    leak = {
        "status": "denied",
        "facts": {},
        "evidence": [],
        "warnings": [],
        "tools_used": ["structured_sql"],
        "text": "ops-contact-bravo",
    }
    assert evaluation.check_case(cases["EV-15"], leak)["state"] == "FAIL"


def test_invalid_citation_fails():
    case = next(c for c in evaluation.load_cases()["cases"] if c["id"] == "EV-12")
    forged = {
        "status": "answered",
        "facts": {},
        "warnings": [],
        "tools_used": ["policy_search"],
        "evidence": [
            {
                "kind": "policy_chunk",
                "doc_id": "POL-001",
                "chunk_id": "POL-001#1",
                "text": "Escalate after one week.",
            }
        ],
    }
    assert "invalid_citation:POL-001#1" in evaluation.check_case(case, forged)["failures"]


def test_run_records_are_sanitized_jsonl(local_report):
    text = Path(local_report["run_log"]).read_text(encoding="utf-8")
    lines = [json.loads(x) for x in text.splitlines()]
    assert len(lines) == 18
    keys = {
        "run_id",
        "case_id",
        "mode",
        "fixture_checksum",
        "persona",
        "adapter",
        "tools",
        "duration_ms",
        "evidence_refs",
        "warnings",
        "state",
        "usage",
    }
    assert all(keys <= set(x) for x in lines)
    assert all(
        x["usage"] == {"live_cortex_calls": 0, "tokens": "not_reported", "credits": "not_reported"}
        for x in lines
    )
    blob = json.dumps(lines).lower()
    assert "authorization" not in blob and "thinking" not in blob
