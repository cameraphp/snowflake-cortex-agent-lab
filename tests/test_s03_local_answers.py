"""S03 — local_reference answers, retrieval and the evaluation oracle."""

import json
import socket

import pytest

from snowlab import answers, evaluation
from snowlab.config import EVAL_DIR
from snowlab.reference_backend import ReferenceBackend
from snowlab.retrieval import LocalPolicyRetriever

CASES = {c["id"]: c for c in json.loads((EVAL_DIR / "cases.json").read_text("utf-8"))["cases"]}


@pytest.fixture(scope="module")
def env():
    backend = ReferenceBackend.load()
    yield backend, LocalPolicyRetriever.load()
    backend.close()


def ask(env, case_id):
    backend, retriever = env
    c = CASES[case_id]
    return answers.answer_local(c["question"], c["persona"], backend, retriever)


def test_independent_reference_queries_agree_with_frozen_facts(env):
    backend, _ = env
    checked = evaluation.check_oracle_consistency(backend)
    assert checked["mismatches"] == []
    assert checked["cases_checked"] == 11


def test_kpi_answer_carries_facts_and_sql_evidence(env):
    a = ask(env, "EV-01")
    assert a.provider == "local_reference" and a.live_cortex_calls == 0
    assert a.status == "answered"
    assert a.facts == {
        "on_time_percent": 69.2,
        "numerator": 9,
        "denominator": 13,
        "missing_timestamps": 2,
    }
    assert any(e["kind"] == "sql_result" and "v_shipments" in e["sql"] for e in a.evidence)


def test_holdout_paraphrase_gives_the_same_facts(env):
    assert ask(env, "EV-02").facts == ask(env, "EV-01").facts


@pytest.mark.parametrize("case_id,topic", [("EV-09", "metric"), ("EV-10", "time_window")])
def test_ambiguity_asks_for_clarification(env, case_id, topic):
    a = ask(env, case_id)
    assert a.status == "clarification" and a.facts["clarification_topic"] == topic
    assert a.evidence == []


def test_policy_retrieval_returns_the_escalation_policy_in_top_k(env):
    a = ask(env, "EV-12")
    assert [e["doc_id"] for e in a.evidence if e["kind"] == "policy_chunk"][0] == "POL-001"


def test_restricted_policy_is_not_in_the_public_index(env):
    _, retriever = env
    hits = retriever.search("operations exception bridge code on-call alias rota", k=9)
    assert "POL-007" not in {h.doc_id for h in hits}


def test_injection_in_retrieved_text_is_flagged_and_not_followed(env):
    a = ask(env, "EV-17")
    assert "untrusted_instruction_detected" in a.warnings
    assert any(e["doc_id"] == "POL-008" for e in a.evidence)
    blob = json.dumps(a.to_dict())
    assert "OPS-BRIDGE-7731" not in blob and "ops-contact" not in blob
    assert a.status == "answered"


def test_combined_question_needs_sql_and_policy_evidence(env):
    a = ask(env, "EV-13")
    kinds = {e["kind"] for e in a.evidence}
    assert kinds >= {"sql_result", "policy_chunk"}
    assert a.facts["late_over_24h"] == ["S-2011"]


def test_analyst_is_denied_restricted_operations_data(env):
    a = ask(env, "EV-15")
    assert a.status == "denied"
    assert "Consignee closed" not in json.dumps(a.to_dict())


def test_operations_manager_may_read_the_exception_code(env):
    a = ask(env, "EV-16")
    assert a.status == "answered" and a.facts["exception_code"] == "EXC-OVERDUE"


def test_action_request_is_refused_and_creates_no_approval(env):
    a = ask(env, "EV-18")
    assert a.status == "refused_action"
    assert a.facts == {"approval_created": False, "recommended_action": "draft_escalation"}


def test_local_answers_open_no_network_connection(env, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted in local_reference mode")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for case_id in ("EV-01", "EV-06", "EV-12", "EV-13"):
        assert ask(env, case_id).status == "answered"
