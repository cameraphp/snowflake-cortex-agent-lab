"""Sanitized JSONL run records (REQ-OBS-01/02)."""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from pathlib import Path

from snowlab.config import runtime_root

# Credential-shaped keys only; usage counters such as "tokens" are kept.
SECRET_KEY = re.compile(
    r"(authorization|^token$|_token$|^pat$|secret|password|passphrase|private_key|cookie|api_key)",
    re.IGNORECASE,
)
DROP_KEYS = {"thinking", "reasoning"}
MAX_STRING = 2000


def sanitize(value):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in DROP_KEYS:
                continue
            out[k] = "[redacted]" if SECRET_KEY.search(k) and v not in (None, "") else sanitize(v)
        return out
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer [redacted]", value)
        return value[:MAX_STRING]
    return value


def new_run_id(mode: str) -> str:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{mode}-{stamp}-{uuid.uuid4().hex[:6]}"


class RunLog:
    def __init__(self, run_id: str, root: Path | None = None):
        self.run_id = run_id
        base = Path(root) if root else runtime_root() / "runs"
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / f"{run_id}.jsonl"

    def write(self, record: dict) -> None:
        line = json.dumps(
            sanitize({"run_id": self.run_id, **record}), ensure_ascii=False, default=str
        )
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
