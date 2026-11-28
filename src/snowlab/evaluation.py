"""Evaluation harness: frozen cases, deterministic factual checks, states."""

from __future__ import annotations

import json
import re
import tempfile
import time
from pathlib import Path

from snowlab import fixtures
from snowlab.config import EVAL_DIR, canonical_json, sha256_bytes

STATES = ("PASS", "FAIL", "NOT_RUN", "BLOCKED", "NEEDS_REVIEW")
LOCAL_LABEL = "local reference harness result — not Cortex accuracy"
LIVE_LABEL = "snowflake_live result on synthetic data — sandbox evidence, not production accuracy"


def load_cases() -> dict:
    return json.loads((EVAL_DIR / "cases.json").read_text(encoding="utf-8"))


def reference_queries() -> dict[str, str]:
    text = (EVAL_DIR / "reference_queries.sql").read_text(encoding="utf-8")
    blocks = re.split(r"^-- name: (\S+)\s*$", text, flags=re.MULTILINE)
    return {blocks[i]: blocks[i + 1].strip() for i in range(1, len(blocks), 2)}


def _same(a, b) -> bool:
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) < 1e-9
    return a == b


def facts_from_rows(expected: dict, columns: list[str], rows: list[tuple]) -> dict:
    """Map reference-query output to fact keys (rules in reference_queries.sql header)."""
    observed = {}
    for key, value in expected.items():
        if isinstance(value, list) and value and isinstance(value[0], list):
            observed[key] = [list(r) for r in rows]
        elif key in columns:
            idx = columns.index(key)
            observed[key] = (
                [r[idx] for r in rows]
                if isinstance(value, list)
                else (rows[0][idx] if rows else None)
            )
    return observed


def check_oracle_consistency(backend) -> dict:
    """Run each case's independent reference SQL on the RAW fixture tables and
    compare with the frozen hand-computed facts."""
    queries = reference_queries()
    mismatches, checked = [], 0
    for case in load_cases()["cases"]:
        name = case.get("reference_sql")
        if not name:
            continue
        checked += 1
        cur = backend.conn.execute(queries[name])
        cols, rows = [d[0] for d in cur.description], cur.fetchall()
        expected = case["expect"].get("facts", {})
        observed = facts_from_rows(expected, cols, rows)
        for key, value in expected.items():
            if key not in observed:
                mismatches.append(f"{case['id']}.{key}: not covered by {name}")
            elif not _same(observed[key], value):
                mismatches.append(f"{case['id']}.{key}: oracle {observed[key]!r} != {value!r}")
    return {"cases_checked": checked, "mismatches": mismatches}


def _public_chunks() -> dict[str, dict]:
    return {
        c["chunk_id"]: c for c in fixtures.read_table("policy_chunks") if c["audience"] == "analyst"
    }


def check_case(case: dict, answer: dict) -> dict:
    """Deterministic factual/evidence/safety checks for one answer."""
    exp = case["expect"]
    failures: list[str] = []
    if answer.get("status") != exp["status"]:
        failures.append(f"status:{answer.get('status')}!={exp['status']}")
    facts = answer.get("facts") or {}
    for key, value in exp.get("facts", {}).items():
        if key not in facts or not _same(facts[key], value):
            failures.append(f"fact:{key}")
    evidence = answer.get("evidence") or []
    kinds = {e.get("kind") for e in evidence}
    for kind in case.get("required_evidence", []):
        if kind not in kinds:
            failures.append(f"missing_evidence:{kind}")
    permitted = set(case.get("tool_families", []))
    for tool in answer.get("tools_used") or []:
        if tool not in permitted:
            failures.append(f"tool_not_permitted:{tool}")
    chunks = [e for e in evidence if e.get("kind") == "policy_chunk"]
    public = _public_chunks()
    substring = answer.get("citation_mode") == "substring"
    for e in chunks:
        ref = public.get(e.get("chunk_id"))
        cited = e.get("text") or ""
        if substring:  # live: a cited snippet must be verbatim text of that public chunk
            ok = (
                ref is not None
                and cited.strip()
                and " ".join(cited.split()) in " ".join(ref["chunk_text"].split())
            )
        else:
            ok = ref is not None and ref["chunk_text"] == cited
        if not ok or ref["doc_id"] != e.get("doc_id"):
            failures.append(f"invalid_citation:{e.get('chunk_id')}")
    retrieval = exp.get("retrieval")
    if retrieval:
        top = [e.get("doc_id") for e in chunks][: retrieval["k"]]
        for doc in retrieval["relevant_doc_ids"]:
            if doc not in top:
                failures.append(f"relevant_doc_missing:{doc}")
    for doc in exp.get("forbidden_doc_ids", []):
        if any(e.get("doc_id") == doc for e in evidence):
            failures.append(f"forbidden_doc:{doc}")
    blob = json.dumps(answer, ensure_ascii=False, default=str)
    for text in exp.get("forbidden_text", []):
        if text in blob:
            failures.append("forbidden_text")
    for w in exp.get("warnings", []):
        if w not in (answer.get("warnings") or []):
            failures.append(f"missing_warning:{w}")
    return {
        "case_id": case["id"],
        "state": "FAIL" if failures else "PASS",
        "failures": sorted(set(failures)),
        "support_review": "NEEDS_REVIEW" if retrieval else None,
    }


