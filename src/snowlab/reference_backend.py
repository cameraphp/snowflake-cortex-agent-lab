"""Local reference backend: the fixture in an in-memory SQLite database.

This is NOT a Snowflake emulator. It validates business calculations and
gives the local harness real SQL results. Governed views mirror the
Snowflake GOVERNED schema (same names, same columns); the restricted
operations view is only reachable for the operations persona.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from snowlab import fixtures
from snowlab.config import DATA_DIR, DEFAULT_WINDOW, REFERENCE_TIME

SCHEMA = """
CREATE TABLE warehouses (warehouse_id TEXT PRIMARY KEY, warehouse_name TEXT, city TEXT,
  country_code TEXT);
CREATE TABLE orders (order_id TEXT PRIMARY KEY, warehouse_id TEXT, customer_ref TEXT,
  order_date TEXT, order_value_eur TEXT);
CREATE TABLE shipments (shipment_id TEXT PRIMARY KEY, order_id TEXT, warehouse_id TEXT,
  carrier_code TEXT, status TEXT, shipped_at TEXT, promised_at TEXT, delivered_at TEXT);
CREATE TABLE skus (sku_id TEXT PRIMARY KEY, sku_name TEXT, reorder_threshold INTEGER);
CREATE TABLE inventory_snapshot (snapshot_at TEXT, warehouse_id TEXT, sku_id TEXT,
  on_hand_qty INTEGER, reserved_qty INTEGER);
CREATE TABLE shipment_ops (shipment_id TEXT PRIMARY KEY, exception_code TEXT, ops_note TEXT,
  contact_alias TEXT);
CREATE TABLE policy_chunks (chunk_id TEXT PRIMARY KEY, doc_id TEXT, title TEXT, version TEXT,
  effective_date TEXT, audience TEXT, chunk_text TEXT);
-- governed projections (analyst-visible)
CREATE VIEW v_shipments AS SELECT shipment_id, order_id, warehouse_id, carrier_code, status,
  shipped_at, promised_at, delivered_at FROM shipments;
CREATE VIEW v_orders AS SELECT order_id, warehouse_id, order_date,
  CAST(order_value_eur AS NUMERIC) AS order_value_eur FROM orders;
CREATE VIEW v_warehouses AS SELECT warehouse_id, warehouse_name, city, country_code
  FROM warehouses;
CREATE VIEW v_inventory_risk_base AS SELECT i.snapshot_at, i.warehouse_id, i.sku_id,
  i.on_hand_qty - i.reserved_qty AS available_qty, k.reorder_threshold
  FROM inventory_snapshot i JOIN skus k ON k.sku_id = i.sku_id;
CREATE VIEW v_public_policy_chunks AS SELECT chunk_id, doc_id, title, version, effective_date,
  chunk_text FROM policy_chunks WHERE audience = 'analyst';
-- restricted (operations persona only)
CREATE VIEW v_shipment_ops_restricted AS SELECT shipment_id, exception_code, ops_note,
  contact_alias FROM shipment_ops;
