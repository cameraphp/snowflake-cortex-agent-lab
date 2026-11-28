"""Snowflake deployment: configuration, rendered plan, consent gate, idempotent load,
validation and suspension.

Nothing here connects by itself: functions receive a session object
(snowlab.snowflake_sql.SnowflakeSession in live use, a fake in tests).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from snowlab import fixtures
from snowlab.config import DATA_DIR, SNOWFLAKE_DIR, SPEC_VERSION, canonical_json, sha256_bytes

IDENT = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
ACCOUNT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,99}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
DEPLOY_FILES = (
    "00_bootstrap_roles.sql",
    "01_database_warehouse.sql",
    "02_tables_and_load.sql",
    "03_governed_views_and_grants.sql",
    "04_semantic_view.sql",
    "05_search_service.sql",
    "06_agent_setup.sql",
)
MAX_AI_CAP, MAX_SEARCH_CAP = 8, 5
RAW_COLUMNS = {
    "warehouses": "WAREHOUSE_ID, WAREHOUSE_NAME, CITY, COUNTRY_CODE",
    "orders": "ORDER_ID, WAREHOUSE_ID, CUSTOMER_REF, ORDER_DATE, ORDER_VALUE_EUR",
    "shipments": "SHIPMENT_ID, ORDER_ID, WAREHOUSE_ID, CARRIER_CODE, STATUS, SHIPPED_AT, "
    "PROMISED_AT, DELIVERED_AT",
    "skus": "SKU_ID, SKU_NAME, REORDER_THRESHOLD",
    "inventory_snapshot": "SNAPSHOT_AT, WAREHOUSE_ID, SKU_ID, ON_HAND_QTY, RESERVED_QTY",
    "shipment_ops": "SHIPMENT_ID, EXCEPTION_CODE, OPS_NOTE, CONTACT_ALIAS",
    "policy_chunks": "CHUNK_ID, DOC_ID, TITLE, VERSION, EFFECTIVE_DATE, AUDIENCE, CHUNK_TEXT",
}


class InvalidIdentifier(ValueError):
    pass


class InvalidConfig(ValueError):
    pass


class LiveNotConfigured(Exception):
    """Exit 6: live mode selected without complete operator configuration."""


class LiveNotApproved(Exception):
    """Exit 3: no CLI approval matching the current plan digest."""


class Conflict(Exception):
    """Exit 5: existing objects/data disagree with this lab's plan."""


def validate_identifier(name: str) -> str:
    if not isinstance(name, str) or not IDENT.match(name):
        raise InvalidIdentifier(f"invalid identifier {name!r}: expected {IDENT.pattern}")
    return name


