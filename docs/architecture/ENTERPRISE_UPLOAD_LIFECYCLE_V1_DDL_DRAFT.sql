-- Enterprise Upload Lifecycle V1 — DDL DRAFT (design only)
--
-- STATUS: NOT EXECUTED. NOT ALEMBIC-MANAGED. DO NOT RUN against any database.
-- This file is the illustrative DDL for docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md
-- revision 2. Final DDL must be reviewed, split into forward-only Alembic revisions,
-- and accompanied by the prechecks/reconciliation in section 9.6 of that document.

-- ---------------------------------------------------------------------------
-- 0. Prechecks (run read-only before any DDL)
-- ---------------------------------------------------------------------------

-- 0.1 enterprise_owned assets with zero or more than one candidate owner.
-- WITH candidates AS (
--     SELECT a.file_asset_id, sa.enterprise_id
--     FROM supplier_application_attachment a
--     JOIN supplier_application sa ON sa.id = a.application_id
--     WHERE sa.enterprise_id IS NOT NULL
--     UNION
--     SELECT r.file_asset_id, r.enterprise_id
--     FROM file_asset_relation r
--     WHERE r.enterprise_id IS NOT NULL
--     UNION
--     SELECT r.file_asset_id, efr.enterprise_id
--     FROM file_asset_relation r
--     JOIN enterprise_factory_relation efr
--       ON efr.factory_profile_id = r.factory_profile_id
--      AND efr.relation_status = 'active'
--     UNION
--     SELECT r.file_asset_id, p.enterprise_id
--     FROM file_asset_relation r
--     JOIN product p ON p.id = r.product_id
-- )
-- SELECT fa.id, count(DISTINCT c.enterprise_id) AS owner_candidates
-- FROM file_asset fa
-- LEFT JOIN candidates c ON c.file_asset_id = fa.id
-- WHERE fa.ownership_scope = 'enterprise_owned'
-- GROUP BY fa.id
-- HAVING count(DISTINCT c.enterprise_id) <> 1;

-- 0.2 duplicate relation groups.
-- SELECT file_asset_id, relation_type, enterprise_id, factory_profile_id, product_id,
--        count(*) AS duplicate_rows
-- FROM file_asset_relation
-- GROUP BY 1, 2, 3, 4, 5
-- HAVING count(*) > 1;

-- 0.3 conflicting attachment projections for one version.
-- SELECT a.file_asset_version_id,
--        count(DISTINCT a.scan_status) AS scan_states,
--        count(DISTINCT a.attachment_status) AS attachment_states
-- FROM supplier_application_attachment a
-- WHERE a.file_asset_version_id IS NOT NULL
-- GROUP BY a.file_asset_version_id
-- HAVING count(DISTINCT a.scan_status) > 1
--    OR count(DISTINCT a.attachment_status) > 1;

-- 0.4 versions without an asset (should be impossible; listed for completeness).
-- SELECT v.id FROM file_asset_version v
-- LEFT JOIN file_asset fa ON fa.id = v.file_asset_id
-- WHERE fa.id IS NULL;

-- 0.5 attachments whose digest disagrees with the immutable version digest,
-- including versions with NULL sha256. Fail closed; do not pick a digest.
-- SELECT a.id AS attachment_id, a.file_asset_version_id,
--        a.sha256 AS attachment_sha256, v.sha256 AS version_sha256
-- FROM supplier_application_attachment a
-- JOIN file_asset_version v ON v.id = a.file_asset_version_id
-- WHERE v.sha256 IS NULL OR a.sha256 IS DISTINCT FROM v.sha256;

-- 0.6 scan jobs whose object digest disagrees with the version digest.
-- SELECT j.id AS job_id, j.file_asset_version_id,
--        j.object_sha256, v.sha256 AS version_sha256
-- FROM supplier_attachment_scan_job j
-- JOIN file_asset_version v ON v.id = j.file_asset_version_id
-- WHERE v.sha256 IS NULL OR j.object_sha256 IS DISTINCT FROM v.sha256;

-- 0.7 versions referenced by an attachment/job but carrying NULL sha256.
-- SELECT DISTINCT v.id FROM file_asset_version v
-- WHERE v.sha256 IS NULL AND (
--     EXISTS (SELECT 1 FROM supplier_application_attachment a
--             WHERE a.file_asset_version_id = v.id)
--     OR EXISTS (SELECT 1 FROM supplier_attachment_scan_job j
--                WHERE j.file_asset_version_id = v.id)
-- );

-- ---------------------------------------------------------------------------
-- 1. Canonical asset owner
-- ---------------------------------------------------------------------------

ALTER TABLE file_asset
    ADD COLUMN owner_enterprise_id UUID;

