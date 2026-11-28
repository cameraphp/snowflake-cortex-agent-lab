"""S08 — Cortex REST adapter contracts (REQ-LIVE-02/03/06, REQ-OBS-02).
All HTTP goes to httpx.MockTransport: no Snowflake host is contacted."""

import json

import httpx
import pytest

from snowlab import cortex_rest as cr

TOKEN = "pat-secret-value-never-logged"


def make_client(tmp_path, handler, max_ai=8, max_search=5):
    budget = cr.CallBudget(
        tmp_path / "budget.json", max_ai=max_ai, max_search=max_search, plan_digest="d" * 64
    )
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    client = cr.CortexClient(
        "https://fictorg-labacct.snowflakecomputing.com",
        TOKEN,
        role="SNOWLAB_ANALYST",
        budget=budget,
        transport=httpx.MockTransport(wrapped),
    )
    return client, seen, budget


def ok(body):
    return lambda request: httpx.Response(200, json=body)


ANALYST_BODY = {
    "request_id": "req-a1",
    "message": {
        "role": "analyst",
        "content": [
            {"type": "text", "text": "This is the on-time rate."},
            {"type": "sql", "statement": "SELECT 1", "confidence": {"verified_query_used": None}},
            {"type": "suggestion", "suggestions": ["Try by warehouse"]},
            {"type": "mystery", "x": 1},
        ],
    },
    "warnings": [{"message": "semantic view truncated"}],
}


def test_requests_pin_role_auth_type_and_paths(tmp_path):
    client, seen, _ = make_client(tmp_path, ok(ANALYST_BODY))
    client.analyst_message("What is OTD?", "SNOWLAB_DB.AI.SUPPLY_CHAIN_SV")
    client.search_query("SNOWLAB_DB", "AI", "PUBLIC_POLICY_SEARCH", "escalation", ["CHUNK_ID"], 3)
    client.agent_run("SNOWLAB_DB", "AI", "SUPPLY_CHAIN_AGENT", "What is OTD?")
    paths = [r.url.path for r in seen]
    assert paths == [
        "/api/v2/cortex/analyst/message",
        "/api/v2/databases/SNOWLAB_DB/schemas/AI/cortex-search-services/PUBLIC_POLICY_SEARCH:query",
        "/api/v2/databases/SNOWLAB_DB/schemas/AI/agents/SUPPLY_CHAIN_AGENT:run",
    ]
    for r in seen:
        assert r.headers["Authorization"] == f"Bearer {TOKEN}"
        assert r.headers["X-Snowflake-Authorization-Token-Type"] == "PROGRAMMATIC_ACCESS_TOKEN"
        assert r.headers["X-Snowflake-Role"] == "SNOWLAB_ANALYST"
        assert r.headers["Accept"] == "application/json"
    bodies = [json.loads(r.content) for r in seen]
    assert bodies[0]["semantic_view"] == "SNOWLAB_DB.AI.SUPPLY_CHAIN_SV" and not bodies[0]["stream"]
    assert bodies[1]["limit"] == 3
    assert bodies[2]["stream"] is False


def test_budget_caps_are_enforced_before_sending_and_persist(tmp_path):
    client, seen, budget = make_client(tmp_path, ok(ANALYST_BODY), max_ai=2, max_search=1)
    client.analyst_message("q", "SV")
    client.agent_run("D", "S", "A", "q")
    with pytest.raises(cr.BudgetExhausted):
        client.analyst_message("q", "SV")
    client.search_query("D", "S", "X", "q", ["C"], 1)
    with pytest.raises(cr.BudgetExhausted):
        client.search_query("D", "S", "X", "q", ["C"], 1)
    assert len(seen) == 3
    again = cr.CallBudget(tmp_path / "budget.json", max_ai=2, max_search=1, plan_digest="d" * 64)
    assert again.used() == {"ai": 2, "search": 1}
    with pytest.raises(cr.BudgetExhausted):
        again.reserve("ai")
    with pytest.raises(cr.BudgetMismatch):
        cr.CallBudget(tmp_path / "budget.json", max_ai=2, max_search=1, plan_digest="e" * 64)


