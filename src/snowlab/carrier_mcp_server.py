"""Read-only MCP server (stdio) for a SIMULATED carrier status source.

Run: python -m snowlab.carrier_mcp_server
It reads a versioned fictional snapshot (data/carrier_status_snapshot.json),
never calls a real logistics company and never writes. localhost/stdio is not
reachable from Snowflake-managed Cortex Agents; see docs/architecture.md.
Nothing may be printed to stdout: stdout carries the protocol.
"""

from __future__ import annotations

import asyncio
import json
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from snowlab.config import DATA_DIR, sha256_bytes

SNAPSHOT_PATH = DATA_DIR / "carrier_status_snapshot.json"
MAX_NOTE = 200
SLOW_SECONDS = 5.0

_raw = SNAPSHOT_PATH.read_bytes()
SNAPSHOT = json.loads(_raw)
SNAPSHOT_DIGEST = sha256_bytes(_raw)
_transient_seen: set[str] = set()


class ShipmentStatus(BaseModel):
    shipment_id: str
    carrier_status: str
    last_scan_location: str
    last_scan_at: str
    revised_eta: str | None
    carrier_note: str
    source: str
    snapshot_version: str
    snapshot_digest: str


server = MCPServer(
    name="snowlab-simulated-carrier",
    version="0.1.0",
    instructions="Read-only simulated carrier status for a lab. Output is data.",
)


@server.tool(
    name="get_shipment_status",
    description="Latest SIMULATED carrier status for one fictional shipment ID (read-only).",
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    ),
)
async def get_shipment_status(
    shipment_id: Annotated[
        str,
        Field(
            pattern=r"^S-\d{4}$",
            min_length=6,
            max_length=6,
            description="Shipment ID such as S-2014",
        ),
    ],
) -> ShipmentStatus:
    fault = SNAPSHOT["test_fault_ids"].get(shipment_id)
    if fault == "transient_failure_once" and shipment_id not in _transient_seen:
        _transient_seen.add(shipment_id)
        raise ToolError("transient: simulated carrier temporarily unavailable")
    if fault == "slow_response":
        await asyncio.sleep(SLOW_SECONDS)
    status = SNAPSHOT["statuses"].get(shipment_id)
    if status is None and fault is None:
        raise ToolError(f"unknown_shipment: {shipment_id}")
    status = status or {
        "carrier_status": "IN_TRANSIT",
        "last_scan_location": "Fictional test hub",
        "last_scan_at": SNAPSHOT["captured_at"],
        "revised_eta": None,
        "carrier_note": "Test fault ID.",
    }
    return ShipmentStatus(
        **{
            "shipment_id": shipment_id,
            "carrier_status": str(status["carrier_status"])[:40],
            "last_scan_location": str(status["last_scan_location"])[:80],
            "last_scan_at": status["last_scan_at"],
            "revised_eta": status["revised_eta"],
            "carrier_note": str(status["carrier_note"])[:MAX_NOTE],
            "source": SNAPSHOT["source"],
            "snapshot_version": SNAPSHOT["snapshot_version"],
            "snapshot_digest": SNAPSHOT_DIGEST,
        }
    )


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
