-- ===========================================================================
-- Enterprise Upload Lifecycle V1 — read-only backfill preview (DESIGN ONLY)
--
-- STATUS: DESIGN ONLY. NOT EXECUTED. NOT ALEMBIC-MANAGED. DO NOT RUN IN
--         PRODUCTION. This file is the preflight described by §11.28 of
--         ENTERPRISE_UPLOAD_LIFECYCLE_V1.md and referenced by PART D of
--         ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql.
--
-- The migration NEVER calls this file. It writes nothing: every statement is a
-- pure SELECT/CTE query (no CREATE TEMP TABLE, no side-effecting function, no
-- explicit lock), the transaction is READ ONLY, and the final ROLLBACK is
-- defensive. It reports the counts the D.1 (owner), D.2 (version metadata) and
-- D.3 (scan state) backfills would affect, plus the D.3 mapping
-- classification, so tests 99/100/102 can assert an executable preflight
-- instead of an assumed "dry-run" switch that the migration does not have.
--
-- Run (preflight only; requires an existing schema at the migration baseline):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
--     -f docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql
--
-- Exit behavior: with ON_ERROR_STOP=1 any error (including 25006 from a write
-- attempt, though there is none) exits non-zero; a successful preview exits 0
-- after ROLLBACK. The output is written to stdout, one row per metric.
--   stage  : owner | version_metadata | scan_state
--   metric : see the per-stage blocks below
--   class  : NULL unless the metric is a classification
--
-- Snapshot semantics: REPEATABLE READ gives one stable MVCC snapshot; no
-- explicit table locks are taken. The output is a preflight snapshot, not a
-- strong-consistency promise for a later backfill. Equality with the actual
-- backfill (test 102) is asserted on a quiescent test database; with
-- concurrent writers, only the classification counts are interpretable.
--
-- Parity rule: every candidate/update predicate below is copied from D.1–D.3;
-- precheck_multiple_pairs mirrors the B.2 global blocker predicate instead.
-- If D.1–D.3 or B.2 change, this file must change in the same commit.
-- ===========================================================================

BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

WITH
-- ---------------------------------------------------------------------------
-- Owner candidates (mirrors D.1 and B.1)
-- ---------------------------------------------------------------------------
owner_candidates AS (
    SELECT a.file_asset_id, sa.enterprise_id
    FROM supplier_application_attachment a
    JOIN supplier_application sa ON sa.id = a.application_id
    WHERE sa.enterprise_id IS NOT NULL
    UNION
    SELECT r.file_asset_id, r.enterprise_id
    FROM file_asset_relation r
    WHERE r.enterprise_id IS NOT NULL
    UNION
    SELECT r.file_asset_id, efr.enterprise_id
    FROM file_asset_relation r
    JOIN enterprise_factory_relation efr
      ON efr.factory_profile_id = r.factory_profile_id
     AND efr.relation_status = 'active'
    UNION
    SELECT r.file_asset_id, p.enterprise_id
    FROM file_asset_relation r
    JOIN product p ON p.id = r.product_id
    UNION
    SELECT pi.file_asset_id, pi.enterprise_id
    FROM product_image pi
),
owner_all AS (
    SELECT fa.id,
           count(DISTINCT c.enterprise_id) AS candidate_count
    FROM file_asset fa
    LEFT JOIN owner_candidates c ON c.file_asset_id = fa.id
    WHERE fa.ownership_scope = 'enterprise_owned'
    GROUP BY fa.id
),
owner_null AS (
    SELECT oa.id, oa.candidate_count
    FROM owner_all oa
    JOIN file_asset fa ON fa.id = oa.id
    WHERE fa.owner_enterprise_id IS NULL
),

-- ---------------------------------------------------------------------------
-- Version metadata pairs (mirrors D.2)
-- ---------------------------------------------------------------------------
version_pairs AS (
    SELECT DISTINCT file_asset_version_id, file_name, detected_mime_type
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND deleted_at IS NULL
),
version_counted AS (
    SELECT file_asset_version_id, file_name, detected_mime_type,
           count(*) OVER (PARTITION BY file_asset_version_id) AS pair_count
    FROM version_pairs
),
version_scoped AS (
    SELECT v.id,
           (v.original_name IS NULL AND v.detected_mime_type IS NULL) AS both_null,
           max(vc.pair_count) AS pair_count
    FROM file_asset_version v
    LEFT JOIN version_counted vc ON vc.file_asset_version_id = v.id
    WHERE v.original_name IS NULL OR v.detected_mime_type IS NULL
    GROUP BY v.id, v.original_name, v.detected_mime_type
),

