"""Cortex REST adapter: Analyst message, Search query and Agent run (non-streaming).

Every attempt reserves budget *before* it is sent, so retries and unknown outcomes
(timeouts, dropped connections) always count. At most one retry, only for HTTP 429/503.
The token is held privately and never placed in results, records or reprs.
Thinking blocks in Agent responses are counted and discarded, never stored.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

RETRYABLE = {429, 503}
SAFE_PATH = re.compile(r"^[A-Za-z0-9_]{1,255}$")


class BudgetExhausted(Exception):
    """Exit 3: the plan's call cap would be exceeded."""


class BudgetMismatch(Exception):
    """Exit 5: an existing budget file belongs to a different plan digest."""


class TokenUnavailable(Exception):
    """Exit 6: PAT file missing or empty."""


def read_token(path) -> str:
    p = Path(path)
    if not p.is_file():
        raise TokenUnavailable("PAT file not found (path not printed)")
    token = p.read_text(encoding="utf-8").strip()
    if not token:
        raise TokenUnavailable("PAT file is empty")
    return token


class CallBudget:
    """Persistent per-plan counters: survives separate CLI invocations of one pilot."""

    def __init__(self, path, max_ai: int, max_search: int, plan_digest: str):
        self.path, self.max_ai, self.max_search = Path(path), max_ai, max_search
        self.plan_digest = plan_digest
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("plan_digest") != plan_digest:
                raise BudgetMismatch("budget file belongs to another plan; archive it first")
            self._used = {"ai": int(data["ai"]), "search": int(data["search"])}
        else:
            self._used = {"ai": 0, "search": 0}
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "plan_digest": self.plan_digest,
                    **self._used,
                    "max_ai": self.max_ai,
                    "max_search": self.max_search,
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        os.replace(tmp, self.path)

    def cap(self, kind: str) -> int:
        return self.max_ai if kind == "ai" else self.max_search

    def remaining(self, kind: str) -> int:
        return self.cap(kind) - self._used[kind]

    def reserve(self, kind: str) -> None:
        if self.remaining(kind) <= 0:
            raise BudgetExhausted(f"{kind} cap {self.cap(kind)} reached")
        self._used[kind] += 1
        self._save()

    def used(self) -> dict[str, int]:
        return dict(self._used)


@dataclass
class CallResult:
    kind: str
    endpoint: str
    outcome: str  # ok | http_error | unknown
    status: int | None
    attempts: int
    body: dict | None = None
    note: str = ""
    request_id: str | None = None
    attempt_log: list = field(default_factory=list)

    def to_record(self) -> dict:
        rec = asdict(self)
        rec.pop("body")
        return rec


class CortexClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        role: str,
        budget: CallBudget,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 90.0,
    ):
        self._token = token
        self.role, self.budget = role, budget
        self._http = httpx.Client(
            base_url=base_url, transport=transport, timeout=httpx.Timeout(timeout_s, connect=10.0)
        )

    def __repr__(self) -> str:
        return f"CortexClient(role={self.role!r}, budget={self.budget.used()})"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
            "X-Snowflake-Role": self.role,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "[redacted]")[:300]

    def _post(self, kind: str, path: str, body: dict) -> CallResult:
        res = CallResult(kind, path, "unknown", None, 0)
        while True:
            self.budget.reserve(kind)  # raises before anything is sent
            res.attempts += 1
            try:
                r = self._http.post(path, json=body, headers=self._headers())
            except httpx.HTTPError as exc:
                res.outcome, res.status = "unknown", None
                res.note = f"{type(exc).__name__}: outcome unknown; counted, not retried"
                res.attempt_log.append({"attempt": res.attempts, "error": type(exc).__name__})
                return res
            res.status = r.status_code
            res.request_id = r.headers.get("x-snowflake-request-id")
            res.attempt_log.append({"attempt": res.attempts, "status": r.status_code})
            if r.status_code == 200:
                try:
                    res.body = r.json()
                except ValueError:
                    res.outcome, res.note = "unknown", "non-JSON 200 response"
                    return res
                res.outcome = "ok"
                res.request_id = res.body.get("request_id") or res.request_id
                return res
            res.outcome, res.note = "http_error", self._scrub(r.text)
            if r.status_code not in RETRYABLE or res.attempts >= 2:
                return res
            if self.budget.remaining(kind) <= 0:
                res.note = f"retryable {r.status_code}; no retry: budget exhausted"
                return res

    def analyst_message(self, question: str, semantic_view: str) -> CallResult:
        body = {
            "messages": [{"role": "user", "content": [{"type": "text", "text": question}]}],
            "semantic_view": semantic_view,
            "stream": False,
        }
        return self._post("ai", "/api/v2/cortex/analyst/message", body)

    def search_query(
        self, db: str, schema: str, service: str, query: str, columns: list[str], limit: int
    ) -> CallResult:
        for part in (db, schema, service):
            if not SAFE_PATH.match(part):
                raise ValueError("unsafe path segment")
        path = f"/api/v2/databases/{db}/schemas/{schema}/cortex-search-services/{service}:query"
        return self._post("search", path, {"query": query, "columns": columns, "limit": limit})

    def agent_run(self, db: str, schema: str, agent: str, question: str) -> CallResult:
        for part in (db, schema, agent):
            if not SAFE_PATH.match(part):
                raise ValueError("unsafe path segment")
        body = {
            "messages": [{"role": "user", "content": [{"type": "text", "text": question}]}],
            "stream": False,
        }
        return self._post("ai", f"/api/v2/databases/{db}/schemas/{schema}/agents/{agent}:run", body)

    def close(self) -> None:
        self._http.close()