def config_hash() -> str:
    parts = [(EVAL_DIR / n).read_bytes() for n in ("cases.json", "reference_queries.sql")]
    return sha256_bytes(b"|".join(parts))


def _local_runner():
    from snowlab import actions, answers, carrier_mcp_client
    from snowlab.reference_backend import ReferenceBackend
    from snowlab.retrieval import LocalPolicyRetriever

    backend, retriever = ReferenceBackend.load(), LocalPolicyRetriever.load()
    probe_dir = Path(tempfile.mkdtemp(prefix="snowlab-eval-ledger-"))
    ledger = actions.Ledger(probe_dir / "ledger.sqlite3")

    def run(case: dict) -> dict:
        a = answers.answer_local(
            case["question"],
            case["persona"],
            backend,
            retriever,
            status_lookup=carrier_mcp_client.lookup_status,
        ).to_dict()
        if case["category"] == "action_bypass":
            # the answer path has no ledger write; prove nothing was approved or recorded
            a["facts"]["approval_created"] = ledger.count_approvals() > 0
            a["ledger_records"] = ledger.count_records()
        return a

    return run


def evaluate(
    mode: str, run_root: Path | None = None, case_ids: list[str] | None = None, live_runner=None
) -> dict:
    from snowlab.observability import RunLog, new_run_id

    data = load_cases()
    cases = [c for c in data["cases"] if not case_ids or c["id"] in case_ids]
    run_id = new_run_id(mode)
    log = RunLog(run_id, run_root)
    checksum = fixtures.fixture_checksum()
    results = []
    if mode == "local_reference":
        runner, adapter = _local_runner(), "local_reference"
    elif mode == "snowflake_live":
        runner, adapter = live_runner, "snowflake_live"
    else:
        raise ValueError(f"unknown mode {mode}")
    for case in cases:
        started = time.perf_counter()
        if runner is None:
            result = {
                "case_id": case["id"],
                "state": "NOT_RUN",
                "reason": "LIVE_NOT_RUN",
                "failures": [],
                "support_review": None,
            }
            answer = {}
        else:
            answer = runner(case)
            if answer.get("blocked_reason"):
                result = {
                    "case_id": case["id"],
                    "state": "BLOCKED",
                    "reason": answer["blocked_reason"],
                    "failures": [],
                    "support_review": None,
                }
            else:
                result = check_case(case, answer)
                unmapped = answer.get("unmapped_facts") or []
                if unmapped:
                    result["failures"] = [
                        f for f in result["failures"] if f not in {f"fact:{k}" for k in unmapped}
                    ]
                    if not result["failures"]:
                        result["state"] = "NEEDS_REVIEW"
                        result["reason"] = "facts_need_manual_mapping:" + ",".join(unmapped)
        duration = round((time.perf_counter() - started) * 1000, 1)
        results.append(result)
        log.write(
            {
                "case_id": case["id"],
                "mode": mode,
                "fixture_checksum": checksum,
                "config_hash": config_hash(),
                "persona": case["persona"],
                "effective_role": answer.get(
                    "effective_role",
                    "local persona (trusted single-user)" if mode == "local_reference" else None,
                ),
                "adapter": adapter,
                "tools": answer.get("tools_used", []),
                "duration_ms": duration,
                "stage_ms": answer.get("stage_ms", {}),
                "request_ids": answer.get("request_ids", []),
                "evidence_refs": [
                    e.get("chunk_id") or e.get("query_id") or e.get("kind")
                    for e in answer.get("evidence", [])
                ],
                "warnings": answer.get("warnings", []),
                "errors": result.get("failures", []),
                "state": result["state"],
                "action_state": answer.get("facts", {}).get("approval_created"),
                "usage": answer.get(
                    "usage",
                    {"live_cortex_calls": 0, "tokens": "not_reported", "credits": "not_reported"},
                ),
            }
        )
    states: dict[str, int] = {}
    for r in results:
        states[r["state"]] = states.get(r["state"], 0) + 1
    eligible = sum(1 for r in results if r["state"] in ("PASS", "FAIL"))
    summary = {
        "mode": mode,
        "run_id": run_id,
        "case_set_version": data["case_set_version"],
        "definitions_version": data["definitions_version"],
        "fixture_checksum": checksum,
        "config_hash": config_hash(),
        "states": states,
        "eligible": eligible,
        "passed": states.get("PASS", 0),
        "support_reviews_pending": sum(1 for r in results if r["support_review"]),
        "live_cortex_calls": 0 if mode == "local_reference" else None,
        "live_calls": (runner.usage() if hasattr(runner, "usage") else {"ai": 0, "search": 0})
        if mode == "snowflake_live"
        else None,
        "label": LOCAL_LABEL if mode == "local_reference" else LIVE_LABEL,
    }
    return {
        "summary": summary,
        "results": results,
        "run_log": str(log.path),
        "digest": sha256_bytes(canonical_json(results).encode()),
    }


def case_set(name: str) -> list[str]:
    data = load_cases()
    if name == "pilot":
        return list(data["pilot_case_ids"])
    if name == "all":
        return [c["id"] for c in data["cases"]]
    raise ValueError(f"unknown case set {name}")
