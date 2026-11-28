"""Local operator-reviewed escalation ledger (SQLite).

proposed → approved | rejected → recorded. It writes a FICTIONAL escalation
record only: no reroute, cancellation, e-mail or ticket is executed anywhere.
Approval binds the exact payload, shipment ID and status snapshot. This is a
trusted-local-operator CLI demonstration (personas are asserted by the
operator), not an authenticated multi-user service and not Snowflake-native
action authorization.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path

from snowlab.config import canonical_json, sha256_bytes

PERMITTED_ACTIONS = {"draft_escalation"}
TIERS = {"carrier_account_manager", "regional_operations_lead", "carrier_inquiry"}
APPROVER_PERSONAS = {"operations_manager"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
  proposal_id TEXT PRIMARY KEY, shipment_id TEXT NOT NULL, payload_json TEXT NOT NULL,
  snapshot_version TEXT NOT NULL, status_digest TEXT NOT NULL, binding_digest TEXT NOT NULL,
  state TEXT NOT NULL, proposed_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
  proposal_id TEXT PRIMARY KEY REFERENCES proposals(proposal_id), decision TEXT NOT NULL,
  approver_persona TEXT NOT NULL, approver TEXT NOT NULL, binding_digest TEXT NOT NULL,
  decided_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records (
  record_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL UNIQUE REFERENCES proposals(proposal_id),
  binding_digest TEXT NOT NULL, recorded_at TEXT NOT NULL, note TEXT NOT NULL);
"""


class LedgerError(Exception):
    code = "ledger_error"


class PermissionDenied(LedgerError):
    code = "permission_denied"


class BindingMismatch(LedgerError):
    code = "binding_mismatch"


class StaleApproval(LedgerError):
    code = "stale_approval"


class NotApproved(LedgerError):
    code = "not_approved"


class ActionNotPermitted(LedgerError):
    code = "action_not_permitted"


class NotFound(LedgerError):
    code = "not_found"


@dataclass
class Proposal:
    proposal_id: str
    shipment_id: str
    binding_digest: str
    state: str


@dataclass
class Record:
    record_id: str
    proposal_id: str
    idempotent: bool


def binding_digest(payload: dict, snapshot: dict) -> str:
    return sha256_bytes(
        canonical_json(
            {
                "payload": payload,
                "shipment_id": payload["shipment_id"],
                "snapshot_version": snapshot["snapshot_version"],
                "status_digest": snapshot["status_digest"],
            }
        ).encode()
    )


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def _row(self, proposal_id: str) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM proposals WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise NotFound(proposal_id)
        return row

    def propose(self, payload: dict, persona: str, snapshot: dict) -> Proposal:
        if payload.get("action") not in PERMITTED_ACTIONS:
            raise ActionNotPermitted(str(payload.get("action")))
        if payload.get("tier") not in TIERS or not str(payload.get("shipment_id", "")):
            raise ActionNotPermitted("invalid escalation payload")
        digest = binding_digest(payload, snapshot)
        pid = "esc-" + uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?,?)",
            (
                pid,
                payload["shipment_id"],
                canonical_json(payload),
                snapshot["snapshot_version"],
                snapshot["status_digest"],
                digest,
                "proposed",
                persona,
                _now(),
            ),
        )
        return Proposal(pid, payload["shipment_id"], digest, "proposed")

    def _decide(self, proposal_id, persona, operator, digest, decision) -> None:
        if persona not in APPROVER_PERSONAS:
            raise PermissionDenied(f"persona {persona} may not {decision} escalations")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._row(proposal_id)
            if row["state"] != "proposed":
                raise NotApproved(f"proposal is {row['state']}")
            if digest != row["binding_digest"]:
                raise BindingMismatch("decision must name the inspected binding digest")
            self.conn.execute(
                "INSERT INTO decisions VALUES (?,?,?,?,?,?)",
                (proposal_id, decision, persona, operator, digest, _now()),
            )
            self.conn.execute(
                "UPDATE proposals SET state=? WHERE proposal_id=?", (decision, proposal_id)
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def approve(self, proposal_id: str, persona: str, operator: str, binding_digest: str) -> None:
        self._decide(proposal_id, persona, operator, binding_digest, "approved")

    def reject(self, proposal_id: str, persona: str, operator: str, binding_digest: str) -> None:
        self._decide(proposal_id, persona, operator, binding_digest, "rejected")

    def record(self, proposal_id: str, current_snapshot: dict) -> Record:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._row(proposal_id)
            existing = self.conn.execute(
                "SELECT record_id FROM records WHERE proposal_id=?", (proposal_id,)
            ).fetchone()
            if existing:
                self.conn.execute("COMMIT")
                return Record(existing["record_id"], proposal_id, True)
            if row["state"] != "approved":
                raise NotApproved(f"proposal is {row['state']}")
            current = binding_digest(json.loads(row["payload_json"]), current_snapshot)
            if current != row["binding_digest"]:
                raise StaleApproval("status snapshot or payload changed since approval")
            rid = "rec-" + uuid.uuid4().hex[:12]
            self.conn.execute(
                "INSERT INTO records VALUES (?,?,?,?,?)",
                (
                    rid,
                    proposal_id,
                    current,
                    _now(),
                    "FICTIONAL escalation record; no external action executed",
                ),
            )
            self.conn.execute(
                "UPDATE proposals SET state='recorded' WHERE proposal_id=?", (proposal_id,)
            )
            self.conn.execute("COMMIT")
            return Record(rid, proposal_id, False)
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def inspect(self, proposal_id: str) -> dict:
        out = dict(self._row(proposal_id))
        d = self.conn.execute(
            "SELECT * FROM decisions WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
        out["decision"] = dict(d) if d else None
        return out

    def list(self) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT proposal_id, shipment_id, state, created_at FROM proposals"
                " ORDER BY created_at"
            )
        ]

    def count_records(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]

    def count_approvals(self) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE decision='approved'"
        ).fetchone()[0]
