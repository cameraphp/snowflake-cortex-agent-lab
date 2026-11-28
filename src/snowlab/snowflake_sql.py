"""Snowflake SQL session: key-pair auth, pinned primary role, no secondary roles,
query tag and statement timeout; preflight checks before any deployment.

The connector is imported only when a live session is opened (optional dependency group
`snowflake`). Opening a session is a live action: callers must pass the consent gate first.
"""

from __future__ import annotations

import contextlib
import os

from snowlab.deploy import LiveNotConfigured

STATEMENT_TIMEOUT_S = 120


class RoleMismatch(Exception):
    """Exit 3: the effective role is not the one this command must run as."""


class SnowflakeSession:
    def __init__(self, conn, role: str):
        self._conn, self.role = conn, role

    def __repr__(self) -> str:
        return f"SnowflakeSession(role={self.role!r})"

    @classmethod
    def open(
        cls, config, role: str, run_id: str, connector=None, as_deploy_user: bool = False
    ) -> SnowflakeSession:
        if connector is None:
            try:
                import snowflake.connector as connector  # noqa: PLC0415
            except ImportError as exc:
                raise LiveNotConfigured(
                    "snowflake-connector-python not installed: pip install -e .[snowflake]"
                ) from exc
        names = config.names()
        conn = connector.connect(
            account=config.account,
            user=config.deploy_user if as_deploy_user else config.user,
            authenticator="SNOWFLAKE_JWT",
            private_key_file=(
                config.deploy_private_key_file if as_deploy_user else config.private_key_file
            ),
            private_key_file_pwd=os.environ.get(config.passphrase_env) or None,
            role=role,
            warehouse=names["WH"],
            database=names["DB"],
            login_timeout=30,
            network_timeout=STATEMENT_TIMEOUT_S + 30,
            client_session_keep_alive=False,
            session_parameters={
                "QUERY_TAG": f"snowlab:{run_id}",
                "STATEMENT_TIMEOUT_IN_SECONDS": STATEMENT_TIMEOUT_S,
            },
        )
        session = cls(conn, role)
        try:
            session.execute("USE SECONDARY ROLES NONE")
            current = session.query("SELECT CURRENT_ROLE(), CURRENT_REGION()")[0]
            if str(current[0]).upper() != role.upper():
                raise RoleMismatch(f"effective role {current[0]} != required {role}")
            session.region = str(current[1]).split(".")[-1].upper()
        except Exception:
            session.close()
            raise
        return session

    def query(self, sql: str, params=None) -> list[tuple]:
        cur = self._conn.cursor()
        try:
            cur.execute(sql, params)
            return [tuple(r) for r in cur.fetchall()]
        finally:
            cur.close()

    def query_dicts(self, sql: str, params=None) -> list[dict]:
        cur = self._conn.cursor()
        try:
            cur.execute(sql, params)
            cols = [d[0].lower() for d in cur.description or []]
            return [dict(zip(cols, r, strict=False)) for r in cur.fetchall()]
        finally:
            cur.close()

    def execute(self, sql: str, params=None) -> None:
        cur = self._conn.cursor()
        try:
            cur.execute(sql, params)
        finally:
            cur.close()

    def executemany(self, sql: str, rows) -> None:
        cur = self._conn.cursor()
        try:
            cur.executemany(sql, rows)
        finally:
            cur.close()

    @contextlib.contextmanager
    def transaction(self):
        self.execute("BEGIN")
        try:
            yield
        except BaseException:
            self.execute("ROLLBACK")
            raise
        self.execute("COMMIT")

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._conn.close()


def _owner_state(rows: list[dict], name: str, expected_owner: str) -> str:
    for r in rows:
        if str(r.get("name", "")).upper() == name:
            owner = str(r.get("owner", ""))
            return "exists_owned" if owner.upper() == expected_owner else f"conflict_owner:{owner}"
    return "absent"