def test_one_retry_only_for_retryable_status_and_every_attempt_counts(tmp_path):
    replies = iter([httpx.Response(429), httpx.Response(200, json=ANALYST_BODY)])
    client, seen, budget = make_client(tmp_path, lambda r: next(replies))
    res = client.analyst_message("q", "SV")
    assert res.outcome == "ok" and res.attempts == 2 and budget.used()["ai"] == 2

    replies2 = iter([httpx.Response(503), httpx.Response(503), httpx.Response(200)])
    client2, seen2, _ = make_client(tmp_path / "b", lambda r: next(replies2))
    res2 = client2.analyst_message("q", "SV")
    assert res2.outcome == "http_error" and res2.status == 503 and res2.attempts == 2

    client3, seen3, _ = make_client(tmp_path / "c", lambda r: httpx.Response(400, json={}))
    assert client3.analyst_message("q", "SV").attempts == 1


def test_timeouts_are_unknown_outcomes_counted_and_not_retried(tmp_path):
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    client, seen, budget = make_client(tmp_path, boom)
    res = client.agent_run("D", "S", "A", "q")
    assert res.outcome == "unknown" and res.attempts == 1 and budget.used()["ai"] == 1


def test_no_retry_when_budget_has_no_room(tmp_path):
    client, seen, budget = make_client(tmp_path, lambda r: httpx.Response(429), max_ai=1)
    res = client.analyst_message("q", "SV")
    assert res.attempts == 1 and res.outcome == "http_error" and "budget" in res.note


def test_parse_analyst_extracts_sql_warnings_and_unknown_types():
    p = cr.parse_analyst(ANALYST_BODY)
    assert p["sql"] == "SELECT 1" and p["request_id"] == "req-a1"
    assert p["suggestions"] == ["Try by warehouse"]
    assert p["warnings"] == ["semantic view truncated"]
    assert p["unknown_content_types"] == ["mystery"]


AGENT_BODY = {
    "role": "assistant",
    "status": "completed",
    "content": [
        {"type": "thinking", "thinking": {"text": "PRIVATE CHAIN OF THOUGHT"}},
        {
            "type": "tool_use",
            "tool_use": {
                "tool_use_id": "t1",
                "name": "LogisticsAnalyst",
                "input": {"query": "otd"},
            },
        },
        {
            "type": "tool_result",
            "tool_result": {
                "tool_use_id": "t1",
                "name": "LogisticsAnalyst",
                "status": "success",
                "content": [
                    {
                        "type": "json",
                        "json": {"sql": "SELECT 9, 13", "query_id": "01b-q1", "text": "ok"},
                    }
                ],
            },
        },
        {
            "type": "text",
            "text": "OTD is 69.2% (9/13).",
            "annotations": [
                {
                    "type": "cortex_search_citation",
                    "doc_id": "POL-001#1",
                    "doc_title": "Delay",
                    "text": "chunk text",
                }
            ],
        },
        {"type": "chart", "chart": {}},
    ],
    "warnings": [{"message": "tool not accessible"}],
    "metadata": {
        "run_id": "run-1",
        "usage": {
            "tokens_consumed": [
                {"model_name": "m", "input_tokens": {"total": 10}, "output_tokens": {"total": 5}}
            ]
        },
    },
}


def test_parse_agent_skips_thinking_and_marks_warnings_partial():
    p = cr.parse_agent(AGENT_BODY)
    assert "PRIVATE CHAIN OF THOUGHT" not in json.dumps(p)
    assert p["text"] == "OTD is 69.2% (9/13)."
    assert p["tools"] == ["LogisticsAnalyst"]
    assert p["sql"] == ["SELECT 9, 13"] and p["query_ids"] == ["01b-q1"]
    assert p["citations"] == [{"chunk_id": "POL-001#1", "title": "Delay", "text": "chunk text"}]
    assert p["warnings"] == ["tool not accessible"] and p["partial"] is True
    assert p["unknown_content_types"] == ["chart"] and p["thinking_blocks_skipped"] == 1
    assert p["run_id"] == "run-1" and p["usage"] == {"input_tokens": 10, "output_tokens": 5}


def test_token_is_loaded_from_file_and_never_appears_in_results(tmp_path):
    with pytest.raises(cr.TokenUnavailable):
        cr.read_token(tmp_path / "missing.txt")
    f = tmp_path / "pat.txt"
    f.write_text(TOKEN + "\n", encoding="utf-8")
    assert cr.read_token(f) == TOKEN
    client, _, _ = make_client(tmp_path, lambda r: httpx.Response(500, text=f"echo {TOKEN}"))
    res = client.analyst_message("q", "SV")
    assert TOKEN not in json.dumps(res.to_record()) and TOKEN not in repr(client)
