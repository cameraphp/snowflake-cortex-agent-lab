"""S01 — fixture integrity and KPI contracts (defs-2026-11-27.1).

Expected values are hand-computed from data/*.csv and written as literals;
they are not produced by the code under test.
"""

import pytest

from snowlab import fixtures, reference_backend


@pytest.fixture(scope="module")
def ref():
    backend = reference_backend.ReferenceBackend.load()
    yield backend
    backend.close()


def test_fixture_counts_keys_and_integrity():
    report = fixtures.validate()
    assert report.ok, report.problems
    assert report.counts == {
        "warehouses": 3,
        "orders": 18,
        "shipments": 24,
        "skus": 6,
        "inventory_snapshot": 18,
        "shipment_ops": 7,
        "policy_chunks": 9,
        "policy_documents": 8,
    }
    assert len(report.checksum) == 64


def test_fixture_integrity_detects_a_dangling_reference(tmp_path):
    for name in fixtures.TABLE_FILES.values():
        (tmp_path / name).write_bytes((fixtures.DATA_DIR / name).read_bytes())
    ships = tmp_path / "shipments.csv"
    ships.write_text(
        ships.read_text(encoding="utf-8").replace("S-2024,O-1018", "S-2024,O-9999"),
        encoding="utf-8",
    )
    report = fixtures.validate(tmp_path)
    assert not report.ok
    assert any("O-9999" in p for p in report.problems)


def test_on_time_rate_default_window(ref):
    r = ref.on_time_rate()
    assert (r.numerator, r.denominator) == (9, 13)
    assert r.percent == 69.2
    assert r.missing_timestamps == 2
    assert r.status == "ok"


def test_on_time_rate_by_warehouse_and_ranking(ref):
    ranking = ref.warehouse_on_time_ranking()
    assert [(w.warehouse_id, w.percent, w.denominator, w.rank) for w in ranking] == [
        ("WH-WAW", 80.0, 5, 1),
        ("WH-AMS", 75.0, 4, 2),
        ("WH-MAD", 50.0, 4, 3),
    ]


def test_zero_denominator_is_not_available_and_a_real_zero_is_zero(ref):
    oct_window = ("2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z")
    mad = ref.on_time_rate(warehouse_id="WH-MAD", window=oct_window)
    assert mad.status == "not_available" and mad.percent is None and mad.denominator == 0
    ams = ref.on_time_rate(warehouse_id="WH-AMS", window=oct_window)
    assert (ams.numerator, ams.denominator, ams.percent) == (0, 1, 0.0)


def test_overdue_in_transit_uses_strict_reference_boundary(ref):
    assert ref.overdue_in_transit() == ["S-2005", "S-2014", "S-2015", "S-2023"]


def test_delivery_delay_of_late_shipments(ref):
    d = ref.delivery_delay()
    assert d.late_shipments == {"S-2002": 16.5, "S-2009": 18.0, "S-2011": 48.0, "S-2020": 12.0}
    assert d.average_hours == 23.6
    assert d.max_hours == 48.0


def test_inventory_risk_strictly_below_threshold(ref):
    assert ref.inventory_risk() == [
        ("WH-AMS", "SKU-B200", 35, 40),
        ("WH-MAD", "SKU-A100", 45, 50),
        ("WH-MAD", "SKU-E500", 10, 25),
        ("WH-WAW", "SKU-D400", 19, 20),
    ]


def test_order_value_is_aggregated_at_order_grain(ref):
    assert ref.order_value_total(warehouse_id="WH-AMS") == "3840.00"
    assert ref.order_value_total() == "14570.00"
