-- Enterprise Upload Lifecycle V1 — DDL DRAFT (design only)
--
-- STATUS: NOT EXECUTED. NOT ALEMBIC-MANAGED. DO NOT RUN against any database.
-- This file is the illustrative DDL for docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md
-- revision 3 (baseline PR #6 8fcb02e, PR #2 2e40d62, current head 0024_file_visibility_shared).
-- Section 5 onwards supersedes conflicting draft statements in sections 0–4.
-- Final DDL must be reviewed, split into forward-only Alembic revisions, and accompanied
-- by the prechecks/reconciliation in revision 3 sections 10.5, 10.11 and 10.13.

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

-- ===========================================================================
-- Revision 3 — PR #6 integration baseline (8fcb02e / PR #2 2e40d62).
-- The statements below are illustrative and MUST NOT be executed.
-- ===========================================================================

-- ---------------------------------------------------------------------------
-- 5. Immutable version metadata and append-only versions
-- ---------------------------------------------------------------------------

ALTER TABLE file_asset_version
    ADD COLUMN original_name VARCHAR(255);
ALTER TABLE file_asset_version
    ADD COLUMN detected_mime_type VARCHAR(160);

-- Backfill from legacy attachment rows only when every attachment for a
-- version agrees. Conflicts block the migration and are listed; no pick.
-- WITH attachment_metadata AS (
--     SELECT file_asset_version_id,
--            count(DISTINCT file_name) AS names,
--            count(DISTINCT detected_mime_type) AS mimes,
--            count(*) AS rows
--     FROM supplier_application_attachment
--     WHERE file_asset_version_id IS NOT NULL
--     GROUP BY file_asset_version_id
-- )
-- UPDATE file_asset_version v
-- SET original_name = a.file_name,
--     detected_mime_type = a.detected_mime_type
-- FROM supplier_application_attachment a
-- JOIN attachment_metadata m ON m.file_asset_version_id = a.file_asset_version_id
-- WHERE a.file_asset_version_id = v.id
--   AND m.names = 1
--   AND m.mimes = 1;
-- Any m.names > 1 or m.mimes > 1 is a migration blocker with row output.

CREATE OR REPLACE FUNCTION nomi_reject_file_asset_version_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF current_user = 'nomi_maintenance' THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'file_asset_version is append-only outside nomi_maintenance';
    END IF;
    IF NEW.file_asset_id IS DISTINCT FROM OLD.file_asset_id
       OR NEW.version_no IS DISTINCT FROM OLD.version_no
       OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
       OR NEW.sha256 IS DISTINCT FROM OLD.sha256
       OR NEW.byte_size IS DISTINCT FROM OLD.byte_size
       OR NEW.original_name IS DISTINCT FROM OLD.original_name
       OR NEW.detected_mime_type IS DISTINCT FROM OLD.detected_mime_type
    THEN
        RAISE EXCEPTION 'file_asset_version content identity is immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_file_asset_version_immutable
    BEFORE UPDATE OR DELETE ON file_asset_version
    FOR EACH ROW EXECUTE FUNCTION nomi_reject_file_asset_version_mutation();

-- ---------------------------------------------------------------------------
-- 6. Owner privilege enforcement (not comment-only)
-- ---------------------------------------------------------------------------
-- nomi_maintenance is created as NOLOGIN by the bootstrap/init and is not
-- granted to nomi_runtime; runtime cannot SET ROLE to it.
ALTER ROLE nomi_maintenance NOLOGIN;

ALTER TABLE file_asset
    ADD COLUMN owner_enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT;

ALTER TABLE file_asset
    ADD CONSTRAINT ck_file_asset_owner_required
    CHECK (ownership_scope <> 'enterprise_owned' OR owner_enterprise_id IS NOT NULL);

CREATE OR REPLACE FUNCTION nomi_guard_file_asset_owner()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.owner_enterprise_id IS DISTINCT FROM NEW.owner_enterprise_id
       AND current_user <> 'nomi_maintenance'
    THEN
        RAISE EXCEPTION 'file_asset owner is immutable outside nomi_maintenance';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_file_asset_owner
    BEFORE UPDATE ON file_asset
    FOR EACH ROW EXECUTE FUNCTION nomi_guard_file_asset_owner();

REVOKE INSERT ON file_asset FROM nomi_runtime;
REVOKE INSERT ON file_asset_version FROM nomi_runtime;
REVOKE UPDATE (owner_enterprise_id) ON file_asset FROM nomi_runtime;
REVOKE UPDATE, DELETE ON file_asset_version FROM nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_complete_upload_session(uuid, uuid, text, text)
    TO nomi_runtime;

-- Illustrative controlled entry point. The final signature is a design
-- decision; it must validate the session token hash, enterprise writer
-- membership, object checksum and target ownership in one transaction.
CREATE OR REPLACE FUNCTION nomi_complete_upload_session(
    session_token_hash text,
    enterprise_id uuid,
    object_sha256 text,
    storage_key text
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    new_asset_id uuid;
BEGIN
    -- SELECT ... FROM enterprise_upload_session WHERE token_hash = ... FOR UPDATE;
    -- Reject missing/expired/revoked/consumed/foreign session.
    -- Verify storage object size/MIME/digest before insert.
    INSERT INTO file_asset (owner_enterprise_id, ownership_scope, visibility)
    VALUES (enterprise_id, 'enterprise_owned', 'private')
    RETURNING id INTO new_asset_id;
    -- INSERT INTO file_asset_version (...);
    -- INSERT INTO file_asset_version_scan_state (..., 'pending', 'unavailable');
    -- INSERT INTO supplier_attachment_scan_job (file_asset_version_id, ...);
    RETURN new_asset_id;
END;
$$;

-- ---------------------------------------------------------------------------
-- 7. Canonical scan state with deterministic, fail-closed backfill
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

-- Deterministic backfill. This is a sketch, not executable as-is:
-- 1) conflict precheck: for every version, count(DISTINCT scan_status) and
--    count(DISTINCT attachment_status); any value > 1 -> fail closed with
--    version_id, attachment_id and both statuses. Never use min()/max().
-- 2) recognized single pairs:
--    clean/available       -> clean/available
--    infected/quarantined  -> infected/quarantined
--    pending/unavailable   -> pending/unavailable
--    error/unavailable     -> error/unavailable
--    not_scanned/unavailable -> not_scanned/unavailable
-- 3) any other single pair -> unknown/unavailable + reconciliation report.
-- 4) no attachment -> not_scanned/unavailable; live queued/submitted job -> pending.
-- 5) sha256 IS NULL -> not_scanned/unavailable; never clean until repaired.
-- 6) rerun must be INSERT ... ON CONFLICT DO NOTHING with stable counts.

