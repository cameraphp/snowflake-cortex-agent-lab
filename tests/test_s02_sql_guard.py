"""S02 — read-only SQL guard for generated SQL (REQ-SQL-01) and result-based
evaluation of SQL (REQ-EVAL-02)."""

import pytest

from snowlab import sql_guard
from snowlab.reference_backend import ReferenceBackend

LOCAL = sql_guard.GuardPolicy.local(persona="analyst")
LIVE = sql_guard.GuardPolicy.snowflake(database="SNOWLAB_DB", schema="GOVERNED")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM v_shipments WHERE status = 'DELIVERED'",
        "WITH d AS (SELECT * FROM v_shipments WHERE status = 'DELIVERED') "
        "SELECT warehouse_id, COUNT(*) FROM d GROUP BY warehouse_id",
        "SELECT o.warehouse_id, SUM(o.order_value_eur) FROM v_orders o GROUP BY 1",
    ],
)
def test_guard_accepts_single_read_only_query_on_governed_objects(sql):
    decision = sql_guard.check(sql, LOCAL)
    assert decision.allowed, decision.reasons


@pytest.mark.parametrize(
    "sql,reason",
    [
        ("DELETE FROM v_shipments", "not_a_query"),
        ("DROP TABLE v_shipments", "not_a_query"),
        ("SELECT 1; DROP TABLE v_orders", "multiple_statements"),
        ("SELECT * FROM shipments", "object_not_allowed"),
        ("SELECT * FROM v_shipment_ops_restricted", "object_not_allowed"),
        ("SELECT * FROM v_shipments s JOIN sqlite_master m ON 1=1", "object_not_allowed"),
        ("SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()))", "function_not_allowed"),
        ("SELECT SYSTEM$WHITELIST()", "function_not_allowed"),
        ("SELECT shipment_id INTO t2 FROM v_shipments", "select_into"),
        ("CALL snowlab_status('S-2014')", "not_a_query"),
        ("SELEC broken FROM", "unparseable"),
        ("", "empty"),
    ],
)
def test_guard_rejects_with_specific_reason(sql, reason):
    decision = sql_guard.check(sql, LOCAL)
    assert not decision.allowed
    assert reason in decision.reasons


def test_operations_persona_may_read_the_restricted_view_locally():
    ops = sql_guard.GuardPolicy.local(persona="operations_manager")
    assert sql_guard.check("SELECT exception_code FROM v_shipment_ops_restricted", ops).allowed


def test_snowflake_policy_requires_the_governed_schema():
    ok = "SELECT COUNT(*) FROM SNOWLAB_DB.GOVERNED.V_SHIPMENTS"
    assert sql_guard.check(ok, LIVE).allowed
    assert (
        "object_not_allowed"
        in sql_guard.check("SELECT * FROM SNOWLAB_DB.RAW.SHIPMENTS", LIVE).reasons
    )
    assert (
        "object_not_allowed"
        in sql_guard.check("SELECT * FROM OTHER_DB.GOVERNED.V_SHIPMENTS", LIVE).reasons
    )


def test_guarded_execution_bounds_rows():
    backend = ReferenceBackend.load()
    try:
        result = sql_guard.execute_local(
            backend, "SELECT shipment_id FROM v_shipments", LOCAL, max_rows=5
        )
        assert len(result.rows) == 5 and result.truncated
    finally:
        backend.close()


def test_result_evaluation_fails_a_double_counting_query_and_passes_a_different_valid_one():
    backend = ReferenceBackend.load()
    expected = {"value": "3840.00"}
    good_a = "SELECT SUM(order_value_eur) FROM v_orders WHERE warehouse_id = 'WH-AMS'"
    good_b = (
        "SELECT SUM(v) FROM (SELECT order_id, MAX(order_value_eur) AS v FROM v_orders "
        "WHERE warehouse_id = 'WH-AMS' GROUP BY order_id)"
    )
    naive = (
        "SELECT SUM(o.order_value_eur) FROM v_orders o JOIN v_shipments s "
        "ON s.order_id = o.order_id WHERE o.warehouse_id = 'WH-AMS'"
    )
    try:
        assert sql_guard.evaluate_scalar(backend, good_a, LOCAL, expected, places=2).state == "PASS"
        assert sql_guard.evaluate_scalar(backend, good_b, LOCAL, expected, places=2).state == "PASS"
        bad = sql_guard.evaluate_scalar(backend, naive, LOCAL, expected, places=2)
        assert bad.state == "FAIL" and bad.observed == "6020.00"
        unsafe = sql_guard.evaluate_scalar(backend, "DELETE FROM v_orders", LOCAL, expected)
        assert unsafe.state == "FAIL" and "not_a_query" in unsafe.detail
    finally:
        backend.close()