ALTER TABLE file_asset
    ADD CONSTRAINT fk_file_asset_owner_enterprise
    FOREIGN KEY (owner_enterprise_id)
    REFERENCES enterprise(id)
    ON DELETE RESTRICT;

-- Backfill sketch: only when exactly one distinct candidate exists. The
-- migration must stop on the precheck rows instead of choosing an owner.
-- UPDATE file_asset fa
-- SET owner_enterprise_id = backfill.enterprise_id
-- FROM (
--     WITH candidates AS (
--         SELECT a.file_asset_id, sa.enterprise_id
--         FROM supplier_application_attachment a
--         JOIN supplier_application sa ON sa.id = a.application_id
--         WHERE sa.enterprise_id IS NOT NULL
--         UNION
--         SELECT r.file_asset_id, r.enterprise_id
--         FROM file_asset_relation r
--         WHERE r.enterprise_id IS NOT NULL
--         UNION
--         SELECT r.file_asset_id, efr.enterprise_id
--         FROM file_asset_relation r
--         JOIN enterprise_factory_relation efr
--           ON efr.factory_profile_id = r.factory_profile_id
--          AND efr.relation_status = 'active'
--         UNION
--         SELECT r.file_asset_id, p.enterprise_id
--         FROM file_asset_relation r
--         JOIN product p ON p.id = r.product_id
--     )
--     SELECT file_asset_id, min(enterprise_id) AS enterprise_id
--     FROM candidates
--     GROUP BY file_asset_id
--     HAVING count(DISTINCT enterprise_id) = 1
-- ) backfill
-- WHERE fa.id = backfill.file_asset_id
--   AND fa.ownership_scope = 'enterprise_owned'
--   AND fa.owner_enterprise_id IS NULL;

ALTER TABLE file_asset
    ADD CONSTRAINT ck_file_asset_owner_required
    CHECK (ownership_scope <> 'enterprise_owned' OR owner_enterprise_id IS NOT NULL);

CREATE INDEX ix_file_asset_owner_enterprise
    ON file_asset (owner_enterprise_id, created_at DESC)
    WHERE owner_enterprise_id IS NOT NULL;

-- Owner is written once, by the verified upload-completion path, on INSERT.
-- Any change on UPDATE (including NULL -> enterprise) requires the NOLOGIN
-- maintenance role; ordinary runtime sessions cannot SET ROLE to it.
-- The upload-completion entry point is a SECURITY DEFINER function owned by
-- the migration role with a fixed search_path; runtime has no direct INSERT
-- privilege on file_asset / file_asset_version (see section 9.1).
CREATE OR REPLACE FUNCTION nomi_guard_file_asset_owner()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.owner_enterprise_id IS DISTINCT FROM NEW.owner_enterprise_id
       AND NOT (current_user = 'nomi_maintenance'
                OR current_setting('is_superuser') = 'on')
    THEN
        RAISE EXCEPTION 'file_asset owner is immutable outside the maintenance role';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_file_asset_owner
    BEFORE UPDATE ON file_asset
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_file_asset_owner();

-- Draft permission boundary: the runtime role may read assets and update
-- presentation fields, but it may not insert identity rows directly. The
-- upload-completion function validates the session token, enterprise,
-- object/checksum and clean-scan prerequisites before inserting.
-- REVOKE INSERT, UPDATE (owner_enterprise_id) ON file_asset FROM nomi_runtime;
-- REVOKE INSERT ON file_asset_version FROM nomi_runtime;
-- GRANT EXECUTE ON FUNCTION nomi_complete_upload_session(uuid, uuid, text, text)
--     TO nomi_runtime;

-- ---------------------------------------------------------------------------
-- 2. Version-level scan state
-- ---------------------------------------------------------------------------

CREATE TABLE file_asset_version_scan_state (
    file_asset_version_id UUID PRIMARY KEY
        REFERENCES file_asset_version(id) ON DELETE RESTRICT,
    scan_status VARCHAR(20) NOT NULL,
    availability_status VARCHAR(20) NOT NULL,
    provider_code VARCHAR(64),
    policy_code VARCHAR(64) NOT NULL DEFAULT 'default_v1',
    verdict_at TIMESTAMPTZ,
    verified_at TIMESTAMPTZ,
    last_scan_job_id UUID,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_favss_scan_status CHECK (
        scan_status IN ('not_scanned', 'pending', 'clean', 'infected', 'error', 'unknown')
    ),
    CONSTRAINT ck_favss_availability_status CHECK (
        availability_status IN ('unavailable', 'available', 'quarantined')
    ),
    CONSTRAINT ck_favss_state_mapping CHECK (
        (scan_status = 'clean' AND availability_status = 'available')
        OR (scan_status = 'infected' AND availability_status = 'quarantined')
        OR (scan_status IN ('not_scanned', 'pending', 'error', 'unknown')
            AND availability_status = 'unavailable')
    )
);