-- ---------------------------------------------------------------------------
-- Scan-state inputs and mapping (mirrors D.3)
-- ---------------------------------------------------------------------------
scan_pairs AS (
    SELECT DISTINCT file_asset_version_id, scan_status, attachment_status
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND deleted_at IS NULL
),
scan_counted AS (
    SELECT file_asset_version_id, scan_status, attachment_status,
           count(*) OVER (PARTITION BY file_asset_version_id) AS pair_count
    FROM scan_pairs
),
scan_unique_pairs AS (
    SELECT file_asset_version_id, scan_status, attachment_status
    FROM scan_counted
    WHERE pair_count = 1
),
scan_conflicting AS (
    SELECT DISTINCT file_asset_version_id
    FROM scan_counted
    WHERE pair_count > 1
),
scan_live_job AS (
    SELECT DISTINCT file_asset_version_id
    FROM supplier_attachment_scan_job
    WHERE status IN ('queued', 'submitted')
),
scan_mapping(scan_status, attachment_status, canonical_scan, canonical_availability) AS (
    VALUES
        ('clean',       'available',          'clean',       'available'),
        ('infected',    'quarantined',        'infected',    'quarantined'),
        ('infected',    'pending_validation', 'infected',    'quarantined'),
        ('infected',    'available',          'infected',    'quarantined'),
        ('infected',    'rejected',           'infected',    'quarantined'),
        ('infected',    'legacy_unverified',  'infected',    'quarantined'),
        ('infected',    'deleted',            'infected',    'quarantined'),
        ('pending',     'pending_validation', 'pending',     'unavailable'),
        ('error',       'pending_validation', 'error',       'unavailable'),
        ('not_scanned', 'pending_validation', 'not_scanned', 'unavailable'),
        ('unknown',     'pending_validation', 'unknown',     'unavailable'),
        ('not_scanned', 'legacy_unverified',  'not_scanned', 'unavailable'),
        ('unknown',     'legacy_unverified',  'unknown',     'unavailable'),
        ('not_scanned', 'rejected',           'unknown',     'unavailable'),
        ('error',       'rejected',           'unknown',     'unavailable'),
        ('unknown',     'rejected',           'unknown',     'unavailable'),
        ('not_scanned', 'deleted',            'unknown',     'unavailable'),
        ('error',       'deleted',            'unknown',     'unavailable'),
        ('unknown',     'deleted',            'unknown',     'unavailable')
),
scan_computed AS (
    SELECT v.id,
           CASE
               WHEN v.sha256 IS NULL THEN 'not_scanned'
               WHEN sc.file_asset_version_id IS NOT NULL THEN 'unknown'
               WHEN su.file_asset_version_id IS NULL
                AND sl.file_asset_version_id IS NOT NULL THEN 'pending'
               WHEN su.file_asset_version_id IS NULL THEN 'not_scanned'
               ELSE COALESCE(m.canonical_scan, 'unknown')
           END AS canonical_scan,
           CASE
               WHEN v.sha256 IS NOT NULL
                AND m.canonical_availability = 'available' THEN 'available'
               WHEN v.sha256 IS NOT NULL
                AND m.canonical_availability = 'quarantined' THEN 'quarantined'
               ELSE 'unavailable'
           END AS canonical_availability
    FROM file_asset_version v
    LEFT JOIN scan_unique_pairs su
      ON su.file_asset_version_id = v.id
    LEFT JOIN scan_conflicting sc
      ON sc.file_asset_version_id = v.id
    LEFT JOIN scan_mapping m
      ON m.scan_status = su.scan_status
     AND m.attachment_status = su.attachment_status
    LEFT JOIN scan_live_job sl
      ON sl.file_asset_version_id = v.id
),
scan_pending_insert AS (
    SELECT c.id, c.canonical_scan, c.canonical_availability
    FROM scan_computed c
    WHERE NOT EXISTS (
        SELECT 1
        FROM file_asset_version_scan_state s
        WHERE s.file_asset_version_id = c.id
    )
)

-- ---------------------------------------------------------------------------
-- Owner metrics (D.1)
-- ---------------------------------------------------------------------------
SELECT 'owner'::text AS stage, 'total_enterprise_owned'::text AS metric,
       NULL::text AS class, count(*)::bigint AS value
FROM owner_all
UNION ALL
SELECT 'owner', 'already_owned', NULL,
       count(*)::bigint
