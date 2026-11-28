"""Paths and frozen lab constants."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
SNOWFLAKE_DIR = PROJECT_ROOT / "snowflake"
EVAL_DIR = PROJECT_ROOT / "evaluation"
SPEC_VERSION = "2026-11-27.1"


def definitions() -> dict:
    return json.loads((DATA_DIR / "definitions.json").read_text(encoding="utf-8"))


REFERENCE_TIME = definitions()["reference_time"]
DEFAULT_WINDOW = (
    definitions()["default_window"]["start"],
    definitions()["default_window"]["end_exclusive"],
)
DEFINITIONS_VERSION = definitions()["definitions_version"]


def runtime_root() -> Path:
    root = Path(os.environ.get("SNOWLAB_RUNTIME", PROJECT_ROOT / ".lab-runtime"))
    root.mkdir(parents=True, exist_ok=True)
    return root


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