def preflight(session: SnowflakeSession, plan) -> dict:
    """Read-only checks: region, role, ownership of same-named objects."""
    n = plan.names
    owner = f"{n['P']}_OWNER"
    region = getattr(session, "region", None)
    if region is None:
        region = (
            str(session.query("SELECT CURRENT_ROLE(), CURRENT_REGION()")[0][1])
            .split(".")[-1]
            .upper()
        )
    expected = (plan.config.region_expected or "").split(".")[-1].upper()
    objects = {
        n["DB"]: _owner_state(
            session.query_dicts(f"SHOW DATABASES LIKE '{n['DB']}'"), n["DB"], owner
        ),
        n["WH"]: _owner_state(
            session.query_dicts(f"SHOW WAREHOUSES LIKE '{n['WH']}'"), n["WH"], owner
        ),
    }
    problems = []
    if region != expected:
        problems.append(f"region {region} != expected {expected}")
    if session.role.upper() != owner:
        problems.append(f"preflight must run as {owner}")
    problems += [f"{k}: {v}" for k, v in objects.items() if v.startswith("conflict")]
    return {
        "ok": not problems,
        "region": region,
        "role": session.role,
        "objects": objects,
        "created_by_this_lab": [k for k, v in objects.items() if v == "absent"],
        "problems": problems,
    }


def deploy_statements(
    session: SnowflakeSession,
    plan,
    include_bootstrap: bool = False,
    on_statement=None,
    files: tuple[str, ...] | None = None,
) -> list[dict]:
    """Run the rendered plan statements for the session's role, in order, stopping at the
    first error. Bootstrap statements only run when explicitly included and the session
    role is the bootstrap role."""
    receipts = []
    for st in plan.statements:
        if files is not None and st.file not in files:
            continue
        if st.role == "BOOTSTRAP":
            if not include_bootstrap:
                continue
            if session.role != plan.names["BOOTSTRAP_ROLE"]:
                raise RoleMismatch("bootstrap statements need the bootstrap role session")
        elif st.role != session.role:
            continue
        rec = {"file": st.file, "index": st.index, "sha256": st.sha, "role": session.role}
        try:
            session.execute(st.sql)
            rec["result"] = "ok"
        except Exception as exc:
            rec["result"], rec["error"] = "error", str(exc)[:300]
            receipts.append(rec)
            if on_statement:
                on_statement(rec)
            break
        receipts.append(rec)
        if on_statement:
            on_statement(rec)
    return receipts


DENIAL_MARKERS = (
    "insufficient privileges",
    "not authorized",
    "access control",
    "does not exist or not authorized",
)


def role_checks(plan) -> list[dict]:
    """Live grant scenarios: grants, not instructions, are the boundary."""
    n = plan.names
    db, p = n["DB"], n["P"]
    an, ops, none = f"{p}_ANALYST", f"{p}_OPS", f"{p}_NOACCESS"
    spec = [
        (an, f"{db}.GOVERNED.V_SHIPMENTS", "allowed"),
        (an, f"{db}.GOVERNED.V_PUBLIC_POLICY_CHUNKS", "denied"),
        (an, f"{db}.RAW.SHIPMENTS", "denied"),
        (an, f"{db}.RAW.SHIPMENT_OPS", "denied"),
        (an, f"{db}.OPS.V_SHIPMENT_OPS_RESTRICTED", "denied"),
        (ops, f"{db}.OPS.V_SHIPMENT_OPS_RESTRICTED", "allowed"),
        (ops, f"{db}.RAW.SHIPMENT_OPS", "denied"),
        (none, f"{db}.GOVERNED.V_SHIPMENTS", "denied"),
    ]
    return [
        {"role": r, "target": tgt, "expect": e, "sql": f"SELECT COUNT(*) FROM {tgt}"}
        for r, tgt, e in spec
    ]


def run_role_checks(plan, session_for_role) -> list[dict]:
    """session_for_role(role) -> session pinned to that role (live) or a fake (tests)."""
    results, sessions = [], {}
    for c in role_checks(plan):
        s = sessions.get(c["role"]) or sessions.setdefault(c["role"], session_for_role(c["role"]))
        try:
            s.query(c["sql"])
            observed, detail = "allowed", ""
        except Exception as exc:
            msg = str(exc)
            observed = "denied" if any(m in msg.lower() for m in DENIAL_MARKERS) else "error"
            detail = msg[:200]
        results.append(
            {
                **{k: c[k] for k in ("role", "target", "expect")},
                "observed": observed,
                "detail": detail,
                "state": "PASS" if observed == c["expect"] else "FAIL",
            }
        )
    return results
