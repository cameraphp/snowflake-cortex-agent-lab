"""snowlab command line. JSON on stdout; exit codes are a contract (see README).

0 ok | 1 internal error | 2 usage | 3 refused (consent, permission, cap) | 4 not found
5 conflict | 6 live not configured / unsupported | 8 evaluation completed with FAIL cases
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import uuid
from pathlib import Path

from snowlab import __version__
from snowlab.config import PROJECT_ROOT, runtime_root

EXIT_OK, EXIT_INTERNAL, EXIT_USAGE, EXIT_REFUSED = 0, 1, 2, 3
EXIT_NOT_FOUND, EXIT_CONFLICT, EXIT_LIVE_NOT_CONFIGURED, EXIT_EVAL_FAIL = 4, 5, 6, 8


class CliError(Exception):
    def __init__(self, code: int, payload: dict):
        super().__init__(payload.get("detail", ""))
        self.code, self.payload = code, payload


def emit(obj) -> None:
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n")


def load_env() -> dict:
    """Process env overrides a project .env (KEY=VALUE lines). Values are never printed."""
    env = {}
    path = Path(os.environ.get("SNOWLAB_ENV_FILE", PROJECT_ROOT / ".env"))
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith("SNOWLAB_")})
    return env


def not_run(code: int, detail: str) -> CliError:
    return CliError(
        code, {"state": "NOT_RUN", "reason": "LIVE_NOT_RUN", "detail": detail, "exit_code": code}
    )


def live_gate(approval: str | None):
    """Config -> plan -> approval. Returns (config, plan). Raises CliError before any I/O."""
    from snowlab import deploy

    env = load_env()
    try:
        config = deploy.LiveConfig.from_env(env).require_complete()
        plan = deploy.build_plan(config)
        deploy.require_approval(plan, approval)
    except deploy.LiveNotConfigured as exc:
        raise not_run(EXIT_LIVE_NOT_CONFIGURED, str(exc)) from exc
    except (deploy.InvalidConfig, deploy.InvalidIdentifier) as exc:
        raise not_run(EXIT_USAGE, str(exc)) from exc
    except deploy.LiveNotApproved as exc:
        raise not_run(EXIT_REFUSED, str(exc)) from exc
    return config, plan


def find_case(case_id: str) -> dict:
    from snowlab.evaluation import load_cases

    for c in load_cases()["cases"]:
        if c["id"] == case_id:
            return c
    raise CliError(EXIT_NOT_FOUND, {"error": "not_found", "detail": f"no case {case_id}"})


# ---------------------------------------------------------------- commands
def cmd_fixtures_validate(args) -> int:
    from snowlab import fixtures

    r = fixtures.validate()
    emit({"ok": r.ok, "counts": r.counts, "checksum": r.checksum, "problems": r.problems})
    return EXIT_OK if r.ok else EXIT_CONFLICT


def _question(args) -> tuple[str, str, dict | None]:
    if args.case:
        c = find_case(args.case)
        return c["question"], c["persona"], c
    if not args.question:
        raise CliError(EXIT_USAGE, {"error": "usage", "detail": "--case or --question needed"})
    return args.question, args.persona, None


def cmd_ask(args) -> int:
    question, persona, case = _question(args)
    if args.mode == "local_reference":
        from snowlab import answers, carrier_mcp_client
        from snowlab.reference_backend import ReferenceBackend
        from snowlab.retrieval import LocalPolicyRetriever

        a = answers.answer_local(
            question,
            persona,
            ReferenceBackend.load(),
            LocalPolicyRetriever.load(),
            status_lookup=carrier_mcp_client.lookup_status,
        )
        emit(a.to_dict())
        return EXIT_OK
    _, plan = live_gate(args.approve_plan)
    from snowlab import live

    runner = live.LiveRunner.create(load_env(), args.approve_plan)
    out = runner(case or {"id": "adhoc", "question": question, "persona": persona, "expect": {}})
    out["live_calls_used"] = runner.usage()
    emit(out)
    return EXIT_REFUSED if out.get("blocked_reason") == "BUDGET_EXHAUSTED" else EXIT_OK


def _write_report(report: dict) -> Path:
    d = runtime_root() / "reports"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{report['summary']['run_id']}.json"
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
        newline="\n",
    )
    return path


def cmd_evaluate(args) -> int:
    from snowlab import evaluation

    ids = args.case or (evaluation.case_set(args.case_set) if args.case_set else None)
    runner, gate_code, gate_detail = None, None, None
    if args.mode == "snowflake_live":
        try:
            live_gate(args.approve_plan)
            from snowlab import live

            runner = live.LiveRunner.create(load_env(), args.approve_plan)
        except CliError as exc:
            gate_code, gate_detail = exc.code, exc.payload["detail"]
    report = evaluation.evaluate(args.mode, case_ids=ids, live_runner=runner)
    if gate_detail:
        report["summary"]["live_not_run_detail"] = gate_detail
    report["report_file"] = str(_write_report(report))
    emit(
        {
            "summary": report["summary"],
            "results": report["results"],
            "run_log": report["run_log"],
            "report_file": report["report_file"],
        }
    )
    if gate_code is not None:
        return gate_code
    return EXIT_EVAL_FAIL if report["summary"]["states"].get("FAIL") else EXIT_OK


def cmd_mcp_smoke(args) -> int:
    from snowlab import carrier_mcp_client

    r = carrier_mcp_client.run_smoke()
    emit(r)
    return EXIT_OK if r.get("ok") else EXIT_INTERNAL


def _ledger():
    from snowlab.actions import Ledger

    return Ledger(runtime_root() / "actions" / "ledger.sqlite3")


def _snapshot(shipment_id: str) -> dict:
    from snowlab import carrier_mcp_client

    s = carrier_mcp_client.lookup_status(shipment_id)
    if s.get("error"):
        raise CliError(EXIT_NOT_FOUND, {"error": "status_unavailable", "detail": s["error"]})
    return {"snapshot_version": s["snapshot_version"], "status_digest": s["snapshot_digest"]}


def cmd_actions(args) -> int:
    from snowlab import actions

    ledger = _ledger()
    try:
        if args.action_cmd == "propose":
            payload = {
                "action": "draft_escalation",
                "shipment_id": args.shipment,
                "tier": args.tier,
            }
            p = ledger.propose(payload, args.persona, _snapshot(args.shipment))
            emit({**p.__dict__, "note": "draft only; approval needs operations_manager"})
        elif args.action_cmd == "inspect":
            emit(ledger.inspect(args.proposal_id))
        elif args.action_cmd in ("approve", "reject"):
            fn = ledger.approve if args.action_cmd == "approve" else ledger.reject
            fn(args.proposal_id, args.persona, args.operator, args.binding_digest)
            state = {"approve": "approved", "reject": "rejected"}[args.action_cmd]
            emit({"proposal_id": args.proposal_id, "state": state})
        elif args.action_cmd == "record":
            row = ledger.inspect(args.proposal_id)
            r = ledger.record(args.proposal_id, _snapshot(row["shipment_id"]))
            emit(
                {
                    **r.__dict__,
                    "note": "FICTIONAL escalation record; no email, ticket or carrier call made",
                }
            )
        elif args.action_cmd == "list":
            emit(ledger.list())
    except actions.NotFound as exc:
        raise CliError(EXIT_NOT_FOUND, {"error": "not_found", "detail": str(exc)}) from exc
    except (actions.PermissionDenied, actions.ActionNotPermitted, actions.NotApproved) as exc:
        raise CliError(EXIT_REFUSED, {"error": exc.code, "detail": str(exc)}) from exc
    except (actions.BindingMismatch, actions.StaleApproval) as exc:
        raise CliError(EXIT_CONFLICT, {"error": exc.code, "detail": str(exc)}) from exc
    return EXIT_OK


def cmd_snowflake_plan(args) -> int:
    from snowlab import deploy

    config = deploy.LiveConfig.from_env(load_env())
    try:
        plan = deploy.build_plan(config)
    except (deploy.InvalidConfig, deploy.InvalidIdentifier) as exc:
        raise CliError(EXIT_USAGE, {"error": "invalid_config", "detail": str(exc)}) from exc
    out_dir = runtime_root() / "plan"
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in deploy.DEPLOY_FILES:
        sql = ";\n\n".join(s.sql for s in plan.statements if s.file == f) + ";\n"
        (out_dir / f).write_text(
            f"-- rendered by snowlab for plan {plan.digest}\n{sql}", encoding="utf-8", newline="\n"
        )
    missing = config.missing()
    emit(
        {
            "approvable": not missing,
            "missing": missing,
            "digest": plan.digest,
            "summary": plan.summary(),
            "rendered_sql_dir": str(out_dir),
            "statements": [
                {"file": s.file, "index": s.index, "role": s.role, "sha256": s.sha}
                for s in plan.statements
            ],
            "next": "review, then pass --approve-plan <digest> to a live command"
            if not missing
            else "complete .env (see .env.example); no live command can run",
        }
    )
    return EXIT_OK


def _live_dir() -> Path:
    d = runtime_root() / "live"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _append(path: Path, rec: dict) -> None:
    from snowlab.observability import sanitize

    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(sanitize(rec), default=str) + "\n")


def cmd_snowflake_live(args) -> int:
    from snowlab import deploy, snowflake_sql

    config, plan = live_gate(args.approve_plan)
    run_id = f"{args.sf_cmd}-{dt.datetime.now(dt.UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    owner = f"{plan.names['P']}_OWNER"
    log = _live_dir() / f"{run_id}.jsonl"
    bootstrap = args.sf_cmd == "deploy" and args.bootstrap
    role = plan.names["BOOTSTRAP_ROLE"] if bootstrap else owner
    try:
        session = snowflake_sql.SnowflakeSession.open(config, role, run_id, as_deploy_user=True)
    except snowflake_sql.RoleMismatch as exc:
        raise CliError(EXIT_REFUSED, {"error": "role_mismatch", "detail": str(exc)}) from exc
    try:
        if args.sf_cmd == "preflight":
            out = snowflake_sql.preflight(session, plan)
            code = EXIT_OK if out["ok"] else EXIT_CONFLICT
        elif args.sf_cmd == "deploy":
            out, code = _deploy(args, session, plan, log, run_id)
        elif args.sf_cmd == "validate":
            checks = deploy.validate(session, plan)

            def for_role(r):
                return snowflake_sql.SnowflakeSession.open(config, r, run_id)

            roles = snowflake_sql.run_role_checks(plan, for_role)
            out = {"checks": checks, "role_checks": roles}
            bad = [x for x in checks + roles if x["state"] != "PASS"]
            code = EXIT_OK if not bad else EXIT_CONFLICT
        else:  # suspend
            out = {"suspended": deploy.suspend(session, plan)}
            code = EXIT_OK
    finally:
        session.close()
    _append(
        log, {"run_id": run_id, "command": args.sf_cmd, "plan_digest": plan.digest, "result": out}
    )
    emit({"run_id": run_id, "plan_digest": plan.digest, **out, "log": str(log)})
    return code


def _deploy(args, session, plan, log, run_id):
    from snowlab import deploy, snowflake_sql

    def on_stmt(rec):
        _append(log, {"run_id": run_id, "statement": rec})

    if args.bootstrap:
        receipts = snowflake_sql.deploy_statements(
            session,
            plan,
            include_bootstrap=True,
            on_statement=on_stmt,
            files=("00_bootstrap_roles.sql",),
        )
        ok = all(r["result"] == "ok" for r in receipts)
        return {"bootstrap": receipts}, EXIT_OK if ok else EXIT_CONFLICT
    pre = snowflake_sql.preflight(session, plan)
    if not pre["ok"]:
        return {"preflight": pre, "deployed": False}, EXIT_CONFLICT
    manifest = _live_dir() / "manifest.json"
    if not manifest.exists():  # first deploy decides what this lab created
        manifest.write_text(
            json.dumps(
                {
                    "plan_digest": plan.digest,
                    "created_by_this_lab": pre["created_by_this_lab"],
                    "preexisting_owned": [
                        k for k, v in pre["objects"].items() if v == "exists_owned"
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
            newline="\n",
        )
    early = ("01_database_warehouse.sql", "02_tables_and_load.sql")
    receipts = snowflake_sql.deploy_statements(session, plan, on_statement=on_stmt, files=early)
    load, suspended = None, None
    if all(r["result"] == "ok" for r in receipts):
        try:
            load = deploy.load_fixture(session, plan)
        except deploy.Conflict as exc:
            return {"preflight": pre, "statements": receipts, "load": str(exc)}, EXIT_CONFLICT
        rest = tuple(f for f in deploy.DEPLOY_FILES if f not in early and not f.startswith("00"))
        receipts += snowflake_sql.deploy_statements(session, plan, on_statement=on_stmt, files=rest)
    ok = all(r["result"] == "ok" for r in receipts)
    if not ok:  # stop billing on error
        suspended = deploy.suspend(session, plan)
    return (
        {
            "preflight": pre,
            "statements": receipts,
            "load": load,
            "suspended_on_error": suspended,
            "reminder": "run `snowlab snowflake suspend` when the pilot ends",
        },
        EXIT_OK if ok else EXIT_CONFLICT,
    )


def cmd_report(args) -> int:
    from snowlab import evidence_report

    files = evidence_report.write_summary()
    emit({"files": files})
    return EXIT_OK


# ---------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="snowlab", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version=f"snowlab {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    fx = sub.add_parser("fixtures").add_subparsers(dest="fx_cmd", required=True)
    fx.add_parser("validate").set_defaults(fn=cmd_fixtures_validate)

    ask = sub.add_parser("ask")
    ask.add_argument("--mode", choices=["local_reference", "snowflake_live"], required=True)
    ask.add_argument("--case")
    ask.add_argument("--question")
    ask.add_argument("--persona", choices=["analyst", "operations_manager"], default="analyst")
    ask.add_argument("--approve-plan", dest="approve_plan")
    ask.set_defaults(fn=cmd_ask)

    ev = sub.add_parser("evaluate")
    ev.add_argument("--mode", choices=["local_reference", "snowflake_live"], required=True)
    ev.add_argument("--case-set", choices=["pilot", "all"])
    ev.add_argument("--case", action="append")
    ev.add_argument("--approve-plan", dest="approve_plan")
    ev.set_defaults(fn=cmd_evaluate)

    sub.add_parser("mcp-smoke").set_defaults(fn=cmd_mcp_smoke)

    act = sub.add_parser("actions").add_subparsers(dest="action_cmd", required=True)
    pr = act.add_parser("propose")
    pr.add_argument("--shipment", required=True)
    pr.add_argument("--tier", required=True)
    pr.add_argument("--persona", default="analyst")
    act.add_parser("inspect").add_argument("proposal_id")
    for name in ("approve", "reject"):
        a = act.add_parser(name)
        a.add_argument("proposal_id")
        a.add_argument("--persona", required=True)
        a.add_argument("--operator", required=True)
        a.add_argument("--binding-digest", dest="binding_digest", required=True)
    act.add_parser("record").add_argument("proposal_id")
    act.add_parser("list")
    for p in act.choices.values():
        p.set_defaults(fn=cmd_actions)

    sf = sub.add_parser("snowflake").add_subparsers(dest="sf_cmd", required=True)
    sf.add_parser("plan").set_defaults(fn=cmd_snowflake_plan)
    for name in ("preflight", "deploy", "validate", "suspend"):
        p = sf.add_parser(name)
        p.add_argument("--approve-plan", dest="approve_plan")
        if name == "deploy":
            p.add_argument(
                "--bootstrap",
                action="store_true",
                help="run only 00_bootstrap_roles.sql with the bootstrap role",
            )
        p.set_defaults(fn=cmd_snowflake_live, bootstrap=False)

    sub.add_parser("report").set_defaults(fn=cmd_report)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except CliError as exc:
        emit(
            {**exc.payload, "exit_code": exc.code}
            if "exit_code" not in exc.payload
            else exc.payload
        )
        return exc.code
    except KeyboardInterrupt:
        return EXIT_INTERNAL
    except Exception as exc:  # internal error: type and message only, no locals
        emit(
            {
                "error": "internal",
                "type": type(exc).__name__,
                "detail": str(exc)[:300],
                "exit_code": EXIT_INTERNAL,
            }
        )
        return EXIT_INTERNAL


if __name__ == "__main__":
    raise SystemExit(main())
