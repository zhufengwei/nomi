-- Pre-migration audit for 0015_relation_identity.
-- Read-only. Run on a verified copy before applying the migration.
-- Any non-zero count is a blocker until the rows are reconciled explicitly.

-- 1. Product factory relations missing an enterprise identity.
SELECT 'product_factory_relation_missing_enterprise' AS finding, count(*) AS row_count
FROM product_factory_relation
WHERE enterprise_id IS NULL;

-- 2. Product factory relations with no enterprise factory relation.
SELECT 'product_factory_relation_without_enterprise_relation' AS finding, count(*) AS row_count
FROM product_factory_relation AS pfr
WHERE pfr.enterprise_id IS NOT NULL
  AND NOT EXISTS (
      SELECT 1
      FROM enterprise_factory_relation AS efr
      WHERE efr.enterprise_id = pfr.enterprise_id
        AND efr.factory_profile_id = pfr.factory_profile_id
  );

-- 3. Product factory relations whose selected relation identity does not match.
SELECT 'product_factory_relation_identity_mismatch' AS finding, count(*) AS row_count
FROM product_factory_relation AS pfr
LEFT JOIN enterprise_factory_relation AS efr
  ON efr.id = pfr.enterprise_factory_relation_id
WHERE pfr.enterprise_factory_relation_id IS NOT NULL
  AND (
      efr.id IS NULL
      OR efr.enterprise_id <> pfr.enterprise_id
      OR efr.factory_profile_id <> pfr.factory_profile_id
  );

-- 4. Group productions with no matching product factory relation.
SELECT 'group_production_without_product_factory_relation' AS finding, count(*) AS row_count
FROM group_production AS gp
WHERE NOT EXISTS (
    SELECT 1
    FROM product_factory_relation AS pfr
    WHERE pfr.product_id = gp.product_id
      AND pfr.factory_profile_id = gp.factory_profile_id
      AND pfr.enterprise_id = gp.enterprise_id
);

-- 5. Group productions whose stored relation identity does not match its triple.
SELECT 'group_production_relation_identity_mismatch' AS finding, count(*) AS row_count
FROM group_production AS gp
LEFT JOIN product_factory_relation AS pfr
  ON pfr.id = gp.product_factory_relation_id
WHERE gp.product_factory_relation_id IS NOT NULL
  AND (
      pfr.id IS NULL
      OR pfr.product_id <> gp.product_id
      OR pfr.factory_profile_id <> gp.factory_profile_id
      OR pfr.enterprise_id <> gp.enterprise_id
  );