@dataclass(frozen=True)
class LiveConfig:
    account: str | None = None
    region_expected: str | None = None
    prefix: str = "SNOWLAB"
    user: str | None = None
    deploy_user: str | None = None
    bootstrap_role: str = "SECURITYADMIN"
    private_key_file: str | None = None
    deploy_private_key_file: str | None = None
    passphrase_env: str = "SNOWLAB_KEY_PASSPHRASE"  # noqa: S105 - env var NAME, not a secret
    pat_file: str | None = None
    max_ai_requests: int = MAX_AI_CAP
    max_search_queries: int = MAX_SEARCH_CAP

    @classmethod
    def from_env(cls, env) -> LiveConfig:
        def get(k, default=None):
            v = env.get(k)
            return v if v not in (None, "") and not str(v).startswith("<") else default

        try:
            return cls(
                account=get("SNOWLAB_ACCOUNT"),
                region_expected=get("SNOWLAB_REGION_EXPECTED"),
                prefix=get("SNOWLAB_PREFIX", "SNOWLAB"),
                user=get("SNOWLAB_USER"),
                deploy_user=get("SNOWLAB_DEPLOY_USER", get("SNOWLAB_USER")),
                bootstrap_role=get("SNOWLAB_BOOTSTRAP_ROLE", "SECURITYADMIN"),
                private_key_file=get("SNOWLAB_PRIVATE_KEY_FILE"),
                deploy_private_key_file=get(
                    "SNOWLAB_DEPLOY_PRIVATE_KEY_FILE", get("SNOWLAB_PRIVATE_KEY_FILE")
                ),
                passphrase_env=get("SNOWLAB_PRIVATE_KEY_PASSPHRASE_ENV", "SNOWLAB_KEY_PASSPHRASE"),
                pat_file=get("SNOWLAB_PAT_FILE"),
                max_ai_requests=int(get("SNOWLAB_MAX_AI_REQUESTS", MAX_AI_CAP)),
                max_search_queries=int(get("SNOWLAB_MAX_SEARCH_QUERIES", MAX_SEARCH_CAP)),
            )
        except ValueError as exc:
            raise InvalidConfig(str(exc)) from exc

    def missing(self) -> list[str]:
        need = {
            "SNOWLAB_ACCOUNT": self.account,
            "SNOWLAB_REGION_EXPECTED": self.region_expected,
            "SNOWLAB_USER": self.user,
            "SNOWLAB_PRIVATE_KEY_FILE": self.private_key_file,
            "SNOWLAB_PAT_FILE": self.pat_file,
        }
        return [k for k, v in need.items() if not v]

    def require_complete(self) -> LiveConfig:
        if self.missing():
            raise LiveNotConfigured("missing live configuration: " + ", ".join(self.missing()))
        return self

    def names(self) -> dict[str, str]:
        p = validate_identifier(self.prefix)
        if len(p) > 20:
            raise InvalidIdentifier("prefix longer than 20 characters")
        return {
            "P": p,
            "DB": f"{p}_DB",
            "WH": f"{p}_WH",
            "BOOTSTRAP_ROLE": validate_identifier(self.bootstrap_role),
            "DEPLOY_USER": validate_identifier(self.deploy_user or "DEPLOY_USER"),
            "RUNTIME_USER": validate_identifier(self.user or "RUNTIME_USER"),
        }


@dataclass(frozen=True)
class Statement:
    file: str
    index: int
    role: str
    sql: str

    @property
    def sha(self) -> str:
        return sha256_bytes(self.sql.encode())


def split_statements(text: str) -> list[str]:
    """Split on ';' at line ends, outside $$ blocks; drop comment-only lines."""
    out, buf, in_dollar = [], [], False
    for line in text.splitlines():
        if not in_dollar and (not line.strip() or line.strip().startswith("--")):
            continue
        buf.append(line)
        if line.count("$$") % 2 == 1:
            in_dollar = not in_dollar
        if not in_dollar and line.rstrip().endswith(";"):
            out.append("\n".join(buf).strip().rstrip(";").strip())
            buf = []
    if buf and "".join(buf).strip():
        out.append("\n".join(buf).strip())
    return out


def render(text: str, values: dict[str, str]) -> str:
    def sub(m):
        key = m.group(1)
        if key not in values:
            raise InvalidConfig(f"unknown placeholder {key}")
        return values[key]

    return re.sub(r"\{\{([A-Z_]+)\}\}", sub, text)


def render_file(name: str, values: dict[str, str]) -> list[Statement]:
    stmts, role = [], None
    for i, sql in enumerate(
        split_statements(render((SNOWFLAKE_DIR / name).read_text("utf-8"), values))
    ):
        m = re.match(r"USE ROLE (\w+)$", sql)
        if m:
            role = "BOOTSTRAP" if name.startswith("00_") else m.group(1)
            continue
        stmts.append(Statement(name, i, role or "UNSET", sql))
    return stmts


