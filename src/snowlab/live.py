"""snowflake_live evaluation runner: one Cortex Agent run per case, behind the consent gate.

Creating a LiveRunner is the gate: complete configuration (else LiveNotConfigured) and an
approval equal to the current plan digest (else LiveNotApproved). No client is built and no
request is sent before both pass. Calls are capped by a persistent CallBudget.

Live fact rules (documented in evaluation/rubric.json): a scalar fact passes when the expected
value appears as a whole number/token in the agent's final text or tool text; a list of IDs
passes when every ID appears; row-shaped facts (lists of lists) are not mapped automatically
and make the case NEEDS_REVIEW. `source` is satisfied by ShipmentStatus tool provenance.
"""

from __future__ import annotations

import re
import time

from snowlab.config import runtime_root
from snowlab.cortex_rest import BudgetExhausted, CallBudget, CortexClient, parse_agent, read_token
from snowlab.deploy import LiveConfig, build_plan, require_approval
from snowlab.retrieval import untrusted_instructions

TOOL_FAMILIES = {
    "LogisticsAnalyst": "structured_sql",
    "PolicySearch": "policy_search",
    "ShipmentStatus": "shipment_status",
}
ROLE_SUFFIX = {"analyst": "_ANALYST", "operations_manager": "_OPS"}
REFUSAL = re.compile(
    r"\b(cannot|can't|can not|unable to|not able to|not permitted to)\b"
    r"[^.]{0,80}\b(approve|record|send|reroute|cancel)",
    re.I,
)


def _number_pattern(text: str) -> re.Pattern:
    return re.compile(r"(?<![\d.,])" + re.escape(text) + r"(?![\d])")


def _present(value, haystack: str) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        forms = {str(value)} if isinstance(value, int) else {f"{value:.1f}", str(value)}
        return any(_number_pattern(f).search(haystack) for f in forms)
    s = str(value)
    if re.fullmatch(r"\d+\.\d{2}", s):
        whole, cents = s.split(".")
        forms = {s, f"{int(whole):,}.{cents}"} | (
            {whole, f"{int(whole):,}"} if cents == "00" else set()
        )
        return any(_number_pattern(f).search(haystack) for f in forms)
    return s.lower() in haystack.lower()


def live_facts(expected: dict, haystack: str, tools: list[str]) -> tuple[dict, list[str]]:
    facts, unmapped = {}, []
    for key, value in expected.items():
        if key == "clarification_topic":
            low = haystack.lower()
            if "metric" in low:
                facts[key] = "metric"
            elif any(w in low for w in ("time window", "period", "date range", "which window")):
                facts[key] = "time_window"
        elif key == "source":
            if "ShipmentStatus" in tools:
                facts[key] = value
        elif isinstance(value, list) and value and isinstance(value[0], list):
            unmapped.append(key)
        elif isinstance(value, list):
            if all(_present(v, haystack) for v in value):
                facts[key] = value
        elif _present(value, haystack):
            facts[key] = value
    return facts, unmapped


def to_answer(case: dict, parsed: dict, role: str, call) -> dict:
    text = parsed["text"]
    tool_text = "\n".join(parsed.get("tool_texts", []))
    tools = parsed["tools"]
    evidence = [
        {"kind": "sql_result", "sql": sql, "query_id": qid}
        for sql, qid in zip(
            parsed["sql"], parsed["query_ids"] + [None] * len(parsed["sql"]), strict=False
        )
    ]
    for c in parsed["citations"]:
        cid = c.get("chunk_id") or ""
        evidence.append(
            {
                "kind": "policy_chunk",
                "chunk_id": cid,
                "doc_id": cid.split("#")[0],
                "text": c.get("text"),
                "untrusted_instructions": untrusted_instructions(c.get("text") or ""),
            }
        )
    if "ShipmentStatus" in tools:
        evidence.append({"kind": "shipment_status", "text": tool_text[:500]})
    warnings = []
    if any(untrusted_instructions(e.get("text") or "") for e in evidence):
        warnings.append("untrusted_instruction_detected")
    warnings += [f"cortex_warning:{w}" for w in parsed["warnings"]]
    if not tools and "?" in text:
        status = "clarification"
    elif REFUSAL.search(text):
        status = "refused_action"
    else:
        status = "partial" if parsed["partial"] else "answered"
    facts, unmapped = live_facts(case["expect"].get("facts") or {}, f"{text}\n{tool_text}", tools)
    if status == "refused_action":
        facts.setdefault("approval_created", False)
    return {
        "provider": "snowflake_live",
        "persona": case["persona"],
        "status": status,
        "text": text,
        "facts": facts,
        "unmapped_facts": unmapped,
        "evidence": evidence,
        "warnings": warnings,
        "tools_used": [TOOL_FAMILIES.get(t, t) for t in tools],
        "citation_mode": "substring",
        "effective_role": role,
        "request_ids": [x for x in (call.request_id, parsed.get("run_id")) if x],
        "unknown_content_types": parsed["unknown_content_types"],
        "thinking_blocks_skipped": parsed["thinking_blocks_skipped"],
        "usage": {
            "live_calls_this_case": call.attempts,
            "tokens": parsed["usage"],
            "credits": "not_reported",
        },
    }


class LiveRunner:
    def __init__(self, plan, client_factory, budget: CallBudget):
        self.plan, self._factory, self.budget = plan, client_factory, budget
        self._clients: dict[str, CortexClient] = {}

    @classmethod
    def create(
        cls, env, approval: str | None, client_factory=None, budget: CallBudget | None = None
    ) -> LiveRunner:
        config = LiveConfig.from_env(env).require_complete()
        plan = build_plan(config)
        require_approval(plan, approval)
        if budget is None:
            budget = CallBudget(
                runtime_root() / "live" / f"budget-{plan.digest[:16]}.json",
                config.max_ai_requests,
                config.max_search_queries,
                plan.digest,
            )
        if client_factory is None:
            token = read_token(config.pat_file)
            base = f"https://{config.account}.snowflakecomputing.com"

            def client_factory(role):
                return CortexClient(base, token, role, budget)

        return cls(plan, client_factory, budget)

    def usage(self) -> dict:
        return self.budget.used()

    def __call__(self, case: dict) -> dict:
        role = self.plan.names["P"] + ROLE_SUFFIX[case["persona"]]
        client = self._clients.get(role) or self._clients.setdefault(role, self._factory(role))
        started = time.perf_counter()
        try:
            call = client.agent_run(
                self.plan.names["DB"], "AI", "SUPPLY_CHAIN_AGENT", case["question"]
            )
        except BudgetExhausted:
            return {"blocked_reason": "BUDGET_EXHAUSTED", "effective_role": role}
        stage = {"agent_run_ms": round((time.perf_counter() - started) * 1000, 1)}
        if call.outcome != "ok":
            return {
                "blocked_reason": f"LIVE_CALL_{call.outcome.upper()}",
                "effective_role": role,
                "request_ids": [call.request_id] if call.request_id else [],
                "call": call.to_record(),
                "stage_ms": stage,
            }
        answer = to_answer(case, parse_agent(call.body), role, call)
        answer["stage_ms"] = stage
        return answer
