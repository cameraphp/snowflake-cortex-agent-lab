"""Fixture loading and explicit integrity validation.

Snowflake does not enforce declared primary/foreign keys on ordinary tables,
so the same checks run here (locally) and as SQL in snowflake/07_validation.sql.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from snowlab.config import DATA_DIR

TABLE_FILES = {
    "warehouses": "warehouses.csv",
    "orders": "orders.csv",
    "shipments": "shipments.csv",
    "skus": "skus.csv",
    "inventory_snapshot": "inventory_snapshot.csv",
    "shipment_ops": "shipment_ops.csv",
    "policy_chunks": "policy_chunks.csv",
}
EXTRA_FILES = ("carrier_status_snapshot.json", "definitions.json")
STATUSES = {"DELIVERED", "IN_TRANSIT", "CANCELLED"}
AUDIENCES = {"analyst", "operations"}


@dataclass
class ValidationReport:
    ok: bool
    counts: dict[str, int]
    checksum: str
    problems: list[str] = field(default_factory=list)


def read_table(name: str, data_dir: Path = DATA_DIR) -> list[dict[str, str | None]]:
    """Rows as dicts; empty CSV cells become None (SQL NULL)."""
    with (data_dir / TABLE_FILES[name]).open(encoding="utf-8", newline="") as fh:
        return [{k: (v if v != "" else None) for k, v in row.items()} for row in csv.DictReader(fh)]


def fixture_checksum(data_dir: Path = DATA_DIR) -> str:
    h = hashlib.sha256()
    for name in sorted([*TABLE_FILES.values(), *EXTRA_FILES]):
        path = data_dir / name
        if path.exists():
            h.update(f"{name}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


def _unique(rows, key, table, problems) -> set:
    seen: set = set()
    for r in rows:
        k = tuple(r[c] for c in key) if isinstance(key, tuple) else r[key]
        if k in seen:
            problems.append(f"{table}: duplicate key {k}")
        seen.add(k)
    return seen


def _refs(rows, col, valid, table, problems) -> None:
    for r in rows:
        if r[col] not in valid:
            problems.append(f"{table}.{col}: dangling reference {r[col]}")


def validate(data_dir: Path = DATA_DIR) -> ValidationReport:
    t = {name: read_table(name, data_dir) for name in TABLE_FILES}
    problems: list[str] = []
    wh = _unique(t["warehouses"], "warehouse_id", "warehouses", problems)
    orders = _unique(t["orders"], "order_id", "orders", problems)
    ships = _unique(t["shipments"], "shipment_id", "shipments", problems)
    skus = _unique(t["skus"], "sku_id", "skus", problems)
    _unique(
        t["inventory_snapshot"],
        ("snapshot_at", "warehouse_id", "sku_id"),
        "inventory_snapshot",
        problems,
    )
    _unique(t["shipment_ops"], "shipment_id", "shipment_ops", problems)
    _unique(t["policy_chunks"], "chunk_id", "policy_chunks", problems)

    _refs(t["orders"], "warehouse_id", wh, "orders", problems)
    _refs(t["shipments"], "order_id", orders, "shipments", problems)
    _refs(t["shipments"], "warehouse_id", wh, "shipments", problems)
    _refs(t["inventory_snapshot"], "warehouse_id", wh, "inventory_snapshot", problems)
    _refs(t["inventory_snapshot"], "sku_id", skus, "inventory_snapshot", problems)
    _refs(t["shipment_ops"], "shipment_id", ships, "shipment_ops", problems)

    order_wh = {o["order_id"]: o["warehouse_id"] for o in t["orders"]}
    for s in t["shipments"]:
        if s["order_id"] in order_wh and order_wh[s["order_id"]] != s["warehouse_id"]:
            problems.append(f"shipments: {s['shipment_id']} warehouse differs from its order")
        if s["status"] not in STATUSES:
            problems.append(f"shipments: {s['shipment_id']} unknown status {s['status']}")
    docs: dict[str, tuple] = {}
    for c in t["policy_chunks"]:
        if c["audience"] not in AUDIENCES:
            problems.append(f"policy_chunks: {c['chunk_id']} unknown audience {c['audience']}")
        meta = (c["title"], c["version"], c["effective_date"], c["audience"])
        if docs.setdefault(c["doc_id"], meta) != meta:
            problems.append(f"policy_chunks: {c['doc_id']} has inconsistent metadata")
        if not c["chunk_id"].startswith(c["doc_id"] + "#"):
            problems.append(f"policy_chunks: {c['chunk_id']} does not belong to {c['doc_id']}")

    counts = {name: len(rows) for name, rows in t.items()}
    counts["policy_documents"] = len(docs)
    return ValidationReport(not problems, counts, fixture_checksum(data_dir), problems)
