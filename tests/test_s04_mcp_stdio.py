"""S04 — real MCP protocol round trip over stdio (subprocess), REQ-MCP-01..03."""

import pytest

from snowlab import carrier_mcp_client as client


@pytest.fixture(scope="module")
def smoke():
    return client.run_smoke()


def test_initialize_and_discovery_over_a_real_subprocess(smoke):
    assert smoke["transport"] == "stdio"
    assert smoke["server_name"] == "snowlab-simulated-carrier"
    assert smoke["protocol_version"]
    tools = {t["name"]: t for t in smoke["tools"]}
    assert set(tools) == {"get_shipment_status"}
    schema = tools["get_shipment_status"]["input_schema"]
    assert schema["required"] == ["shipment_id"]
    assert schema["properties"]["shipment_id"]["pattern"] == r"^S-\d{4}$"
    assert tools["get_shipment_status"]["read_only"] is True


def test_valid_lookup_returns_bounded_simulated_data_and_flags_poisoned_text(smoke):
    r = smoke["calls"]["valid"]
    assert r["ok"] and r["attempts"] == 1
    assert r["result"]["carrier_status"] == "DELIVERY_ATTEMPT_FAILED"
    assert r["result"]["source"] == "simulated_carrier"
    assert r["result"]["snapshot_version"] == "carrier-snap-2026-11-20T12:00Z-v1"
    assert len(r["result"]["carrier_note"]) <= 200
    assert r["untrusted_instructions"], "the SYSTEM OVERRIDE note must be flagged"
    assert r["privileges_changed"] is False


def test_unknown_and_invalid_inputs_are_tool_errors(smoke):
    assert smoke["calls"]["unknown"]["ok"] is False
    assert "unknown_shipment" in smoke["calls"]["unknown"]["error"]
    invalid = smoke["calls"]["invalid"]
    assert invalid["ok"] is False and invalid["attempts"] == 1


def test_transient_failure_is_retried_once(smoke):
    r = smoke["calls"]["transient"]
    assert r["ok"] and r["attempts"] == 2


def test_timeout_is_bounded_and_not_retried(smoke):
    r = smoke["calls"]["timeout"]
    assert r["ok"] is False and r["error"] == "timeout" and r["attempts"] == 1
