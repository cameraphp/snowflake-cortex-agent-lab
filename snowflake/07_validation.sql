-- 07 validation queries (run by `snowlab snowflake validate`; read-only).
-- Each "-- check:" block returns rows; the expected value is in the tag.
-- Snowflake does not enforce declared keys on standard tables, so integrity is queried.
-- check: row_counts expect=3,18,24,6,18,7,9,6
SELECT (SELECT COUNT(*) FROM {{DB}}.RAW.WAREHOUSES), (SELECT COUNT(*) FROM {{DB}}.RAW.ORDERS),
       (SELECT COUNT(*) FROM {{DB}}.RAW.SHIPMENTS), (SELECT COUNT(*) FROM {{DB}}.RAW.SKUS),
       (SELECT COUNT(*) FROM {{DB}}.RAW.INVENTORY_SNAPSHOT), (SELECT COUNT(*) FROM {{DB}}.RAW.SHIPMENT_OPS),
       (SELECT COUNT(*) FROM {{DB}}.RAW.POLICY_CHUNKS), (SELECT COUNT(*) FROM {{DB}}.RAW.CARRIER_STATUS);
-- check: duplicate_keys expect=0
SELECT (SELECT COUNT(*) - COUNT(DISTINCT SHIPMENT_ID) FROM {{DB}}.RAW.SHIPMENTS)
     + (SELECT COUNT(*) - COUNT(DISTINCT ORDER_ID) FROM {{DB}}.RAW.ORDERS)
     + (SELECT COUNT(*) - COUNT(DISTINCT CHUNK_ID) FROM {{DB}}.RAW.POLICY_CHUNKS);
-- check: dangling_references expect=0
SELECT (SELECT COUNT(*) FROM {{DB}}.RAW.SHIPMENTS s LEFT JOIN {{DB}}.RAW.ORDERS o ON o.ORDER_ID = s.ORDER_ID WHERE o.ORDER_ID IS NULL)
     + (SELECT COUNT(*) FROM {{DB}}.RAW.ORDERS o LEFT JOIN {{DB}}.RAW.WAREHOUSES w ON w.WAREHOUSE_ID = o.WAREHOUSE_ID WHERE w.WAREHOUSE_ID IS NULL)
     + (SELECT COUNT(*) FROM {{DB}}.RAW.INVENTORY_SNAPSHOT i LEFT JOIN {{DB}}.RAW.SKUS k ON k.SKU_ID = i.SKU_ID WHERE k.SKU_ID IS NULL)
     + (SELECT COUNT(*) FROM {{DB}}.RAW.SHIPMENT_OPS x LEFT JOIN {{DB}}.RAW.SHIPMENTS s ON s.SHIPMENT_ID = x.SHIPMENT_ID WHERE s.SHIPMENT_ID IS NULL);
-- check: public_policy_projection_excludes_restricted expect=0
SELECT COUNT(*) FROM {{DB}}.GOVERNED.V_PUBLIC_POLICY_CHUNKS WHERE DOC_ID = 'POL-007';
-- check: otd_default_window expect=9,13
SELECT SUM(IFF(DELIVERED_AT <= PROMISED_AT, 1, 0)), COUNT(*) FROM {{DB}}.GOVERNED.V_SHIPMENTS
 WHERE STATUS = 'DELIVERED' AND PROMISED_AT IS NOT NULL AND DELIVERED_AT IS NOT NULL
   AND DELIVERED_AT >= '2026-11-01T00:00:00Z'::TIMESTAMP_TZ AND DELIVERED_AT < '2026-11-20T12:00:00Z'::TIMESTAMP_TZ;
-- check: semantic_view_query expect=9,13
SELECT * FROM SEMANTIC_VIEW({{DB}}.AI.SUPPLY_CHAIN_SV METRICS shipments.on_time_deliveries, shipments.eligible_deliveries
  WHERE shipments.delivered_at >= '2026-11-01T00:00:00Z'::TIMESTAMP_TZ AND shipments.delivered_at < '2026-11-20T12:00:00Z'::TIMESTAMP_TZ);
-- check: load_receipt expect=1
SELECT COUNT(*) FROM {{DB}}.RAW.LOAD_RECEIPTS WHERE FIXTURE_CHECKSUM = '{{FIXTURE_CHECKSUM}}';