CREATE INDEX ix_favss_available
    ON file_asset_version_scan_state (file_asset_version_id)
    WHERE scan_status = 'clean' AND availability_status = 'available';

-- Backfill sketch after precheck 0.3 reports no status conflicts AND 0.5–0.7
-- report no digest mismatches/NULL version hashes. Versions without an
-- attachment start not_scanned/unavailable (or pending when a live job exists).
-- INSERT INTO file_asset_version_scan_state
--     (file_asset_version_id, scan_status, availability_status, provider_code, verdict_at)
-- SELECT v.id,
--        CASE
--            WHEN count(a.id) = 0 THEN 'not_scanned'
--            WHEN min(a.scan_status) IN ('clean', 'infected', 'error', 'pending')
--                THEN min(a.scan_status)
--            ELSE 'unknown'
--        END,
--        CASE
--            WHEN count(a.id) > 0 AND min(a.scan_status) = 'clean' THEN 'available'
--            WHEN count(a.id) > 0 AND min(a.scan_status) = 'infected' THEN 'quarantined'
--            ELSE 'unavailable'
--        END,
--        NULL::varchar,
--        max(a.verified_at)
-- FROM file_asset_version v
-- LEFT JOIN supplier_application_attachment a
--   ON a.file_asset_version_id = v.id
-- GROUP BY v.id
-- ON CONFLICT (file_asset_version_id) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 3. Scan job bound to the version
-- ---------------------------------------------------------------------------

-- The composite attachment FK is skipped when attachment_id is NULL, so a
-- standalone version FK is required for session jobs.
ALTER TABLE supplier_attachment_scan_job
    ADD CONSTRAINT fk_scan_job_file_asset_version
    FOREIGN KEY (file_asset_version_id)
    REFERENCES file_asset_version(id)
    ON DELETE RESTRICT;

ALTER TABLE supplier_attachment_scan_job
    ALTER COLUMN attachment_id DROP NOT NULL;

ALTER TABLE supplier_attachment_scan_job
    ADD CONSTRAINT ck_scan_job_subject
    CHECK (attachment_id IS NOT NULL OR file_asset_version_id IS NOT NULL);

CREATE UNIQUE INDEX uq_supplier_scan_job_version_attempt_session
    ON supplier_attachment_scan_job (file_asset_version_id, attempt_number)
    WHERE attachment_id IS NULL;

-- file_asset_version.sha256 is the canonical content identity. An attachment
-- or scan job that points at a version must carry exactly that digest; NULL
-- version digests are not eligible for the scan lifecycle.
CREATE OR REPLACE FUNCTION nomi_require_attachment_version_digest()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_sha256 char(64);
BEGIN
    IF NEW.file_asset_version_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT sha256 INTO v_sha256
    FROM file_asset_version
    WHERE id = NEW.file_asset_version_id;
    IF v_sha256 IS NULL OR NEW.sha256 IS DISTINCT FROM v_sha256 THEN
        RAISE EXCEPTION
            'attachment digest must equal file_asset_version.sha256 for version %',
            NEW.file_asset_version_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_attachment_version_digest
    BEFORE INSERT OR UPDATE ON supplier_application_attachment
    FOR EACH ROW EXECUTE FUNCTION nomi_require_attachment_version_digest();

CREATE OR REPLACE FUNCTION nomi_require_scan_job_version_digest()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_sha256 char(64);
BEGIN
    SELECT sha256 INTO v_sha256
    FROM file_asset_version
    WHERE id = NEW.file_asset_version_id;
    IF v_sha256 IS NULL OR NEW.object_sha256 IS DISTINCT FROM v_sha256 THEN
        RAISE EXCEPTION
            'scan job digest must equal file_asset_version.sha256 for version %',
            NEW.file_asset_version_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_scan_job_version_digest
    BEFORE INSERT OR UPDATE ON supplier_attachment_scan_job
    FOR EACH ROW EXECUTE FUNCTION nomi_require_scan_job_version_digest();

-- ---------------------------------------------------------------------------
-- 4. file_asset_relation identity uniqueness
-- ---------------------------------------------------------------------------

CREATE UNIQUE INDEX uq_file_asset_relation_enterprise
    ON file_asset_relation (file_asset_id, relation_type, enterprise_id)
    WHERE enterprise_id IS NOT NULL;

CREATE UNIQUE INDEX uq_file_asset_relation_factory
    ON file_asset_relation (file_asset_id, relation_type, factory_profile_id)
    WHERE factory_profile_id IS NOT NULL;

CREATE UNIQUE INDEX uq_file_asset_relation_product
    ON file_asset_relation (file_asset_id, relation_type, product_id)
    WHERE product_id IS NOT NULL;