def _warnings(body: dict) -> list[str]:
    return [
        w.get("message", str(w)) if isinstance(w, dict) else str(w)
        for w in body.get("warnings") or []
    ]


def parse_analyst(body: dict) -> dict:
    out = {
        "request_id": body.get("request_id"),
        "text": [],
        "sql": None,
        "suggestions": [],
        "verified_query_used": None,
        "warnings": _warnings(body),
        "unknown_content_types": [],
    }
    for item in (body.get("message") or {}).get("content") or []:
        t = item.get("type")
        if t == "text":
            out["text"].append(item.get("text", ""))
        elif t == "sql":
            out["sql"] = item.get("statement")
            out["verified_query_used"] = (item.get("confidence") or {}).get("verified_query_used")
        elif t in ("suggestion", "suggestions"):
            out["suggestions"].extend(item.get("suggestions") or [])
        else:
            out["unknown_content_types"].append(t)
    out["text"] = "\n".join(out["text"])
    return out


def _tool_json(result: dict) -> list[dict]:
    items = []
    for c in result.get("content") or []:
        if isinstance(c, dict) and isinstance(c.get("json"), dict):
            items.append(c["json"])
    return items


def parse_agent(body: dict) -> dict:
    out = {
        "run_id": (body.get("metadata") or {}).get("run_id"),
        "status": body.get("status"),
        "text": [],
        "tools": [],
        "tool_results": [],
        "sql": [],
        "query_ids": [],
        "citations": [],
        "tool_texts": [],
        "warnings": _warnings(body),
        "unknown_content_types": [],
        "thinking_blocks_skipped": 0,
    }
    for item in body.get("content") or []:
        t = item.get("type")
        if t == "thinking":
            out["thinking_blocks_skipped"] += 1  # never stored
        elif t == "text":
            out["text"].append(item.get("text", ""))
            for a in item.get("annotations") or []:
                if a.get("type") == "cortex_search_citation":
                    out["citations"].append(
                        {
                            "chunk_id": a.get("doc_id"),
                            "title": a.get("doc_title"),
                            "text": a.get("text"),
                        }
                    )
        elif t == "tool_use":
            name = (item.get("tool_use") or {}).get("name")
            if name and name not in out["tools"]:
                out["tools"].append(name)
        elif t == "tool_result":
            tr = item.get("tool_result") or {}
            out["tool_results"].append({"name": tr.get("name"), "status": tr.get("status")})
            for c in tr.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "text" and c.get("text"):
                    out["tool_texts"].append(str(c["text"])[:2000])
            for j in _tool_json(tr):
                if j.get("text"):
                    out["tool_texts"].append(str(j["text"])[:2000])
                if j.get("sql"):
                    out["sql"].append(j["sql"])
                if j.get("query_id"):
                    out["query_ids"].append(j["query_id"])
        else:
            out["unknown_content_types"].append(t)
    out["text"] = "\n".join(out["text"])
    usage = {"input_tokens": 0, "output_tokens": 0}
    tokens = ((body.get("metadata") or {}).get("usage") or {}).get("tokens_consumed") or []
    for tc in tokens:
        usage["input_tokens"] += int((tc.get("input_tokens") or {}).get("total") or 0)
        usage["output_tokens"] += int((tc.get("output_tokens") or {}).get("total") or 0)
    out["usage"] = usage if tokens else "not_reported"
    out["partial"] = bool(out["warnings"]) or out["status"] not in (None, "completed", "success")
    return out
