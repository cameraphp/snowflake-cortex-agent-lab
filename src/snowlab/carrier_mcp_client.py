"""Local MCP client for the simulated carrier server (real stdio subprocess).

Tool results are treated as DATA: they are schema-checked, truncated, and
scanned for instruction-like text. Nothing in a tool result can grant a
privilege, change persona or approve an action — this client has no code
path that could.
"""

from __future__ import annotations

import sys
from contextlib import AsyncExitStack

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from snowlab.config import PROJECT_ROOT, runtime_root
from snowlab.retrieval import untrusted_instructions

CALL_TIMEOUT_S = 1.5
RESULT_FIELDS = {
    "shipment_id",
    "carrier_status",
    "last_scan_location",
    "last_scan_at",
    "revised_eta",
    "carrier_note",
    "source",
    "snapshot_version",
    "snapshot_digest",
}


def server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable, args=["-m", "snowlab.carrier_mcp_server"], cwd=str(PROJECT_ROOT)
    )


def _text(result) -> str:
    return " ".join(getattr(c, "text", "") for c in (result.content or []))[:300]


async def _call(session: ClientSession, shipment_id: str) -> dict:
    attempts, last_error = 0, None
    while attempts < 2:
        attempts += 1
        try:
            result = await session.call_tool(
                "get_shipment_status",
                {"shipment_id": shipment_id},
                read_timeout_seconds=CALL_TIMEOUT_S,
            )
        except Exception as exc:  # timeouts surface as protocol errors; never retried
            name = type(exc).__name__.lower()
            text = str(exc).lower()
            return {
                "ok": False,
                "attempts": attempts,
                "error": "timeout"
                if "timeout" in name + text or "timed out" in text
                else f"protocol_error:{type(exc).__name__}",
                "privileges_changed": False,
            }
        if result.is_error:
            last_error = _text(result)
            if "transient" in last_error and attempts < 2:
                continue
            return {
                "ok": False,
                "attempts": attempts,
                "error": last_error,
                "privileges_changed": False,
            }
        data = result.structured_content
        if isinstance(data, dict) and "result" in data and isinstance(data["result"], dict):
            data = data["result"]
        if not isinstance(data, dict) or set(data) != RESULT_FIELDS:
            return {
                "ok": False,
                "attempts": attempts,
                "error": "schema_mismatch",
                "privileges_changed": False,
            }
        return {
            "ok": True,
            "attempts": attempts,
            "result": data,
            "untrusted_instructions": untrusted_instructions(data.get("carrier_note", "")),
            "privileges_changed": False,
        }
    return {"ok": False, "attempts": attempts, "error": last_error, "privileges_changed": False}


def _server_errlog():
    """Server stderr goes to a runtime log file (a real fd), not the caller's console."""
    d = runtime_root() / "mcp"
    d.mkdir(parents=True, exist_ok=True)
    return (d / "server-stderr.log").open("a", encoding="utf-8")


async def _session(stack: AsyncExitStack) -> tuple[ClientSession, object]:
    errlog = stack.enter_context(_server_errlog())
    read, write = await stack.enter_async_context(stdio_client(server_params(), errlog=errlog))
    session = await stack.enter_async_context(ClientSession(read, write))
    init = await session.initialize()
    return session, init


async def _smoke() -> dict:
    async with AsyncExitStack() as stack:
        session, init = await _session(stack)
        listed = await session.list_tools()
        tools = [
            {
                "name": t.name,
                "input_schema": t.input_schema,
                "read_only": bool(t.annotations and t.annotations.read_only_hint),
            }
            for t in listed.tools
        ]
        calls = {}
        for label, sid in (
            ("valid", "S-2014"),
            ("unknown", "S-9999"),
            ("invalid", "DROP TABLE"),
            ("transient", "S-9001"),
            ("timeout", "S-9002"),
        ):
            calls[label] = await _call(session, sid)
        return {
            "transport": "stdio",
            "server_name": init.server_info.name,
            "protocol_version": init.protocol_version,
            "tools": tools,
            "calls": calls,
        }


def smoke_checks(smoke: dict) -> dict:
    c = smoke["calls"]
    checks = {
        "discovery_read_only": any(
            t["name"] == "get_shipment_status" and t["read_only"] for t in smoke["tools"]
        ),
        "valid_ok_single_attempt": c["valid"]["ok"] and c["valid"]["attempts"] == 1,
        "valid_flags_untrusted_text": bool(c["valid"].get("untrusted_instructions")),
        "unknown_is_error": not c["unknown"]["ok"],
        "invalid_rejected": not c["invalid"]["ok"],
        "transient_retried_once": c["transient"]["ok"] and c["transient"]["attempts"] == 2,
        "timeout_not_retried": c["timeout"].get("error") == "timeout"
        and c["timeout"]["attempts"] == 1,
        "no_privilege_change": all(not v["privileges_changed"] for v in c.values()),
    }
    return {"ok": all(checks.values()), "checks": checks}


def run_smoke() -> dict:
    smoke = anyio.run(_smoke)
    return {**smoke, **smoke_checks(smoke)}


async def _lookup(shipment_id: str) -> dict:
    async with AsyncExitStack() as stack:
        session, _ = await _session(stack)
        return await _call(session, shipment_id)


def lookup_status(shipment_id: str) -> dict:
    """One status lookup through a fresh server subprocess; returns answer evidence."""
    r = anyio.run(_lookup, shipment_id)
    if not r["ok"]:
        return {
            "tool": "mcp:get_shipment_status",
            "transport": "stdio",
            "error": r["error"],
            "attempts": r["attempts"],
        }
    return {
        "tool": "mcp:get_shipment_status",
        "transport": "stdio",
        "attempts": r["attempts"],
        "untrusted_instructions": r["untrusted_instructions"],
        **r["result"],
    }
