"""Sanitized, versioned evidence summary (REQ-RPT-01). Never overwrites a summary."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

from snowlab.config import PROJECT_ROOT, runtime_root

REMOTE_MCP_STATUS = "BLOCKED_PREREQUISITE"
MANUAL_STATUS = "UNVERIFIED (manual CoWork / Cortex Code steps not executed)"


def evidence_dir() -> Path:
    d = Path(os.environ.get("SNOWLAB_EVIDENCE_DIR", PROJECT_ROOT / "evidence" / "local"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _latest(mode: str) -> dict | None:
    reports = sorted((runtime_root() / "reports").glob(f"{mode}-*.json"))
    return json.loads(reports[-1].read_text(encoding="utf-8")) if reports else None


def _receipts() -> list[tuple[str, str]]:
    out = []
    for f in sorted((PROJECT_ROOT / "evidence" / "receipts").glob("*.txt")):
        status = next(
            (ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.startswith("exit_code")),
            "exit_code: ?",
        )
        out.append((f.stem, status))
    return out


def _free_name(d: Path, stem: str) -> str:
    n, name = 1, stem
    while (d / f"{name}.md").exists() or (d / f"{name}.json").exists():
        n += 1
        name = f"{stem}-{n}"
    return name


def write_summary() -> list[str]:
    local, live = _latest("local_reference"), _latest("snowflake_live")
    d = evidence_dir()
    version = (local or {}).get("summary", {}).get("case_set_version", "no-local-run")
    name = _free_name(d, f"evidence-{version}-{dt.date.today():%Y%m%d}")
    lines = [
        f"# snowlab evidence summary ({name})",
        "",
        "Sanitized: no paths, credentials, account identifiers or hidden reasoning.",
        "",
    ]
    data: dict = {"name": name, "remote_mcp": REMOTE_MCP_STATUS, "manual": MANUAL_STATUS}
    if local:
        s = local["summary"]
        data["local"] = {
            k: s[k]
            for k in (
                "run_id",
                "states",
                "eligible",
                "label",
                "fixture_checksum",
                "definitions_version",
                "support_reviews_pending",
            )
        }
        lines += [
            "## Local reference harness",
            "",
            f"- Label: **{s['label']}**",
            f"- States: {s['states']} (eligible {s['eligible']})",
            f"- Run: `{s['run_id']}`; fixture checksum `{s['fixture_checksum'][:16]}…`;"
            f" definitions `{s['definitions_version']}`",
            f"- Support reviews pending (manual): {s['support_reviews_pending']}",
            "",
            "| Case | State | Support review | Failures |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {r['case_id']} | {r['state']} | {r.get('support_review') or '—'} | "
            f"{', '.join(r.get('failures') or []) or '—'} |"
            for r in local["results"]
        ]
    else:
        lines += ["## Local reference harness", "", "No local evaluation report found."]
    lines += ["", "## Snowflake live", ""]
    executed = live and live["summary"].get("eligible", 0) > 0
    if executed:
        s = live["summary"]
        data["live"] = {
            k: s.get(k) for k in ("run_id", "states", "eligible", "label", "live_calls")
        }
        lines += [
            f"- Label: **{s['label']}**",
            f"- States: {s['states']}",
            f"- Eligible (executed PASS/FAIL only): {s['eligible']}",
            f"- Calls used: {s.get('live_calls')}",
        ]
    else:
        data["live"] = "LIVE_NOT_RUN"
        lines += [
            "**LIVE_NOT_RUN** — no approved sandbox run. Local 18/18 is a local reference "
            "harness result, not Cortex accuracy."
        ]
    lines += [
        "",
        "## Other gates",
        "",
        f"- Remote MCP connector: **{REMOTE_MCP_STATUS}**",
        f"- CoWork / Cortex Code: **{MANUAL_STATUS}**",
        "",
        "## TDD receipts",
        "",
    ]
    lines += [f"- `{stem}` — {status}" for stem, status in _receipts()]
    (d / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (d / f"{name}.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return [f"{name}.md", f"{name}.json"]
