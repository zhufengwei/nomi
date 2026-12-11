-- Pre-migration audit for 0015_relation_identity.
-- Read-only. Run on a verified copy before applying the migration.
-- Any non-zero blocker count requires explicit reconciliation. The migration
-- refuses to pick one relation when several match.

-- 1. Product factory relations missing an enterprise identity.
SELECT 'product_factory_relation_missing_enterprise' AS finding, count(*) AS row_count
FROM product_factory_relation
WHERE enterprise_id IS NULL;

-- 2. Candidate enterprise factory relations per product factory relation.
--    candidate_count must be exactly 1.
SELECT 'product_factory_relation_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT pfr.id, count(efr.id) AS candidate_count
    FROM product_factory_relation AS pfr
    LEFT JOIN enterprise_factory_relation AS efr
      ON efr.enterprise_id = pfr.enterprise_id
     AND efr.factory_profile_id = pfr.factory_profile_id
    GROUP BY pfr.id
) AS candidates;

-- 3. Rows needing manual mapping: every candidate relation with its identity.
SELECT pfr.id AS product_factory_relation_id,
       pfr.product_id,
       pfr.factory_profile_id,
       pfr.enterprise_id,
       pfr.production_relation_type,
       efr.id AS candidate_enterprise_factory_relation_id,
       efr.relation_type,
       efr.relation_status,
       efr.created_at
FROM product_factory_relation AS pfr
JOIN enterprise_factory_relation AS efr
  ON efr.enterprise_id = pfr.enterprise_id
 AND efr.factory_profile_id = pfr.factory_profile_id
WHERE (
    SELECT count(*)
    FROM enterprise_factory_relation AS efr2
    WHERE efr2.enterprise_id = pfr.enterprise_id
      AND efr2.factory_profile_id = pfr.factory_profile_id
) <> 1
ORDER BY pfr.id, efr.created_at, efr.id;

-- 4. Product factory relations whose stored relation identity does not match.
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

-- 5. Group productions and their product factory relation candidate count.
SELECT 'group_production_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT gp.id, count(pfr.id) AS candidate_count
    FROM group_production AS gp
    LEFT JOIN product_factory_relation AS pfr
      ON pfr.product_id = gp.product_id
     AND pfr.factory_profile_id = gp.factory_profile_id
     AND pfr.enterprise_id = gp.enterprise_id
    GROUP BY gp.id
) AS candidates;

-- 6. Group productions needing manual mapping, with candidate rows.
SELECT gp.id AS group_production_id,
       gp.product_id,
       gp.factory_profile_id,
       gp.enterprise_id,
       pfr.id AS candidate_product_factory_relation_id,
       pfr.production_relation_type,
       pfr.relation_status,
       pfr.created_at
FROM group_production AS gp
JOIN product_factory_relation AS pfr
  ON pfr.product_id = gp.product_id
 AND pfr.factory_profile_id = gp.factory_profile_id
 AND pfr.enterprise_id = gp.enterprise_id
WHERE (
    SELECT count(*)
    FROM product_factory_relation AS pfr2
    WHERE pfr2.product_id = gp.product_id
      AND pfr2.factory_profile_id = gp.factory_profile_id
      AND pfr2.enterprise_id = gp.enterprise_id
) <> 1
ORDER BY gp.id, pfr.created_at, pfr.id;

-- 7. Group productions whose stored relation identity does not match its triple.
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