-- ---------------------------------------------------------------------------
-- 8. Scan job bound to the immutable version
-- ---------------------------------------------------------------------------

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

-- Callback must verify:
--   job.object_sha256 = attachment.sha256 = file_asset_version.sha256
--                     = callback.object_sha256
-- (attachment leg omitted only for session-only jobs) plus live lease and
-- unique event id. A callback writes canonical state and the legacy
-- attachment projection in the same transaction.

-- ---------------------------------------------------------------------------
-- 9. Product image validation against canonical owner/state (replaces 0021)
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION nomi_validate_product_image_asset()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM file_asset AS asset
        JOIN file_asset_version AS version
          ON version.id = NEW.file_asset_version_id
         AND version.file_asset_id = asset.id
         AND version.storage_key = NEW.storage_key
        JOIN file_asset_version_scan_state AS scan
          ON scan.file_asset_version_id = version.id
        WHERE asset.id = NEW.file_asset_id
          AND asset.ownership_scope = 'enterprise_owned'
          AND asset.owner_enterprise_id = NEW.enterprise_id
          AND asset.archived_at IS NULL
          AND version.detected_mime_type IN ('image/jpeg', 'image/png')
          AND scan.scan_status = 'clean'
          AND scan.availability_status = 'available'
    ) THEN
        RAISE EXCEPTION
            'product image must reference a clean available version owned by the product enterprise';
    END IF;
    RETURN NEW;
END;
$$;

-- The existing trigger trg_validate_product_image_asset calls this function;
-- CREATE OR REPLACE changes its body without dropping the trigger. No
-- supplier_application_attachment is required after this migration.

-- ---------------------------------------------------------------------------
-- 10. Reader contract and historical version policy (design notes)
-- ---------------------------------------------------------------------------
-- v_file_asset_version_access (view) should expose:
--   asset id, owner_enterprise_id, visibility, archived_at,
--   version id, version_no, storage_key, sha256, byte_size,
--   original_name, detected_mime_type,
--   scan_status, availability_status.
-- All file-center/product-media readers use this contract. No route may join
-- supplier_application_attachment to decide owner or clean state.
--
-- Partner/shared reader policy:
--   * metadata: latest version only; do not return historical version IDs;
--   * download: latest clean/available version only; explicit version_id that
--     differs from the resolved latest clean version returns 404;
--   * if the latest version is pending/error/infected, no fallback to an older
--     clean version for partners; owner keeps historical access.
--   * authorization + version resolution occur in one transaction; revocation
--     applies to the next request (in-flight streams may finish).

-- ---------------------------------------------------------------------------
-- 11. Revision 3 prechecks (read-only)
-- ---------------------------------------------------------------------------

-- 11.1 Owner candidates: zero or more than one distinct candidate blocks.
-- 11.2 Attachment metadata conflicts per version (file_name/MIME) block.
-- 11.3 Scan state conflicts: count(DISTINCT scan_status) > 1 or
--      count(DISTINCT attachment_status) > 1 per version blocks.
-- 11.4 Versions with no attachment and no canonical state -> not_scanned.
-- 11.5 sha256 NULL on any version referenced by attachment/job -> not clean.
-- 11.6 product_image rows whose enterprise/asset/version disagree with the
--      resolved owner or canonical state block until reconciled.
-- 11.7 relation duplicate groups block before partial unique indexes.
-- 11.8 every precheck must print row ids and counts and fail closed; no
--      automatic repair is allowed.