@dataclass
class Plan:
    config: LiveConfig
    names: dict[str, str]
    statements: list[Statement]
    digest: str = ""
    extra: dict = field(default_factory=dict)

    def summary(self) -> dict:
        n = self.names
        db = n["DB"]
        return {
            "plan_version": SPEC_VERSION,
            "account": self.config.account,
            "region_expected": self.config.region_expected,
            "prefix": n["P"],
            "objects": [
                db,
                f"{db}.RAW",
                f"{db}.GOVERNED",
                f"{db}.OPS",
                f"{db}.AI",
                n["WH"],
                f"{n['P']}_OWNER",
                f"{n['P']}_ANALYST",
                f"{n['P']}_OPS",
                f"{n['P']}_NOACCESS",
                f"{db}.AI.SUPPLY_CHAIN_SV",
                f"{db}.AI.PUBLIC_POLICY_SEARCH",
                f"{db}.AI.GET_SHIPMENT_STATUS",
                f"{db}.AI.SUPPLY_CHAIN_AGENT",
            ],
            "warehouse": {
                "size": "XSMALL",
                "auto_suspend_s": 60,
                "initially_suspended": True,
                "statement_timeout_s": 120,
            },
            "search": {
                "target_lag": "1 day",
                "auto_suspend_s": 1800,
                "indexes": "public policy projection only",
            },
            "agent_budget": {"seconds": 60, "tokens": 16000, "tool_not_accessible": "reject"},
            "auth": {
                "sql": f"key-pair (SNOWFLAKE_JWT); runtime user {n['RUNTIME_USER']} "
                f"(analyst/ops/noaccess roles), deploy user {n['DEPLOY_USER']} (owner role); "
                f"key file {'configured' if self.config.private_key_file else 'missing'}",
                "identity_separation": n["RUNTIME_USER"] != n["DEPLOY_USER"],
                "identity_note": "set SNOWLAB_DEPLOY_USER to a separate user so the runtime "
                "user never holds the owner role"
                if n["RUNTIME_USER"] == n["DEPLOY_USER"]
                else "runtime and deploy identities are separate",
                "rest": "programmatic access token (Bearer) with X-Snowflake-Role pinned; "
                f"PAT file {'configured' if self.config.pat_file else 'missing'}",
                "bootstrap_role": n["BOOTSTRAP_ROLE"],
                "bootstrap_note": "elevated; 00_bootstrap_roles.sql needs separate approval",
            },
            "caps": {
                "max_ai_requests": self.config.max_ai_requests,
                "max_search_queries": self.config.max_search_queries,
                "max_retries": 1,
            },
            "shutdown": [
                "ALTER CORTEX SEARCH SERVICE ... SUSPEND (indexing and serving)",
                "ALTER WAREHOUSE ... SUSPEND",
                "cleanup only via 09 plan + manifest",
            ],
            "statement_count": len(self.statements),
            "fixture_checksum": fixtures.fixture_checksum(),
        }


def build_plan(config: LiveConfig) -> Plan:
    if not 1 <= config.max_ai_requests <= MAX_AI_CAP:
        raise InvalidConfig(f"SNOWLAB_MAX_AI_REQUESTS must be 1..{MAX_AI_CAP}")
    if not 1 <= config.max_search_queries <= MAX_SEARCH_CAP:
        raise InvalidConfig(f"SNOWLAB_MAX_SEARCH_QUERIES must be 1..{MAX_SEARCH_CAP}")
    if config.account and not ACCOUNT.match(config.account):
        raise InvalidConfig("invalid account identifier")
    names = config.names()
    checksum = fixtures.fixture_checksum()
    if not HEX64.match(checksum):
        raise InvalidConfig("fixture checksum")
    values = {**names, "FIXTURE_CHECKSUM": checksum}
    statements = [s for f in DEPLOY_FILES for s in render_file(f, values)]
    plan = Plan(config, values, statements)
    plan.digest = sha256_bytes(
        canonical_json(
            {"summary": plan.summary(), "statements": [s.sha for s in statements]}
        ).encode()
    )
    return plan


def require_approval(plan: Plan, approval: str | None) -> None:
    if approval != plan.digest:
        raise LiveNotApproved(
            "live action refused: pass --approve-plan <digest> matching `snowlab snowflake plan`"
        )


