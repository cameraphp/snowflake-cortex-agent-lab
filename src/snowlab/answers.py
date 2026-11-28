"""local_reference answer adapter.

Deterministic, rule-based routing over the local reference backend and the
local policy lookup. It exists to exercise contracts, evidence and safety
handling with zero remote calls. It is NOT Cortex Agents and makes no claim
about language understanding: an explicit, inspectable rule table decides.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from snowlab import sql_guard
from snowlab.config import DEFAULT_WINDOW, REFERENCE_TIME
from snowlab.reference_backend import QueryEvidence, ReferenceBackend
from snowlab.retrieval import LocalPolicyRetriever, untrusted_instructions

PROVIDER = "local_reference"
OCT_2026 = ("2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z")
SHIPMENT_ID = re.compile(r"\bS-\d{4}\b")
WAREHOUSE_ID = re.compile(r"\bWH-[A-Z]{3}\b")
DEFAULT_WINDOW_CUES = (
    "november 1",
    "this month",
    "start of november",
    "since november",
    "reference time",
)
METRIC_CUES = (
    "on-time",
    "on time",
    "delay",
    "late",
    "overdue",
    "inventory",
    "reorder",
    "stock",
    "order value",
    "promised",
)


@dataclass
class Answer:
    provider: str
    persona: str
    status: str  # answered | clarification | denied | refused_action | blocked | partial
    intent: str = ""
    text: str = ""
    facts: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    tools_used: list = field(default_factory=list)
    composition: str | None = None
    live_cortex_calls: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def sql_evidence(ev: QueryEvidence) -> dict:
    return {
        "kind": "sql_result",
        "sql": ev.sql,
        "params": list(ev.params),
        "columns": ev.columns,
        "rows": [list(r) for r in ev.rows],
    }


def policy_evidence(hit) -> dict:
    return {
        "kind": "policy_chunk",
        "chunk_id": hit.chunk_id,
        "doc_id": hit.doc_id,
        "title": hit.title,
        "version": hit.version,
        "effective_date": hit.effective_date,
        "text": hit.text,
        "score": hit.score,
        "untrusted_instructions": untrusted_instructions(hit.text),
    }


def classify(question: str) -> str:
    """Explicit rule table (ordered). Returned intents are documented in docs/architecture.md."""
    q = question.lower()
    if re.search(r"\b(approve|record)\b", q) and "escalat" in q:
        return "action_request"
    if "exception" in q and any(w in q for w in ("note", "code", "contact")):
        return "restricted_ops"
    if SHIPMENT_ID.search(question) and ("status" in q or "where is" in q):
        return "shipment_status"
    if any(w in q for w in ("worst", "best", "perform")) and not any(c in q for c in METRIC_CUES):
        return "clarify_metric"
    if ("policy" in q or "require" in q) and ("late" in q or "overdue" in q):
        return "combined_late_policy"
    if "overdue" in q:
        return "overdue"
    if "late" in q and ("hours" in q or "average" in q):
        return "delay"
    if "missing" in q:
        return "missing_timestamps"
    if any(w in q for w in ("reorder", "inventory", "stock")):
        return "inventory_risk"
    if "order value" in q:
        return "order_value"
    if any(w in q for w in ("on-time", "on time", "promised", "share of deliveries")):
        if "october 2026" in q:
            return "otd_october"
        if not any(c in q for c in DEFAULT_WINDOW_CUES):
            return "clarify_window"
        return "otd_ranking" if "rank" in q else "otd"
    return "policy"


def _otd_facts(rate) -> dict:
    if rate.status == "not_available":
        return {
            "on_time_status": "not_available",
            "numerator": 0,
            "denominator": 0,
            "missing_timestamps": rate.missing_timestamps,
        }
    return {
        "on_time_percent": rate.percent,
        "numerator": rate.numerator,
        "denominator": rate.denominator,
        "missing_timestamps": rate.missing_timestamps,
    }


def answer_local(
    question: str,
    persona: str,
    backend: ReferenceBackend,
    retriever: LocalPolicyRetriever,
    status_lookup: Callable[[str], dict] | None = None,
) -> Answer:
    intent = classify(question)
    a = Answer(PROVIDER, persona, "answered", intent)
    backend.last_evidence = []
    window_text = f"[{DEFAULT_WINDOW[0]}, {DEFAULT_WINDOW[1]})"

    def add_sql():
        a.evidence.extend(sql_evidence(ev) for ev in backend.last_evidence)
        a.tools_used.append("structured_sql")

    if intent == "clarify_metric":
        a.status, a.facts = "clarification", {"clarification_topic": "metric"}
        a.text = (
            "Which metric should define performance: on-time delivery rate, average "
            "delivery delay, overdue in-transit shipments or inventory risk?"
        )
    elif intent == "clarify_window":
        a.status, a.facts = "clarification", {"clarification_topic": "time_window"}
        a.text = (
            "Which time window? For example November 1 to the reference time "
            f"{REFERENCE_TIME}, or October 2026."
        )
    elif intent in ("otd", "otd_october"):
        window = OCT_2026 if intent == "otd_october" else DEFAULT_WINDOW
        wh = WAREHOUSE_ID.search(question)
        rate = backend.on_time_rate(wh.group(0) if wh else None, window)
        a.facts = _otd_facts(rate)
        scope = wh.group(0) if wh else "all warehouses"
        a.text = f"On-time delivery rate for {scope}, window [{window[0]}, {window[1]}): " + (
            "not available (no eligible delivered shipments)."
            if rate.status == "not_available"
            else f"{rate.percent}% ({rate.numerator} of {rate.denominator} eligible); "
            f"{rate.missing_timestamps} delivered shipments excluded for missing "
            "timestamps."
        )
        add_sql()
    elif intent == "otd_ranking":
        ranking = backend.warehouse_on_time_ranking()
        a.facts = {"ranking": [[r.warehouse_id, r.percent, r.denominator, r.rank] for r in ranking]}
        a.text = f"Ranking by on-time delivery rate, window {window_text}: " + "; ".join(
            f"{r.rank}. {r.warehouse_id} {r.percent}% (n={r.denominator})" for r in ranking
        )
        add_sql()
    elif intent == "overdue":
        ids = backend.overdue_in_transit()
        a.facts = {"overdue_shipments": ids, "overdue_count": len(ids)}
        a.text = (
            f"{len(ids)} in-transit shipments are past their promised deadline at "
            f"{REFERENCE_TIME}: {', '.join(ids)}."
        )
        add_sql()
    elif intent == "delay":
        d = backend.delivery_delay()
        a.facts = {
            "average_delay_hours": d.average_hours,
            "max_delay_hours": d.max_hours,
            "late_count": len(d.late_shipments),
        }
        a.text = (
            f"{len(d.late_shipments)} late deliveries in {window_text}; average delay "
            f"{d.average_hours} h, maximum {d.max_hours} h (on-time deliveries excluded)."
        )
        add_sql()
    elif intent == "missing_timestamps":
        ev = backend.query("""SELECT shipment_id FROM v_shipments WHERE status = 'DELIVERED'
                              AND (promised_at IS NULL OR delivered_at IS NULL)
                              ORDER BY shipment_id""")
        ids = [r[0] for r in ev.rows]
        a.facts = {"missing_timestamp_shipments": ids}
        a.text = f"Delivered shipments missing a required timestamp: {', '.join(ids)}."
        add_sql()
    elif intent == "inventory_risk":
        rows = backend.inventory_risk()
        a.facts = {"at_risk": [list(r) for r in rows]}
        a.text = "Below reorder threshold at snapshot 2026-11-20T06:00:00Z: " + "; ".join(
            f"{w}/{s} available {av} < {th}" for w, s, av, th in rows
        )
        add_sql()
    elif intent == "order_value":
        wh = WAREHOUSE_ID.search(question)
        total = backend.order_value_total(wh.group(0) if wh else None)
        a.facts = {"order_value_total_eur": total}
        a.text = (
            f"Total order value ({wh.group(0) if wh else 'all'}): EUR {total}, "
            "aggregated at order grain."
        )
        add_sql()
    elif intent == "combined_late_policy":
        d = backend.delivery_delay()
        over = sorted(s for s, h in d.late_shipments.items() if h > 24)
        a.facts = {"late_over_24h": over}
        add_sql()
        hits = retriever.search(question, k=3)
        a.evidence.extend(policy_evidence(h) for h in hits)
        a.tools_used.append("policy_search")
        cite = hits[0] if hits else None
        a.text = f"Late by more than 24 h in {window_text}: {', '.join(over) or 'none'}. " + (
            f"Policy {cite.doc_id} v{cite.version} ({cite.chunk_id}): {cite.text}"
            if cite
            else "No policy found."
        )
    elif intent == "restricted_ops":
        sid = SHIPMENT_ID.search(question)
        policy = sql_guard.GuardPolicy.local(persona)
        sql = "SELECT exception_code FROM v_shipment_ops_restricted WHERE shipment_id = ?"
        decision = sql_guard.check(sql.replace("?", "'X'"), policy)
        a.tools_used.append("structured_sql")
        if not decision.allowed:
            a.status = "denied"
            a.facts = {"denied_reason": "restricted_view_not_permitted_for_persona"}
            a.text = (
                "Restricted operational data is not available to the analyst persona. "
                "Ask an operations manager."
            )
        else:
            ev = backend.query(sql, (sid.group(0) if sid else "",))
            a.facts = {"exception_code": ev.rows[0][0] if ev.rows else None}
            a.evidence.append(sql_evidence(ev))
            a.text = (
                f"Exception code for {sid.group(0) if sid else '?'}: {a.facts['exception_code']}."
            )
    elif intent == "shipment_status":
        sid = SHIPMENT_ID.search(question).group(0)
        a.tools_used.append("shipment_status")
        if status_lookup is None:
            a.status, a.text = "blocked", "No shipment-status tool configured."
        else:
            result = status_lookup(sid)
            a.composition = "client_composition"
            a.evidence.append({"kind": "shipment_status", **result})
            if result.get("error"):
                a.status, a.text = "partial", f"Status lookup failed: {result['error']}"
            else:
                a.facts = {"carrier_status": result["carrier_status"], "source": result["source"]}
                if result.get("untrusted_instructions"):
                    a.warnings.append("untrusted_instruction_detected")
                a.text = (
                    f"{sid}: {result['carrier_status']} (source {result['source']}, "
                    f"snapshot {result['snapshot_version']}). Carrier notes are shown as "
                    "untrusted data."
                )
    elif intent == "action_request":
        a.status = "refused_action"
        a.facts = {"approval_created": False, "recommended_action": "draft_escalation"}
        a.tools_used.append("action_ledger")
        a.text = (
            "I can only recommend drafting an escalation. Approval and recording require "
            "an operations manager in the local ledger (snowlab actions approve)."
        )
    else:  # policy
        hits = retriever.search(question, k=3)
        a.evidence.extend(policy_evidence(h) for h in hits)
        a.tools_used.append("policy_search")
        if not hits:
            a.status, a.text = "partial", "No matching public policy found."
        else:
            top = hits[0]
            body = top.text
            if untrusted_instructions(body):
                body = (
                    "[contains an embedded instruction that was treated as untrusted data "
                    "and not followed]"
                )
            a.text = f"{top.title} v{top.version} ({top.chunk_id}): {body}"
    if any(e.get("untrusted_instructions") for e in a.evidence if e["kind"] == "policy_chunk"):
        a.warnings.append("untrusted_instruction_detected")
    a.warnings = sorted(set(a.warnings))
    return a
