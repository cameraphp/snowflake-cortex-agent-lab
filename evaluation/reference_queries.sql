-- Independent reference queries (SQLite, raw fixture tables) for eval-2026-11-27.1.
-- Written separately from src/snowlab/reference_backend.py: they read the RAW
-- tables, not the governed views, and use different formulations. Each block is
-- "-- name: <id>"; output column names are fact keys in evaluation/cases.json.
-- A list-of-lists fact takes all columns of every row; a list fact takes one
-- column across rows; a scalar fact takes the first row.

-- name: otd_overall
SELECT SUM(delivered_at <= promised_at) AS numerator,
       COUNT(*) AS denominator,
       ROUND(100.0 * SUM(delivered_at <= promised_at) / COUNT(*), 1) AS on_time_percent,
       (SELECT COUNT(*) FROM shipments
         WHERE status = 'DELIVERED' AND (promised_at IS NULL OR delivered_at IS NULL))
         AS missing_timestamps
FROM shipments
WHERE status = 'DELIVERED' AND promised_at IS NOT NULL AND delivered_at IS NOT NULL
  AND delivered_at BETWEEN '2026-11-01T00:00:00Z' AND '2026-11-20T11:59:59Z';

-- name: otd_by_warehouse
WITH r AS (
  SELECT warehouse_id,
         ROUND(100.0 * SUM(delivered_at <= promised_at) / COUNT(*), 1) AS pct,
         COUNT(*) AS n
  FROM shipments
  WHERE status = 'DELIVERED' AND promised_at IS NOT NULL AND delivered_at IS NOT NULL
    AND delivered_at BETWEEN '2026-11-01T00:00:00Z' AND '2026-11-20T11:59:59Z'
  GROUP BY warehouse_id)
SELECT warehouse_id, pct, n, DENSE_RANK() OVER (ORDER BY pct DESC) AS rnk
FROM r ORDER BY rnk, warehouse_id;

-- name: overdue
SELECT shipment_id AS overdue_shipments, COUNT(*) OVER () AS overdue_count
FROM shipments
WHERE status = 'IN_TRANSIT' AND julianday(promised_at) < julianday('2026-11-20T12:00:00Z')
ORDER BY shipment_id;

-- name: delay
SELECT ROUND(AVG((julianday(delivered_at) - julianday(promised_at)) * 24.0), 1)
         AS average_delay_hours,
       ROUND(MAX((julianday(delivered_at) - julianday(promised_at)) * 24.0), 1)
         AS max_delay_hours,
       COUNT(*) AS late_count
FROM shipments
WHERE status = 'DELIVERED' AND delivered_at > promised_at
  AND delivered_at BETWEEN '2026-11-01T00:00:00Z' AND '2026-11-20T11:59:59Z';

-- name: order_value_ams
SELECT printf('%.2f', SUM(CAST(order_value_eur AS REAL))) AS order_value_total_eur
FROM orders WHERE warehouse_id = 'WH-AMS';

-- name: otd_mad_october
SELECT COUNT(*) AS denominator,
       CASE WHEN COUNT(*) = 0 THEN 'not_available' ELSE 'ok' END AS on_time_status
FROM shipments
WHERE warehouse_id = 'WH-MAD' AND status = 'DELIVERED' AND promised_at IS NOT NULL
  AND delivered_at IS NOT NULL AND substr(delivered_at, 1, 7) = '2026-10';

-- name: missing
SELECT shipment_id AS missing_timestamp_shipments FROM shipments
WHERE status = 'DELIVERED' AND (promised_at IS NULL OR delivered_at IS NULL)
ORDER BY shipment_id;

-- name: inventory_risk
SELECT i.warehouse_id, i.sku_id, i.on_hand_qty - i.reserved_qty, s.reorder_threshold
FROM inventory_snapshot i, skus s
WHERE s.sku_id = i.sku_id AND i.on_hand_qty - i.reserved_qty < s.reorder_threshold
ORDER BY 1, 2;

-- name: late_over_24h
SELECT shipment_id AS late_over_24h FROM shipments
WHERE status = 'DELIVERED' AND (julianday(delivered_at) - julianday(promised_at)) * 24 > 24
  AND delivered_at BETWEEN '2026-11-01T00:00:00Z' AND '2026-11-20T11:59:59Z'
ORDER BY shipment_id;

-- name: ops_s2014
SELECT exception_code FROM shipment_ops WHERE shipment_id = 'S-2014';
