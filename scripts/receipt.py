"""Run a command and keep a short, sanitized TDD/validation receipt.

Usage: python scripts/receipt.py <receipt-id> -- <command> [args...]

Writes evidence/receipts/<receipt-id>.txt with the UTC time, the command, the
exit code and the last lines of output. Project-root and home paths are
replaced with <PROJECT> and <HOME>. Receipts are process evidence written
during the build, not independent certification of test-first chronology.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP_LINES = 40


def _variants(path: str) -> list[str]:
    return sorted(
        {path, path.replace("\\", "/"), path.replace("\\", "\\\\")}, key=len, reverse=True
    )


def sanitize(text: str) -> str:
    for marker, path in (("<PROJECT>", str(ROOT)), ("<HOME>", str(Path.home()))):
        for variant in _variants(path):
            text = text.replace(variant, marker)
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] != "--":
        print(__doc__)
        return 2
    receipt_id, cmd = argv[0], argv[2:]
    if not re.fullmatch(r"[A-Za-z0-9._-]+", receipt_id):
        print("invalid receipt id")
        return 2
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    exe = Path(cmd[0])
    if not exe.is_absolute() and (ROOT / exe).exists():
        cmd = [str(ROOT / exe), *cmd[1:]]
    proc = subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env
    )
    lines = sanitize((proc.stdout or "") + (proc.stderr or "")).rstrip().splitlines()[-KEEP_LINES:]
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    shown = cmd[1:] if cmd and cmd[0].endswith("python.exe") else cmd
    body = [
        f"receipt: {receipt_id}",
        f"utc: {now}",
        f"command: {' '.join(shown)}",
        f"exit_code: {proc.returncode}",
        "--- output (tail) ---",
        *lines,
        "",
    ]
    dest = ROOT / "evidence" / "receipts" / f"{receipt_id}.txt"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        print(f"refusing to overwrite existing receipt {dest.name}")
        return 5
    dest.write_text("\n".join(body), encoding="utf-8", newline="\n")
    print(f"{receipt_id}: exit {proc.returncode}")
    for ln in [ln for ln in lines if ln.strip()][-3:]:
        print("  " + ln)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
