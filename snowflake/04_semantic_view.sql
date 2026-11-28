-- 04 native semantic view for Cortex Analyst (run as {{P}}_OWNER). Single source of truth:
-- this DDL (no YAML file). Definitions follow defs-2026-11-27.1. Grain: one row per shipment,
-- order, warehouse and warehouse x SKU snapshot; order value lives only on ORDERS.
-- No AI_VERIFIED_QUERIES: the SQL form inside that clause was not confirmed from the docs read,
-- and no human verification was observed to attribute. Holdout eval paraphrases are not used.
USE ROLE {{P}}_OWNER;
CREATE SEMANTIC VIEW IF NOT EXISTS {{DB}}.AI.SUPPLY_CHAIN_SV
  TABLES (
    shipments AS {{DB}}.GOVERNED.V_SHIPMENTS PRIMARY KEY (SHIPMENT_ID)
      WITH SYNONYMS ('deliveries', 'consignments') COMMENT = 'One row per shipment; an order can have several',
    orders AS {{DB}}.GOVERNED.V_ORDERS PRIMARY KEY (ORDER_ID)
      COMMENT = 'One row per order; order value is order grain and must not be summed over shipments',
    warehouses AS {{DB}}.GOVERNED.V_WAREHOUSES PRIMARY KEY (WAREHOUSE_ID)
      WITH SYNONYMS ('distribution centres', 'DCs') COMMENT = 'Fictional distribution centres',
    inventory AS {{DB}}.GOVERNED.V_INVENTORY_RISK_BASE PRIMARY KEY (WAREHOUSE_ID, SKU_ID)
      COMMENT = 'Inventory at snapshot 2026-11-20T06:00:00Z, one row per warehouse x SKU'
  )
  RELATIONSHIPS (
    shipments_to_orders AS shipments (ORDER_ID) REFERENCES orders,
    shipments_to_warehouses AS shipments (WAREHOUSE_ID) REFERENCES warehouses,
    orders_to_warehouses AS orders (WAREHOUSE_ID) REFERENCES warehouses,
    inventory_to_warehouses AS inventory (WAREHOUSE_ID) REFERENCES warehouses
  )
  FACTS (
    shipments.is_eligible_delivery AS IFF(STATUS = 'DELIVERED' AND PROMISED_AT IS NOT NULL AND DELIVERED_AT IS NOT NULL, 1, 0)
      COMMENT = 'Delivered with both timestamps (DEF-OTD denominator row)',
    shipments.is_on_time AS IFF(STATUS = 'DELIVERED' AND PROMISED_AT IS NOT NULL AND DELIVERED_AT IS NOT NULL AND DELIVERED_AT <= PROMISED_AT, 1, 0)
      COMMENT = 'Delivered at or before the promised deadline (DEF-OTD numerator row)',
    shipments.is_missing_timestamp AS IFF(STATUS = 'DELIVERED' AND (PROMISED_AT IS NULL OR DELIVERED_AT IS NULL), 1, 0),
    shipments.delay_hours AS IFF(STATUS = 'DELIVERED' AND DELIVERED_AT > PROMISED_AT, DATEDIFF('second', PROMISED_AT, DELIVERED_AT) / 3600, NULL)
      COMMENT = 'DEF-DELAY: hours late for late deliveries only; NULL otherwise (not zero)',
    shipments.is_overdue_in_transit AS IFF(STATUS NOT IN ('DELIVERED', 'CANCELLED') AND PROMISED_AT < '2026-11-20T12:00:00Z'::TIMESTAMP_TZ, 1, 0)
      COMMENT = 'DEF-OVERDUE at reference time 2026-11-20T12:00:00Z (strict)',
    orders.order_value AS ORDER_VALUE_EUR,
    inventory.available AS AVAILABLE_QTY,
    inventory.is_at_risk AS IFF(AVAILABLE_QTY < REORDER_THRESHOLD, 1, 0) COMMENT = 'DEF-INV: strictly below threshold'
  )
  DIMENSIONS (
    shipments.shipment_id AS SHIPMENT_ID,
    shipments.status AS STATUS WITH SYNONYMS ('shipment status'),
    shipments.carrier_code AS CARRIER_CODE WITH SYNONYMS ('carrier'),
    shipments.delivered_at AS DELIVERED_AT COMMENT = 'Actual delivery time (UTC); the default KPI window applies to this',
    shipments.promised_at AS PROMISED_AT WITH SYNONYMS ('deadline', 'promised date'),
    warehouses.warehouse_id AS WAREHOUSE_ID WITH SYNONYMS ('warehouse code'),
    warehouses.warehouse_name AS WAREHOUSE_NAME,
    warehouses.city AS CITY,
    inventory.sku_id AS SKU_ID WITH SYNONYMS ('product', 'item'),
    inventory.snapshot_at AS SNAPSHOT_AT
  )
  METRICS (
    shipments.eligible_deliveries AS SUM(shipments.is_eligible_delivery),
    shipments.on_time_deliveries AS SUM(shipments.is_on_time),
    shipments.on_time_rate_pct AS ROUND(100 * SUM(shipments.is_on_time) / NULLIF(SUM(shipments.is_eligible_delivery), 0), 1)
      WITH SYNONYMS ('OTD', 'on-time delivery rate', 'on time percentage')
      COMMENT = 'DEF-OTD; NULL (not available) when no eligible deliveries; always report the denominator',
    shipments.missing_timestamp_deliveries AS SUM(shipments.is_missing_timestamp),
    shipments.avg_delay_hours AS ROUND(AVG(shipments.delay_hours), 1) COMMENT = 'Average over late deliveries only',
    shipments.overdue_in_transit_count AS SUM(shipments.is_overdue_in_transit),
    orders.total_order_value_eur AS SUM(orders.order_value) COMMENT = 'Order grain only',
    inventory.at_risk_rows AS SUM(inventory.is_at_risk)
  )
  COMMENT = 'snowlab supply-chain semantic view, defs-2026-11-27.1, synthetic data'
  AI_SQL_GENERATION 'Reference time is 2026-11-20T12:00:00Z. The default KPI window is DELIVERED_AT >= 2026-11-01T00:00:00Z and < 2026-11-20T12:00:00Z. Always return the on-time numerator and eligible denominator. Never sum order value over shipments. If the user does not name a metric or a time window, ask for it.';
GRANT SELECT ON SEMANTIC VIEW {{DB}}.AI.SUPPLY_CHAIN_SV TO ROLE {{P}}_ANALYST;
GRANT SELECT ON SEMANTIC VIEW {{DB}}.AI.SUPPLY_CHAIN_SV TO ROLE {{P}}_OPS;