FROM owner_all oa
JOIN file_asset fa ON fa.id = oa.id
WHERE fa.owner_enterprise_id IS NOT NULL
UNION ALL
SELECT 'owner', 'scope_null_owner', NULL, count(*)::bigint FROM owner_null
UNION ALL
SELECT 'owner', 'precheck_blockers', NULL, count(*)::bigint
FROM owner_all WHERE candidate_count <> 1
UNION ALL
SELECT 'owner', 'precheck_zero_candidates', NULL, count(*)::bigint
FROM owner_all WHERE candidate_count = 0
UNION ALL
SELECT 'owner', 'precheck_multiple_candidates', NULL, count(*)::bigint
FROM owner_all WHERE candidate_count > 1
UNION ALL
SELECT 'owner', 'updatable', NULL, count(*)::bigint
FROM owner_null WHERE candidate_count = 1
UNION ALL
SELECT 'owner', 'conflict', NULL, count(*)::bigint
FROM owner_null WHERE candidate_count > 1
UNION ALL
SELECT 'owner', 'no_candidate', NULL, count(*)::bigint
FROM owner_null WHERE candidate_count = 0

-- ---------------------------------------------------------------------------
-- Version metadata metrics (D.2)
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'version_metadata', 'scope_missing_metadata', NULL, count(*)::bigint
FROM version_scoped
UNION ALL
SELECT 'version_metadata', 'updatable', NULL, count(*)::bigint
FROM version_scoped WHERE both_null AND pair_count = 1
UNION ALL
SELECT 'version_metadata', 'conflict', NULL, count(*)::bigint
FROM version_scoped WHERE both_null AND pair_count > 1
UNION ALL
SELECT 'version_metadata', 'no_candidate', NULL, count(*)::bigint
FROM version_scoped WHERE both_null AND COALESCE(pair_count, 0) = 0
UNION ALL
SELECT 'version_metadata', 'partial_metadata', NULL, count(*)::bigint
FROM version_scoped WHERE NOT both_null
-- B.2 global blocker observation (mirrors B.2, NOT part of the D.2 partition):
-- distinct versions with more than one distinct legacy (file_name, mime) pair,
-- regardless of the version's own metadata nullability. It may overlap
-- partial_metadata on purpose and is never added to the partition above.
UNION ALL
SELECT 'version_metadata', 'precheck_multiple_pairs', NULL, count(*)::bigint
FROM (
    SELECT file_asset_version_id
    FROM version_counted
    WHERE pair_count > 1
    GROUP BY file_asset_version_id
) multi_pair

-- ---------------------------------------------------------------------------
-- Scan-state metrics (D.3)
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'scan_state', 'total_versions', NULL, count(*)::bigint FROM scan_computed
UNION ALL
SELECT 'scan_state', 'would_insert', NULL, count(*)::bigint FROM scan_pending_insert
UNION ALL
SELECT 'scan_state', 'would_skip_existing', NULL, count(*)::bigint
FROM scan_computed c
WHERE EXISTS (
    SELECT 1 FROM file_asset_version_scan_state s
    WHERE s.file_asset_version_id = c.id
)
UNION ALL
SELECT 'scan_state', 'blockers_conflicting_pairs', NULL, count(*)::bigint
FROM scan_conflicting
UNION ALL
SELECT 'scan_state', 'blockers_deleted_without_timestamp', NULL, count(*)::bigint
FROM supplier_application_attachment
WHERE attachment_status = 'deleted'
  AND deleted_at IS NULL
UNION ALL
SELECT 'scan_state', 'classification',
       canonical_scan || '/' || canonical_availability,
       count(*)::bigint
FROM scan_computed
GROUP BY canonical_scan, canonical_availability
UNION ALL
SELECT 'scan_state', 'would_insert_classification',
       canonical_scan || '/' || canonical_availability,
       count(*)::bigint
FROM scan_pending_insert
GROUP BY canonical_scan, canonical_availability
UNION ALL
SELECT 'scan_state', 'source_mapping',
       COALESCE(su.scan_status, '?') || '/' ||
       COALESCE(su.attachment_status, '?') || ' -> ' ||
       COALESCE(m.canonical_scan, 'unknown') || '/' ||
       COALESCE(m.canonical_availability, 'unavailable'),
       count(*)::bigint
FROM scan_unique_pairs su
LEFT JOIN scan_mapping m
  ON m.scan_status = su.scan_status
 AND m.attachment_status = su.attachment_status
GROUP BY su.scan_status, su.attachment_status,
         m.canonical_scan, m.canonical_availability

ORDER BY stage, metric, class NULLS FIRST;

ROLLBACK;