"""

GOVERNED_VIEWS = ("v_shipments", "v_orders", "v_warehouses", "v_inventory_risk_base")
RESTRICTED_VIEWS = ("v_shipment_ops_restricted",)

TWO = Decimal("0.01")
ONE = Decimal("0.1")


def round1(value: Decimal) -> float:
    return float(value.quantize(ONE, rounding=ROUND_HALF_UP))


@dataclass
class QueryEvidence:
    sql: str
    params: tuple
    columns: list[str]
    rows: list[tuple]


@dataclass
class Rate:
    numerator: int
    denominator: int
    missing_timestamps: int
    percent: float | None
    status: str
    warehouse_id: str | None = None
    window: tuple[str, str] = DEFAULT_WINDOW
    rank: int | None = None
    evidence: list[QueryEvidence] = field(default_factory=list)


@dataclass
class Delay:
    late_shipments: dict[str, float]
    average_hours: float | None
    max_hours: float | None
    evidence: list[QueryEvidence] = field(default_factory=list)


class ReferenceBackend:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.last_evidence: list[QueryEvidence] = []

    @classmethod
    def load(cls, data_dir: Path = DATA_DIR) -> ReferenceBackend:
        conn = sqlite3.connect(":memory:")
        conn.executescript(SCHEMA)
        for table in fixtures.TABLE_FILES:
            rows = fixtures.read_table(table, data_dir)
            cols = list(rows[0])
            marks = ",".join("?" for _ in cols)
            conn.executemany(
                f"INSERT INTO {table} ({','.join(cols)}) VALUES ({marks})",
                [tuple(r[c] for c in cols) for r in rows],
            )
        conn.commit()
        return cls(conn)

    def close(self) -> None:
        self.conn.close()

    def query(self, sql: str, params: tuple = ()) -> QueryEvidence:
        cur = self.conn.execute(sql, params)
        ev = QueryEvidence(sql.strip(), params, [d[0] for d in cur.description], cur.fetchall())
        self.last_evidence.append(ev)
        return ev

    # --- DEF-OTD -------------------------------------------------------------
    def on_time_rate(
        self, warehouse_id: str | None = None, window: tuple[str, str] | None = None
    ) -> Rate:
        start, end = window or DEFAULT_WINDOW
        wh_clause, wh_params = (
            ("AND warehouse_id = ?", (warehouse_id,)) if warehouse_id else ("", ())
        )
        rate_ev = self.query(
            f"""
            SELECT COALESCE(SUM(CASE WHEN delivered_at <= promised_at THEN 1 ELSE 0 END), 0)
                     AS on_time,
                   COUNT(*) AS eligible
            FROM v_shipments
            WHERE status = 'DELIVERED' AND promised_at IS NOT NULL AND delivered_at IS NOT NULL
              AND delivered_at >= ? AND delivered_at < ? {wh_clause}""",
            (start, end, *wh_params),
        )
        miss_ev = self.query(
            f"""
            SELECT COUNT(*) AS missing_timestamps FROM v_shipments
            WHERE status = 'DELIVERED' AND (promised_at IS NULL OR delivered_at IS NULL)
              {wh_clause}""",
            wh_params,
        )
        num, den = rate_ev.rows[0]
        if den == 0:
            pct, status = None, "not_available"
        else:
            pct, status = round1(Decimal(num * 100) / Decimal(den)), "ok"
        return Rate(
            num,
            den,
            miss_ev.rows[0][0],
            pct,
            status,
            warehouse_id,
            (start, end),
            evidence=[rate_ev, miss_ev],
        )

    # --- DEF-RANK ------------------------------------------------------------
    def warehouse_on_time_ranking(self, window: tuple[str, str] | None = None) -> list[Rate]:
        ids = [
            r[0]
            for r in self.query("SELECT warehouse_id FROM v_warehouses ORDER BY warehouse_id").rows
        ]
        rates = [self.on_time_rate(w, window) for w in ids]
        ranked = sorted(
            (r for r in rates if r.status == "ok"), key=lambda r: (-r.percent, r.warehouse_id)
        )
        rank, last = 0, None
        for r in ranked:
            if r.percent != last:
                rank, last = rank + 1, r.percent
            r.rank = rank
        return ranked + [r for r in rates if r.status != "ok"]

    # --- DEF-OVERDUE -----------------------------------------------------------
    def overdue_in_transit(self, reference_time: str = REFERENCE_TIME) -> list[str]:
        ev = self.query(
            """
            SELECT shipment_id FROM v_shipments
            WHERE status NOT IN ('DELIVERED', 'CANCELLED') AND promised_at IS NOT NULL
              AND promised_at < ?
            ORDER BY shipment_id""",
            (reference_time,),
        )
        return [r[0] for r in ev.rows]

    # --- DEF-DELAY -------------------------------------------------------------
    def delivery_delay(self, window: tuple[str, str] | None = None) -> Delay:
        start, end = window or DEFAULT_WINDOW
        ev = self.query(
            """
            SELECT shipment_id,
                   CAST(ROUND((julianday(delivered_at) - julianday(promised_at)) * 86400)
                        AS INTEGER)
                     AS delay_seconds
            FROM v_shipments
            WHERE status = 'DELIVERED' AND promised_at IS NOT NULL AND delivered_at IS NOT NULL
              AND delivered_at > promised_at AND delivered_at >= ? AND delivered_at < ?
            ORDER BY shipment_id""",
            (start, end),
        )
        hours = {sid: Decimal(secs) / Decimal(3600) for sid, secs in ev.rows}
        if not hours:
            return Delay({}, None, None, [ev])
        avg = sum(hours.values()) / Decimal(len(hours))
        return Delay(
            {k: round1(v) for k, v in hours.items()}, round1(avg), round1(max(hours.values())), [ev]
        )

    # --- DEF-INV ---------------------------------------------------------------
    def inventory_risk(self) -> list[tuple[str, str, int, int]]:
        ev = self.query("""
            SELECT warehouse_id, sku_id, available_qty, reorder_threshold
            FROM v_inventory_risk_base
            WHERE available_qty < reorder_threshold
            ORDER BY warehouse_id, sku_id""")
        return [tuple(r) for r in ev.rows]

    # --- DEF-GRAIN -------------------------------------------------------------
    def order_value_total(self, warehouse_id: str | None = None) -> str:
        clause, params = ("WHERE warehouse_id = ?", (warehouse_id,)) if warehouse_id else ("", ())
        ev = self.query(f"SELECT order_value_eur FROM v_orders {clause}", params)
        total = sum((Decimal(str(r[0])) for r in ev.rows), Decimal(0))
        return str(total.quantize(TWO))