def _carrier_rows() -> list[tuple]:
    snap = json.loads((DATA_DIR / "carrier_status_snapshot.json").read_text("utf-8"))
    return [
        (
            sid,
            s["carrier_status"],
            s["last_scan_location"],
            s["last_scan_at"],
            s["revised_eta"],
            s["carrier_note"][:200],
            snap["snapshot_version"],
        )
        for sid, s in sorted(snap["statuses"].items())
    ]


def load_fixture(session, plan: Plan) -> dict:
    """Load the fixture once per checksum with bound parameters."""
    db, checksum = plan.names["DB"], plan.names["FIXTURE_CHECKSUM"]
    existing = [r[0] for r in session.query(f"SELECT FIXTURE_CHECKSUM FROM {db}.RAW.LOAD_RECEIPTS")]
    if checksum in existing:
        return {"action": "skipped_same_checksum", "checksum": checksum}
    if existing:
        raise Conflict(f"{db}.RAW already holds a different fixture load; refusing to append")
    counts = {}
    with session.transaction():
        for table, cols in RAW_COLUMNS.items():
            rows = fixtures.read_table(table)
            names = [c.strip().lower() for c in cols.split(",")]
            marks = ", ".join(["%s"] * len(names))
            target = f"{db}.RAW.{table.upper()}"
            session.executemany(
                f"INSERT INTO {target} ({cols}) VALUES ({marks})",
                [tuple(r[c] for c in names) for r in rows],
            )
            counts[table] = len(rows)
        carrier = _carrier_rows()
        session.executemany(
            f"INSERT INTO {db}.RAW.CARRIER_STATUS (SHIPMENT_ID, CARRIER_STATUS, LAST_SCAN_LOCATION,"
            " LAST_SCAN_AT, REVISED_ETA, CARRIER_NOTE, SNAPSHOT_VERSION)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            carrier,
        )
        counts["carrier_status"] = len(carrier)
        session.execute(
            f"INSERT INTO {db}.RAW.LOAD_RECEIPTS (FIXTURE_CHECKSUM, SCHEMA_VERSION,"
            " ROW_COUNTS) SELECT %s, %s, PARSE_JSON(%s)",
            (checksum, SPEC_VERSION, json.dumps(counts)),
        )
    return {"action": "loaded", "checksum": checksum, "row_counts": counts}


def validation_checks(plan: Plan) -> list[tuple[str, list[str], str]]:
    text = render((SNOWFLAKE_DIR / "07_validation.sql").read_text("utf-8"), plan.names)
    checks = []
    for block in re.split(r"^-- check: ", text, flags=re.MULTILINE)[1:]:
        header, _, body = block.partition("\n")
        name, _, expect = header.partition(" expect=")
        sql = "\n".join(ln for ln in body.splitlines() if not ln.startswith("--")).strip()
        checks.append((name.strip(), expect.strip().split(","), sql.rstrip(";")))
    return checks


def validate(session, plan: Plan) -> list[dict]:
    results = []
    for name, expect, sql in validation_checks(plan):
        try:
            row = session.query(sql)[0]
            observed = [
                str(int(v)) if isinstance(v, (int, float)) or str(v).isdigit() else str(v)
                for v in row
            ]
            state = "PASS" if observed == expect else "FAIL"
            results.append(
                {"check": name, "state": state, "expected": expect, "observed": observed}
            )
        except Exception as exc:  # recorded, never hidden
            results.append(
                {
                    "check": name,
                    "state": "FAIL",
                    "error": type(exc).__name__,
                    "message": str(exc)[:300],
                }
            )
    return results


def suspend(session, plan: Plan) -> list[dict]:
    values = plan.names
    out = []
    for st in render_file("08_suspend.sql", values):
        obj = re.search(r"IF EXISTS (\S+)", st.sql).group(1)
        try:
            session.execute(st.sql)
            out.append({"object": obj, "result": "suspended"})
        except Exception as exc:
            msg = str(exc)
            if "cannot be suspended" in msg or "Invalid state" in msg:
                out.append({"object": obj, "result": "already_suspended"})
            else:
                out.append({"object": obj, "result": "error", "message": msg[:300]})
    return out
