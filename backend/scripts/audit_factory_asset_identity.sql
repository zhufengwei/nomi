-- Pre-migration audit for 0017_factory_assets.
-- Read-only. Any non-zero count blocks 0017 until the rows are reconciled.

SELECT 'factory_facility_duplicate_pair' AS finding, count(*) AS row_count
FROM (
    SELECT factory_profile_id, facility_id
    FROM factory_profile_facility
    GROUP BY factory_profile_id, facility_id
    HAVING count(*) > 1
) AS duplicates;

SELECT 'equipment_facility_not_linked_to_factory' AS finding, count(*) AS row_count
FROM factory_equipment_profile AS equipment
WHERE equipment.facility_id IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM factory_profile_facility AS link
      WHERE link.factory_profile_id = equipment.factory_profile_id
        AND link.facility_id = equipment.facility_id
  );

SELECT 'production_line_facility_not_linked_to_factory' AS finding, count(*) AS row_count
FROM factory_production_line AS line
WHERE line.facility_id IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM factory_profile_facility AS link
      WHERE link.factory_profile_id = line.factory_profile_id
        AND link.facility_id = line.facility_id
  );

SELECT 'process_equipment_cross_factory' AS finding, count(*) AS row_count
FROM factory_process_equipment AS bridge
JOIN factory_process_capability AS capability
  ON capability.id = bridge.process_capability_id
JOIN factory_equipment_profile AS equipment
  ON equipment.id = bridge.equipment_profile_id
WHERE capability.factory_profile_id <> equipment.factory_profile_id;

SELECT 'capacity_line_cross_factory' AS finding, count(*) AS row_count
FROM factory_capacity_record AS capacity
JOIN factory_production_line AS line ON line.id = capacity.production_line_id
WHERE line.factory_profile_id <> capacity.factory_profile_id;

SELECT 'capacity_product_without_factory_relation' AS finding, count(*) AS row_count
FROM factory_capacity_record AS capacity
WHERE capacity.product_id IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM product_factory_relation AS pfr
      WHERE pfr.product_id = capacity.product_id
        AND pfr.factory_profile_id = capacity.factory_profile_id
  );
