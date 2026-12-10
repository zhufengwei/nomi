-- Enterprise Upload Lifecycle V1 — DDL DRAFT
--
-- STATUS: DESIGN ONLY. NOT EXECUTED. NOT ALEMBIC-MANAGED. DO NOT RUN.
-- Revision 4 (2026-12-11). Baseline: PR #8 branch at PR #6 HEAD 569ea27;
-- PR #6 base / PR #2 HEAD 2e40d626; migration chain ends at 0024_file_visibility_shared.
-- Previous revision-4 head before this rebase: 23d32a1 (backup ref
-- backup/pr8-before-rev4-rebase-23d32a1).
--
-- This file is a single, ordered, self-consistent candidate DDL. It replaces
-- every earlier draft section (§0–§11 of revision 3). There is exactly one
-- definition of each object in this file; the final implementation must split it
-- into forward-only Alembic revisions in the order given here, with the
-- executable prechecks in PART B running before the corresponding PART C/D step.
--
-- Revision 4 closes the review blockers:
--   P1-A  full role topology, INSERT/UPDATE owner guards, SECURITY DEFINER
--         completion function with a real body, fixed owner/search_path/PUBLIC.
--   P1-B  executable fail-closed precheck DO blocks and deterministic backfills.
--   P1-C  one active job per (version, provider, policy); version-based
--         idempotency key; claim/lease/callback contract with a single writer.
--   P1-D  no duplicated or superseded SQL; one ordered document.
--   P2-E  one scan policy in phase 1 (PK = version id, CHECK policy_code).
--   P2-F  exactly-one-target CHECK plus explicit unique business keys.
--   M2    canonical scan state is written only by nomi_apply_scan_verdict().
--   M4    reconciliation queries in PART F.
--   N3    UNIQUE (file_asset_id, version_no).
--
-- Revision 4 repair (CLAUDE-PR8-REV4-BACKFILL-REPAIR-001, 2026-12-11):
--   D.3 previously used attachment_status = 'unavailable', which is not in the
--   real 0003 CHECK domain. D.3 is rewritten against the actual values
--   (pending_validation, available, quarantined, rejected, deleted,
--   legacy_unverified); prechecks B.9-B.11 assert the domain, reject NULL
--   statuses and reject 'deleted' without deleted_at.
--
-- Revision 4 repair 2 (CLAUDE-PR8-REV4-P1-REPAIR-002, 2026-12-11):
--   P1-2 remove the role REVOKE the migration role cannot execute; PART A now
--        only asserts, bootstrap owns membership.
--   P1-3 add purpose/product/model/variant to the session, creation guard E.3a,
--        completion re-validation and target ids in the return value.
--   P2   deployment staging, callback/enqueue contract, legacy projection,
--        B.4 NULL digest, E.6 nullable MIME, no duplicate version index,
--        expanded G.1, cross-job event conflict, E.5a terminal guard.
--   P2b  REV5-002: block runtime downgrade of an existing terminal job,
--        one-way session revocation, minimum nomi_maintenance grants and the
--        controlled maintenance audit writer (E.8, F.2).
--
-- Every test implied by this file is NOT RUN. No database was connected.

-- ===========================================================================
-- PART A — Preconditions and role topology
-- ===========================================================================
-- Roles are created by backend/scripts/postgres-init-roles.sh (bootstrap):
--   nomi_migration  LOGIN, owns schema objects and runs Alembic
--   nomi_runtime    LOGIN, used by the API; NOT a member of nomi_maintenance
--   nomi_maintenance NOLOGIN, used only through audited SET ROLE maintenance
-- The DO block below asserts that topology instead of creating credentials.

DO $$
DECLARE
    missing text;
BEGIN
    SELECT string_agg(name, ', ') INTO missing
    FROM (VALUES ('nomi_migration'), ('nomi_runtime'), ('nomi_maintenance')) AS r(name)
    WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.name);
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'required roles missing: %', missing;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles granted ON granted.oid = m.roleid
        JOIN pg_roles member ON member.oid = m.member
        WHERE granted.rolname = 'nomi_maintenance'
          AND member.rolname = 'nomi_runtime'
    ) THEN
        RAISE EXCEPTION 'nomi_runtime must not be a member of nomi_maintenance';
    END IF;

    IF (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'nomi_maintenance') THEN
        RAISE EXCEPTION 'nomi_maintenance must be NOLOGIN';
    END IF;

    IF (SELECT rolsuper FROM pg_roles WHERE rolname = 'nomi_runtime') THEN
        RAISE EXCEPTION 'nomi_runtime must not be superuser';
    END IF;
END;
$$;

-- A.2 Role membership is NOT changed by this migration.
-- nomi_migration is NOCREATEROLE and has no ADMIN OPTION on nomi_maintenance,
-- so a REVOKE here would abort the migration with "permission denied to revoke
-- role" before any DDL ran. The DO block above is fail-closed: if the topology
-- is wrong, the migration stops and an authorized role administrator fixes the
-- bootstrap. The migration never grants or revokes role membership.
--
-- Bootstrap (run once by a superuser or a role with CREATEROLE/ADMIN OPTION,
-- before this migration; names are environment constants):
--   CREATE ROLE nomi_migration LOGIN;
--   CREATE ROLE nomi_runtime   LOGIN;
--   CREATE ROLE nomi_maintenance NOLOGIN;
--   -- no membership for runtime; maintenance is used only through audited
--   -- SET ROLE by the migration owner, never by the API role.
--
-- Privilege matrix (see the design document §11.12):
--   role              login  createrole  member of maintenance  used by
--   nomi_migration    yes    no          no                    Alembic/DDL owner
--   nomi_runtime      yes    no          no                    API
--   nomi_maintenance  no     no          n/a                   audited SET ROLE
--   nomi_operator     yes    no          yes (time-bound)      human break-glass
--
-- Maintenance authorization path (§11.16): a human operator connects as
-- nomi_operator, which has no table rights of its own. An administrator grants
-- nomi_operator membership in nomi_maintenance for a bounded window only; the
-- operator runs SET ROLE nomi_maintenance, performs the reviewed repair, writes
-- an audit row, and RESETs ROLE. nomi_runtime is never a member and cannot
-- SET ROLE. The migration only asserts that runtime is not a member; it does
-- not grant the operator membership.
--
-- Deployment order is a hard gate (§11.13): schema/function rollout, API
-- cutover, then E.1 INSERT guard and PART F revokes. Never enable the guard
-- while the legacy runtime INSERT path is still live.

-- ===========================================================================
-- PART B — Executable prechecks (run read-only before the corresponding step)
-- ===========================================================================
-- Each DO block raises with row counts/samples so the migration aborts. None of
-- them repairs data. Run them in one transaction immediately before PART C/D.

-- B.1 enterprise_owned asset owner candidates: exactly one distinct candidate
-- is required; zero or multiple candidates block.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH candidates AS (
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
    ), counted AS (
        SELECT fa.id,
               count(DISTINCT c.enterprise_id) AS owner_candidates
        FROM file_asset fa
        LEFT JOIN candidates c ON c.file_asset_id = fa.id
        WHERE fa.ownership_scope = 'enterprise_owned'
        GROUP BY fa.id
        HAVING count(DISTINCT c.enterprise_id) <> 1
    )
    SELECT count(*),
           string_agg(id::text || ':' || owner_candidates::text, ',' ORDER BY id)
      INTO bad, sample
    FROM (SELECT * FROM counted ORDER BY id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'owner precheck failed for % enterprise_owned asset(s); sample id:candidates = %',
            bad, sample;
    END IF;
END;
$$;

-- B.2 one version must have at most one distinct (file_name, detected_mime_type).
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH pairs AS (
        SELECT DISTINCT file_asset_version_id, file_name, detected_mime_type
        FROM supplier_application_attachment
        WHERE file_asset_version_id IS NOT NULL
          AND deleted_at IS NULL
    ), counted AS (
        SELECT file_asset_version_id, count(*) AS distinct_metadata
        FROM pairs
        GROUP BY file_asset_version_id
        HAVING count(*) > 1
    )
    SELECT count(*),
           string_agg(file_asset_version_id::text || ':' || distinct_metadata::text,
                      ',' ORDER BY file_asset_version_id)
      INTO bad, sample
    FROM (SELECT * FROM counted ORDER BY file_asset_version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'version metadata precheck failed for % version(s); sample id:distinct = %',
            bad, sample;
    END IF;
END;
$$;

-- B.3 one version must have at most one distinct (scan_status, attachment_status).
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH pairs AS (
        SELECT DISTINCT file_asset_version_id, scan_status, attachment_status
        FROM supplier_application_attachment
        WHERE file_asset_version_id IS NOT NULL
          AND deleted_at IS NULL
    ), counted AS (
        SELECT file_asset_version_id, count(*) AS distinct_pairs
        FROM pairs
        GROUP BY file_asset_version_id
        HAVING count(*) > 1
    )
    SELECT count(*),
           string_agg(file_asset_version_id::text || ':' || distinct_pairs::text,
                      ',' ORDER BY file_asset_version_id)
      INTO bad, sample
    FROM (SELECT * FROM counted ORDER BY file_asset_version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'scan-state precheck failed for % version(s); sample id:distinct-pairs = %',
            bad, sample;
    END IF;
END;
$$;

-- B.4 digest policy. A version referenced by any scan job, or by an attachment
-- whose scan_status is not not_scanned, must have a non-NULL sha256 equal to
-- every reference. A not_scanned/legacy_unverified attachment may start with a
-- NULL version digest (design §9.6: legacy not_scanned); a non-NULL digest must
-- still agree everywhere. This reconciles B.4 with D.3 instead of aborting on
-- every legacy row.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH mismatches AS (
        SELECT DISTINCT v.id AS version_id
        FROM file_asset_version v
        LEFT JOIN supplier_application_attachment a
          ON a.file_asset_version_id = v.id
         AND a.deleted_at IS NULL
        LEFT JOIN supplier_attachment_scan_job j
          ON j.file_asset_version_id = v.id
        WHERE (
              j.id IS NOT NULL
              AND (v.sha256 IS NULL OR j.object_sha256 IS DISTINCT FROM v.sha256)
          )
          OR (
              a.id IS NOT NULL
              AND a.scan_status <> 'not_scanned'
              AND (v.sha256 IS NULL OR a.sha256 IS DISTINCT FROM v.sha256)
          )
          OR (
              a.id IS NOT NULL
              AND v.sha256 IS NOT NULL
              AND a.sha256 IS DISTINCT FROM v.sha256
          )
    )
    SELECT count(*), string_agg(version_id::text, ',' ORDER BY version_id)
      INTO bad, sample
    FROM (SELECT * FROM mismatches ORDER BY version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'version digest precheck failed for % version(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.5 duplicate file_asset_relation rows block the unique indexes.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH duplicates AS (
        SELECT file_asset_id, relation_type, enterprise_id,
               factory_profile_id, product_id, count(*) AS duplicate_rows
        FROM file_asset_relation
        GROUP BY file_asset_id, relation_type, enterprise_id,
                 factory_profile_id, product_id
        HAVING count(*) > 1
    )
    SELECT count(*), string_agg(file_asset_id::text, ',' ORDER BY file_asset_id)
      INTO bad, sample
    FROM (SELECT * FROM duplicates ORDER BY file_asset_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'relation duplicate precheck failed for % group(s); sample asset id = %',
            bad, sample;
    END IF;
END;
$$;

-- B.6 relation rows must satisfy exactly-one-target before the CHECK is added.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH invalid AS (
        SELECT id
        FROM file_asset_relation
        WHERE NOT (
            (relation_type = 'enterprise_document'
             AND enterprise_id IS NOT NULL
             AND factory_profile_id IS NULL
             AND product_id IS NULL)
            OR (relation_type = 'factory_document'
                AND enterprise_id IS NULL
                AND factory_profile_id IS NOT NULL
                AND product_id IS NULL)
            OR (relation_type = 'product_document'
                AND enterprise_id IS NULL
                AND factory_profile_id IS NULL
                AND product_id IS NOT NULL)
        )
    )
    SELECT count(*), string_agg(id::text, ',' ORDER BY id)
      INTO bad, sample
    FROM (SELECT * FROM invalid ORDER BY id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'relation target precheck failed for % row(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.7 (file_asset_id, version_no) must already be unique.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH duplicates AS (
        SELECT file_asset_id, version_no, count(*) AS row_count
        FROM file_asset_version
        GROUP BY file_asset_id, version_no
        HAVING count(*) > 1
    )
    SELECT count(*), string_agg(file_asset_id::text || '#' || version_no::text,
                                ',' ORDER BY file_asset_id, version_no)
      INTO bad, sample
    FROM (SELECT * FROM duplicates ORDER BY file_asset_id, version_no LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'version sequence precheck failed for % (asset, version_no) group(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.8 at most one active (queued/submitted) job per (version, provider).
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH duplicates AS (
        SELECT file_asset_version_id, provider_id, count(*) AS active_jobs
        FROM supplier_attachment_scan_job
        WHERE status IN ('queued', 'submitted')
        GROUP BY file_asset_version_id, provider_id
        HAVING count(*) > 1
    )
    SELECT count(*),
           string_agg(file_asset_version_id::text || ':' || provider_id || ':' ||
                      active_jobs::text, ',' ORDER BY file_asset_version_id)
      INTO bad, sample
    FROM (SELECT * FROM duplicates ORDER BY file_asset_version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'active scan job precheck failed for % (version, provider) group(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.9 the attachment status CHECK domains must equal the revision-4 mapping
-- assumptions exactly. If a future migration adds/removes a value, this aborts
-- instead of silently mapping rows to unknown. The expected sets are the 0003
-- domains; there is no attachment_status 'unavailable'.
DO $$
DECLARE
    attachment_def text;
    scan_def text;
    attachment_values text[];
    scan_values text[];
BEGIN
    SELECT pg_get_constraintdef(oid) INTO attachment_def
    FROM pg_constraint
    WHERE conrelid = 'supplier_application_attachment'::regclass
      AND conname = 'ck_supplier_attachment_status';
    SELECT pg_get_constraintdef(oid) INTO scan_def
    FROM pg_constraint
    WHERE conrelid = 'supplier_application_attachment'::regclass
      AND conname = 'ck_supplier_attachment_scan_status';

    IF attachment_def IS NULL OR scan_def IS NULL THEN
        RAISE EXCEPTION 'attachment status CHECK constraints are missing';
    END IF;

    -- Collect the quoted literals in the CHECK definition, sorted.
    SELECT array_agg(m[1] ORDER BY m[1]) INTO attachment_values
    FROM regexp_matches(attachment_def, $re$'([^']+)'$re$, 'g') AS m;
    SELECT array_agg(m[1] ORDER BY m[1]) INTO scan_values
    FROM regexp_matches(scan_def, $re$'([^']+)'$re$, 'g') AS m;

    IF attachment_values IS DISTINCT FROM
       ARRAY['available', 'deleted', 'legacy_unverified',
             'pending_validation', 'quarantined', 'rejected']::text[] THEN
        RAISE EXCEPTION
            'attachment_status CHECK domain differs from the revision-4 mapping assumption: % (values = %)',
            attachment_def, attachment_values;
    END IF;

    IF scan_values IS DISTINCT FROM
       ARRAY['clean', 'error', 'infected', 'not_scanned',
             'pending', 'unknown']::text[] THEN
        RAISE EXCEPTION
            'scan_status CHECK domain differs from the revision-4 mapping assumption: % (values = %)',
            scan_def, scan_values;
    END IF;
END;
$$;

-- B.10 no projected attachment may carry a NULL status (defensive; columns are
-- currently NOT NULL).
DO $$
DECLARE
    bad integer;
BEGIN
    SELECT count(*) INTO bad
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND (scan_status IS NULL OR attachment_status IS NULL);
    IF bad > 0 THEN
        RAISE EXCEPTION '% attachment row(s) have a NULL scan/attachment status', bad;
    END IF;
END;
$$;

-- B.11 'deleted' status without deleted_at is an inconsistent projection. Rows
-- with deleted_at are excluded from the backfill; rows without it must not claim
-- to be deleted.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH invalid AS (
        SELECT id
        FROM supplier_application_attachment
        WHERE file_asset_version_id IS NOT NULL
          AND attachment_status = 'deleted'
          AND deleted_at IS NULL
    )
    SELECT count(*), string_agg(id::text, ',' ORDER BY id)
      INTO bad, sample
    FROM (SELECT * FROM invalid ORDER BY id LIMIT 20) s;
    IF bad > 0 THEN
        RAISE EXCEPTION
            'deleted projection precheck failed for % row(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- ===========================================================================
-- PART C — Schema changes (ordered; each step is its own Alembic revision)
-- ===========================================================================

-- C.1 enterprise upload session (independent of supplier_application).
CREATE TABLE enterprise_upload_session (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    -- Purpose and target are part of the immutable intent. Phase 1 supports
    -- product images only; a future purpose requires a forward migration and
    -- its own ownership rules. The composite FK proves the product belongs to
    -- the session enterprise; the model/variant FKs prove the hierarchy.
    purpose VARCHAR(40) NOT NULL,
    product_id UUID NOT NULL,
    model_id UUID,
    variant_id UUID,
    token_hash CHAR(64) NOT NULL UNIQUE,
    provider_id VARCHAR(120) NOT NULL,
    asset_id UUID REFERENCES file_asset(id) ON DELETE RESTRICT,
    storage_key VARCHAR(512) NOT NULL,
    object_sha256 CHAR(64) NOT NULL,
    byte_size BIGINT NOT NULL,
    detected_mime_type VARCHAR(160) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    created_by_account_id UUID NOT NULL,
    created_by_membership_id UUID NOT NULL REFERENCES enterprise_membership(id) ON DELETE RESTRICT,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    consumed_at TIMESTAMPTZ,
    consumed_asset_id UUID REFERENCES file_asset(id) ON DELETE RESTRICT,
    consumed_version_id UUID REFERENCES file_asset_version(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_upload_session_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_upload_session_digest CHECK (object_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_upload_session_size CHECK (byte_size > 0),
    CONSTRAINT ck_upload_session_mime CHECK (detected_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    CONSTRAINT ck_upload_session_purpose CHECK (purpose = 'product_image'),
    CONSTRAINT ck_upload_session_image_mime CHECK (
        purpose <> 'product_image'
        OR detected_mime_type IN ('image/jpeg', 'image/png')
    ),
    CONSTRAINT ck_upload_session_target_hierarchy CHECK (
        variant_id IS NULL OR model_id IS NOT NULL
    ),
    CONSTRAINT ck_upload_session_expiry CHECK (expires_at > created_at),
    CONSTRAINT ck_upload_session_consumed CHECK (
        (consumed_at IS NULL AND consumed_asset_id IS NULL AND consumed_version_id IS NULL)
        OR (consumed_at IS NOT NULL AND consumed_asset_id IS NOT NULL AND consumed_version_id IS NOT NULL)
    ),
    CONSTRAINT fk_upload_session_product_enterprise
        FOREIGN KEY (product_id, enterprise_id)
        REFERENCES product(id, enterprise_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_upload_session_model_product
        FOREIGN KEY (model_id, product_id)
        REFERENCES product_model(id, product_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_upload_session_variant_model
        FOREIGN KEY (variant_id, model_id)
        REFERENCES product_variant(id, model_id)
        ON DELETE RESTRICT
);

CREATE INDEX ix_upload_session_enterprise
    ON enterprise_upload_session (enterprise_id, created_at DESC);

-- C.2 canonical asset owner.
ALTER TABLE file_asset
    ADD COLUMN owner_enterprise_id UUID;

ALTER TABLE file_asset
    ADD CONSTRAINT fk_file_asset_owner_enterprise
    FOREIGN KEY (owner_enterprise_id)
    REFERENCES enterprise(id)
    ON DELETE RESTRICT;

CREATE INDEX ix_file_asset_owner_enterprise
    ON file_asset (owner_enterprise_id, created_at DESC)
    WHERE owner_enterprise_id IS NOT NULL;

-- C.3 immutable version metadata. The bootstrap schema already has
-- UNIQUE (file_asset_id, version_no) (sql/0003_003_...sql:135), so this design
-- does not create a duplicate unique index. B.7 still runs as a defensive
-- assertion before the completion function relies on that constraint.
ALTER TABLE file_asset_version
    ADD COLUMN original_name VARCHAR(255);

ALTER TABLE file_asset_version
    ADD COLUMN detected_mime_type VARCHAR(160);

-- C.4 canonical version scan state. Phase 1 has exactly one scan policy, so the
-- primary key is the version id and policy_code is constrained to 'default_v1'.
-- A future multi-policy release must migrate the key to (version_id, policy_code).
CREATE TABLE file_asset_version_scan_state (
    file_asset_version_id UUID PRIMARY KEY
        REFERENCES file_asset_version(id) ON DELETE RESTRICT,
    scan_status VARCHAR(20) NOT NULL,
    availability_status VARCHAR(20) NOT NULL,
    provider_code VARCHAR(120),
    policy_code VARCHAR(64) NOT NULL DEFAULT 'default_v1',
    verdict_at TIMESTAMPTZ,
    verified_at TIMESTAMPTZ,
    last_scan_job_id UUID REFERENCES supplier_attachment_scan_job(id) ON DELETE RESTRICT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_favss_scan_status CHECK (
        scan_status IN ('not_scanned', 'pending', 'clean', 'infected', 'error', 'unknown')
    ),
    CONSTRAINT ck_favss_availability_status CHECK (
        availability_status IN ('unavailable', 'available', 'quarantined')
    ),
    CONSTRAINT ck_favss_single_policy CHECK (policy_code = 'default_v1'),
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

-- C.5 scan job bound to the version; one active job per version/provider/policy.
ALTER TABLE supplier_attachment_scan_job
    ALTER COLUMN attachment_id DROP NOT NULL;

ALTER TABLE supplier_attachment_scan_job
    ADD CONSTRAINT fk_scan_job_file_asset_version
    FOREIGN KEY (file_asset_version_id)
    REFERENCES file_asset_version(id)
    ON DELETE RESTRICT;

-- Legacy attachment jobs remain valid through the existing composite FK
-- (MATCH SIMPLE skips it when attachment_id is NULL).
CREATE UNIQUE INDEX uq_supplier_scan_job_active_version_provider
    ON supplier_attachment_scan_job (file_asset_version_id, provider_id)
    WHERE status IN ('queued', 'submitted');

-- Kept for the same reason it was introduced in 0006: one row per
-- (version, attempt). The active index above is the stronger invariant.
COMMENT ON INDEX uq_supplier_scan_job_attachment_attempt IS
    'Legacy (attachment, version, attempt) identity; active jobs are unique per (version, provider).';

-- C.6 relation target and uniqueness.
ALTER TABLE file_asset_relation
    ADD CONSTRAINT ck_file_asset_relation_exactly_one_target CHECK (
        (relation_type = 'enterprise_document'
         AND enterprise_id IS NOT NULL
         AND factory_profile_id IS NULL
         AND product_id IS NULL)
        OR (relation_type = 'factory_document'
            AND enterprise_id IS NULL
            AND factory_profile_id IS NOT NULL
            AND product_id IS NULL)
        OR (relation_type = 'product_document'
            AND enterprise_id IS NULL
            AND factory_profile_id IS NULL
            AND product_id IS NOT NULL)
    );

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
-- PART D — Deterministic backfills (no min()/max()/arbitrary choice)
-- ===========================================================================
-- Run PART B blocks first; they abort the migration on any conflict.

-- D.1 owner backfill: only assets with exactly one distinct candidate owner.
WITH candidates AS (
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
), counted AS (
    SELECT file_asset_id, enterprise_id,
           count(*) OVER (PARTITION BY file_asset_id) AS candidate_count
    FROM (SELECT DISTINCT file_asset_id, enterprise_id FROM candidates) d
)
UPDATE file_asset fa
SET owner_enterprise_id = counted.enterprise_id
FROM counted
WHERE fa.id = counted.file_asset_id
  AND counted.candidate_count = 1
  AND fa.ownership_scope = 'enterprise_owned'
  AND fa.owner_enterprise_id IS NULL;

-- Then require the owner and validate the constraint.
ALTER TABLE file_asset
    ADD CONSTRAINT ck_file_asset_owner_required
    CHECK (ownership_scope <> 'enterprise_owned' OR owner_enterprise_id IS NOT NULL)
    NOT VALID;

ALTER TABLE file_asset VALIDATE CONSTRAINT ck_file_asset_owner_required;

-- D.2 version metadata backfill: exactly one distinct (file_name, mime) pair.
WITH pairs AS (
    SELECT DISTINCT file_asset_version_id, file_name, detected_mime_type
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND deleted_at IS NULL
), counted AS (
    SELECT file_asset_version_id, file_name, detected_mime_type,
           count(*) OVER (PARTITION BY file_asset_version_id) AS pair_count
    FROM pairs
)
UPDATE file_asset_version v
SET original_name = counted.file_name,
    detected_mime_type = counted.detected_mime_type
FROM counted
WHERE v.id = counted.file_asset_version_id
  AND counted.pair_count = 1
  AND v.original_name IS NULL
  AND v.detected_mime_type IS NULL;

-- D.3 canonical scan-state backfill.
-- Uses the real 0003 CHECK domains (asserted by B.9):
--   attachment_status: pending_validation | available | quarantined |
--                      rejected | deleted | legacy_unverified
--   scan_status:       not_scanned | pending | clean | infected | error | unknown
-- There is no attachment_status value 'unavailable'; revision 3 incorrectly
-- assumed one and mapped those branches to unknown. The mapping table below is
-- exhaustive for recognized pairs and defaults every unrecognized pair to
-- unknown/unavailable (never clean).
-- B.3 guarantees one distinct pair per version; a version with more than one
-- pair is mapped to unknown/unavailable here and is a hard blocker in B.3.
-- Deleted projections (deleted_at IS NOT NULL) are excluded; a 'deleted'
-- status without deleted_at is rejected by B.11. A version with no attachment
-- is not_scanned/unavailable unless a live job exists, then pending/unavailable.
-- NULL version digest can never become clean. ON CONFLICT DO NOTHING makes
-- reruns idempotent.
WITH pairs AS (
    SELECT DISTINCT file_asset_version_id, scan_status, attachment_status
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND deleted_at IS NULL
), counted AS (
    SELECT file_asset_version_id, scan_status, attachment_status,
           count(*) OVER (PARTITION BY file_asset_version_id) AS pair_count
    FROM pairs
), unique_pairs AS (
    SELECT file_asset_version_id, scan_status, attachment_status
    FROM counted
    WHERE pair_count = 1
), conflicting AS (
    SELECT DISTINCT file_asset_version_id
    FROM counted
    WHERE pair_count > 1
), live_job AS (
    SELECT DISTINCT file_asset_version_id
    FROM supplier_attachment_scan_job
    WHERE status IN ('queued', 'submitted')
), mapping(scan_status, attachment_status, canonical_scan, canonical_availability) AS (
    VALUES
        ('clean',       'available',          'clean',       'available'),
        ('infected',    'quarantined',        'infected',    'quarantined'),
        -- An infected verdict stays infected/quarantined even when the legacy
        -- attachment projection was not updated to quarantined. Quarantine is
        -- the fail-closed container; it never exposes the version.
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
)
INSERT INTO file_asset_version_scan_state
    (file_asset_version_id, scan_status, availability_status, policy_code, updated_at)
SELECT v.id,
       CASE
           WHEN v.sha256 IS NULL THEN 'not_scanned'
           WHEN cf.file_asset_version_id IS NOT NULL THEN 'unknown'
           WHEN u.file_asset_version_id IS NULL
            AND l.file_asset_version_id IS NOT NULL THEN 'pending'
           WHEN u.file_asset_version_id IS NULL THEN 'not_scanned'
           ELSE COALESCE(m.canonical_scan, 'unknown')
       END,
       CASE
           WHEN v.sha256 IS NOT NULL
            AND m.canonical_availability = 'available' THEN 'available'
           WHEN v.sha256 IS NOT NULL
            AND m.canonical_availability = 'quarantined' THEN 'quarantined'
           ELSE 'unavailable'
       END,
       'default_v1',
       now()
FROM file_asset_version v
LEFT JOIN unique_pairs u
  ON u.file_asset_version_id = v.id
LEFT JOIN conflicting cf
  ON cf.file_asset_version_id = v.id
LEFT JOIN mapping m
  ON m.scan_status = u.scan_status
 AND m.attachment_status = u.attachment_status
LEFT JOIN live_job l
  ON l.file_asset_version_id = v.id
ON CONFLICT (file_asset_version_id) DO NOTHING;

-- ===========================================================================
-- PART E — Functions, triggers and controlled write paths
-- ===========================================================================

-- E.1 owner guard. INSERT is allowed only for the migration/maintenance roles,
-- which means through the SECURITY DEFINER completion function or an audited
-- migration. The owner can never change outside nomi_maintenance.
CREATE OR REPLACE FUNCTION nomi_guard_file_asset_owner()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.ownership_scope = 'enterprise_owned' AND NEW.owner_enterprise_id IS NULL THEN
            RAISE EXCEPTION 'enterprise_owned file_asset requires owner_enterprise_id';
        END IF;
        IF current_user NOT IN ('nomi_migration', 'nomi_maintenance') THEN
            RAISE EXCEPTION
                'file_asset rows may only be created through the controlled upload completion path';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.owner_enterprise_id IS DISTINCT FROM NEW.owner_enterprise_id
       AND current_user <> 'nomi_maintenance'
    THEN
        RAISE EXCEPTION 'file_asset owner is immutable outside nomi_maintenance';
    END IF;
    IF NEW.ownership_scope = 'enterprise_owned' AND NEW.owner_enterprise_id IS NULL THEN
        RAISE EXCEPTION 'enterprise_owned file_asset cannot lose its owner';
    END IF;
    RETURN NEW;
END;
$$;

-- DEPLOYMENT GATE: create this trigger only after the API no longer inserts
-- file_asset rows through nomi_runtime (stage 3, after the completion-function
-- cutover). Enabling it in the same release as the schema while the legacy
-- upload path still runs as nomi_runtime would make every legacy upload fail
-- with 500. See §11.13.
CREATE TRIGGER trg_guard_file_asset_owner
    BEFORE INSERT OR UPDATE ON file_asset
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_file_asset_owner();

-- E.2 version immutability.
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
    FOR EACH ROW
    EXECUTE FUNCTION nomi_reject_file_asset_version_mutation();

-- E.3a upload-session intent guard. Creation and retargeting are separate
-- concerns: the session row is the authoritative purpose/target binding, so an
-- API bug or a compromised runtime cannot create a session for another
-- enterprise or product, nor retarget an existing session after validation.
-- The composite FKs re-check product/model/variant ownership and hierarchy;
-- this trigger additionally proves the creator's active writer membership.
CREATE OR REPLACE FUNCTION nomi_guard_upload_session()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF current_user NOT IN ('nomi_migration', 'nomi_maintenance') THEN
            IF NEW.enterprise_id IS DISTINCT FROM OLD.enterprise_id
               OR NEW.purpose IS DISTINCT FROM OLD.purpose
               OR NEW.product_id IS DISTINCT FROM OLD.product_id
               OR NEW.model_id IS DISTINCT FROM OLD.model_id
               OR NEW.variant_id IS DISTINCT FROM OLD.variant_id
               OR NEW.token_hash IS DISTINCT FROM OLD.token_hash
               OR NEW.provider_id IS DISTINCT FROM OLD.provider_id
               OR NEW.asset_id IS DISTINCT FROM OLD.asset_id
               OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
               OR NEW.object_sha256 IS DISTINCT FROM OLD.object_sha256
               OR NEW.byte_size IS DISTINCT FROM OLD.byte_size
               OR NEW.detected_mime_type IS DISTINCT FROM OLD.detected_mime_type
               OR NEW.original_name IS DISTINCT FROM OLD.original_name
               OR NEW.created_by_account_id IS DISTINCT FROM OLD.created_by_account_id
               OR NEW.created_by_membership_id IS DISTINCT FROM OLD.created_by_membership_id
               OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
               OR NEW.consumed_at IS DISTINCT FROM OLD.consumed_at
               OR NEW.consumed_asset_id IS DISTINCT FROM OLD.consumed_asset_id
               OR NEW.consumed_version_id IS DISTINCT FROM OLD.consumed_version_id
            THEN
                RAISE EXCEPTION 'upload session intent is immutable after creation';
            END IF;
            -- Revocation is one-way for runtime: NULL -> timestamp once, and
            -- never back to NULL or a different timestamp. Migration/maintenance
            -- may repair it outside this branch.
            IF NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
                IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL THEN
                    RAISE EXCEPTION 'upload session revocation is one-way';
                END IF;
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.purpose <> 'product_image' THEN
        RAISE EXCEPTION 'unsupported upload session purpose: %', NEW.purpose;
    END IF;
    IF NEW.detected_mime_type NOT IN ('image/jpeg', 'image/png') THEN
        RAISE EXCEPTION 'product_image session requires an image MIME type';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM enterprise_membership m
        WHERE m.id = NEW.created_by_membership_id
          AND m.user_account_id = NEW.created_by_account_id
          AND m.enterprise_id = NEW.enterprise_id
          AND m.membership_status = 'active'
          AND m.membership_role IN ('owner', 'admin', 'editor')
    ) THEN
        RAISE EXCEPTION
            'upload session requires an active writer membership for the session enterprise';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM enterprise e
        WHERE e.id = NEW.enterprise_id
          AND e.record_status = 'active'
    ) THEN
        RAISE EXCEPTION 'upload session enterprise must be active';
    END IF;
    IF NEW.product_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM product p
        WHERE p.id = NEW.product_id
          AND p.enterprise_id = NEW.enterprise_id
    ) THEN
        RAISE EXCEPTION
            'upload session product must belong to the session enterprise';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_upload_session
    BEFORE INSERT OR UPDATE ON enterprise_upload_session
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_upload_session();

-- E.3 digest guards: an attachment or job pointing at a version must carry the
-- version's exact digest, and a NULL version digest is never eligible.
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

-- E.4 controlled upload completion. This is the only path that inserts an
-- enterprise-owned file_asset or a file_asset_version. It runs in the caller's
-- transaction: any failure rolls back every insert and the session consumption.
CREATE OR REPLACE FUNCTION nomi_complete_upload_session(
    p_token_hash text,
    p_account_id uuid,
    p_object_sha256 text,
    p_storage_key text,
    p_byte_size bigint,
    p_detected_mime_type text,
    p_original_name text
) RETURNS TABLE (
    asset_id uuid,
    version_id uuid,
    scan_job_id uuid,
    purpose text,
    product_id uuid,
    model_id uuid,
    variant_id uuid
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_session enterprise_upload_session%ROWTYPE;
    v_asset_id uuid;
    v_version_id uuid;
    v_job_id uuid;
    v_attempt integer := 1;
    v_idempotency_key char(64);
BEGIN
    IF p_token_hash !~ '^[0-9a-f]{64}$' OR p_object_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid session token hash or object digest';
    END IF;

    SELECT * INTO v_session
    FROM enterprise_upload_session s
    WHERE s.token_hash = p_token_hash
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'upload session not found';
    END IF;
    IF v_session.consumed_at IS NOT NULL THEN
        RAISE EXCEPTION 'upload session already consumed';
    END IF;
    IF v_session.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'upload session revoked';
    END IF;
    IF v_session.expires_at <= now() THEN
        RAISE EXCEPTION 'upload session expired';
    END IF;

    IF v_session.object_sha256 IS DISTINCT FROM p_object_sha256
       OR v_session.storage_key IS DISTINCT FROM p_storage_key
       OR v_session.byte_size IS DISTINCT FROM p_byte_size
       OR v_session.detected_mime_type IS DISTINCT FROM p_detected_mime_type
       OR v_session.original_name IS DISTINCT FROM p_original_name
    THEN
        RAISE EXCEPTION 'upload does not match the session intent';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM enterprise_membership m
        WHERE m.user_account_id = p_account_id
          AND m.enterprise_id = v_session.enterprise_id
          AND m.membership_status = 'active'
          AND m.membership_role IN ('owner', 'admin', 'editor')
    ) THEN
        RAISE EXCEPTION 'active writer membership required for the session enterprise';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM enterprise e
        WHERE e.id = v_session.enterprise_id
          AND e.record_status = 'active'
    ) THEN
        RAISE EXCEPTION 'session enterprise is no longer active';
    END IF;

    -- Re-validate the immutable target at consumption time. The session FKs
    -- already prove ownership and hierarchy at creation; this re-read closes a
    -- later product/model/variant change and gives a stable error instead of a
    -- foreign-key failure in the caller transaction.
    IF v_session.purpose <> 'product_image' THEN
        RAISE EXCEPTION 'unsupported upload session purpose: %', v_session.purpose;
    END IF;
    IF p_detected_mime_type NOT IN ('image/jpeg', 'image/png') THEN
        RAISE EXCEPTION 'product_image completion requires an image MIME type';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM product p
        WHERE p.id = v_session.product_id
          AND p.enterprise_id = v_session.enterprise_id
    ) THEN
        RAISE EXCEPTION
            'session product no longer belongs to the session enterprise';
    END IF;
    IF v_session.model_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM product_model pm
        WHERE pm.id = v_session.model_id
          AND pm.product_id = v_session.product_id
    ) THEN
        RAISE EXCEPTION
            'session model no longer belongs to the session product';
    END IF;
    IF v_session.variant_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM product_variant pv
        WHERE pv.id = v_session.variant_id
          AND pv.model_id = v_session.model_id
    ) THEN
        RAISE EXCEPTION
            'session variant no longer belongs to the session model';
    END IF;

    IF v_session.asset_id IS NOT NULL THEN
        SELECT fa.id INTO v_asset_id
        FROM file_asset fa
        WHERE fa.id = v_session.asset_id
          AND fa.owner_enterprise_id = v_session.enterprise_id
          AND fa.ownership_scope = 'enterprise_owned'
          AND fa.archived_at IS NULL
        FOR UPDATE;
        IF v_asset_id IS NULL THEN
            RAISE EXCEPTION 'session asset is not owned by the session enterprise';
        END IF;
    ELSE
        INSERT INTO file_asset
            (owner_enterprise_id, ownership_scope, visibility, original_name,
             mime_type, byte_size, sha256, storage_key, uploaded_by_account_id)
        VALUES
            (v_session.enterprise_id, 'enterprise_owned', 'private', p_original_name,
             p_detected_mime_type, p_byte_size, p_object_sha256, p_storage_key,
             p_account_id)
        RETURNING id INTO v_asset_id;
    END IF;

    INSERT INTO file_asset_version
        (file_asset_id, version_no, storage_key, sha256, byte_size,
         original_name, detected_mime_type)
    SELECT v_asset_id,
           COALESCE(max(version_no), 0) + 1,
           p_storage_key, p_object_sha256, p_byte_size, p_original_name,
           p_detected_mime_type
    FROM file_asset_version
    WHERE file_asset_id = v_asset_id
    RETURNING id INTO v_version_id;

    INSERT INTO file_asset_version_scan_state
        (file_asset_version_id, scan_status, availability_status, policy_code)
    VALUES (v_version_id, 'pending', 'unavailable', 'default_v1');

    -- Identity is version-scoped: provider:version:policy:attempt. attachment_id
    -- is NOT part of the key and is NULL for session jobs. The legacy application
    -- helper keeps its historical key for existing rows only; new enqueues from
    -- both the session path and the legacy adapter must converge on this key.
    v_idempotency_key := encode(
        sha256(convert_to(
            v_session.provider_id || ':' || v_version_id::text || ':default_v1:' ||
            v_attempt::text, 'UTF8')),
        'hex');

    INSERT INTO supplier_attachment_scan_job
        (id, attachment_id, file_asset_version_id, object_sha256, provider_id,
         status, attempt_number, idempotency_key)
    VALUES
        (gen_random_uuid(), NULL, v_version_id, p_object_sha256,
         v_session.provider_id, 'queued', v_attempt, v_idempotency_key)
    RETURNING id INTO v_job_id;

    UPDATE enterprise_upload_session
    SET consumed_at = now(),
        consumed_asset_id = v_asset_id,
        consumed_version_id = v_version_id
    WHERE id = v_session.id;

    RETURN QUERY SELECT
        v_asset_id, v_version_id, v_job_id,
        v_session.purpose::text, v_session.product_id,
        v_session.model_id, v_session.variant_id;
END;
$$;

ALTER FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    TO nomi_runtime;

-- E.5 canonical scan verdict writer. Exactly one writer updates
-- file_asset_version_scan_state and the legacy attachment projection: this
-- SECURITY DEFINER function, called by the authenticated callback handler.
-- The scanner service is external and only submits signed verdicts; it receives
-- no database write role.
--
-- Callback contract: attachment_id is optional. It must be NULL for a
-- session-only job (job.attachment_id IS NULL) and must equal the job's value
-- when present; it is not part of the job identity. The legacy attachment
-- projection is derived from file_asset_version_id, so a session job can update
-- every non-deleted attachment of that version (zero or one in practice).
CREATE OR REPLACE FUNCTION nomi_apply_scan_verdict(
    p_job_id uuid,
    p_provider_id text,
    p_event_id text,
    p_body_sha256 text,
    p_object_sha256 text,
    p_verdict text,
    p_failure_code text,
    p_callback_timestamp bigint
) RETURNS TABLE (scan_status text, availability_status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_job supplier_attachment_scan_job%ROWTYPE;
    v_version_sha256 char(64);
    v_scan_status text;
    v_availability text;
BEGIN
    IF p_verdict NOT IN ('clean', 'malicious', 'error') THEN
        RAISE EXCEPTION 'unsupported verdict %', p_verdict;
    END IF;
    IF p_event_id IS NULL OR p_event_id = '' OR p_body_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'callback event id and body digest are required';
    END IF;

    SELECT * INTO v_job
    FROM supplier_attachment_scan_job j
    WHERE j.id = p_job_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'scan job not found';
    END IF;

    -- A callback event id is globally unique across jobs. A replay for a
    -- different job is a stable conflict (SQLSTATE 23505), mapped by the API to
    -- 409; it must not surface as an unhandled 500. Under concurrency the
    -- uq_supplier_scan_job_callback_event constraint is the final arbiter.
    IF EXISTS (
        SELECT 1
        FROM supplier_attachment_scan_job other
        WHERE other.callback_event_id = p_event_id
          AND other.id <> v_job.id
    ) THEN
        RAISE EXCEPTION 'scanner event id already used by another job'
            USING ERRCODE = '23505';
    END IF;

    IF v_job.provider_id <> p_provider_id THEN
        RAISE EXCEPTION 'scan job provider mismatch';
    END IF;

    -- Exact replay is idempotent; the same event id with different evidence is
    -- a conflict. Terminal jobs never accept a new event id.
    IF v_job.callback_event_id IS NOT NULL THEN
        IF v_job.callback_event_id = p_event_id
           AND v_job.callback_body_sha256 = p_body_sha256 THEN
            RETURN QUERY
                SELECT s.scan_status::text, s.availability_status::text
                FROM file_asset_version_scan_state s
                WHERE s.file_asset_version_id = v_job.file_asset_version_id;
            RETURN;
        END IF;
        RAISE EXCEPTION 'scan job already has a different terminal callback';
    END IF;

    IF v_job.status <> 'submitted' THEN
        RAISE EXCEPTION 'scan job is not in a submitted lease';
    END IF;
    IF v_job.lease_expires_at IS NULL OR v_job.lease_expires_at <= now() THEN
        RAISE EXCEPTION 'scan job lease is stale';
    END IF;

    SELECT sha256 INTO v_version_sha256
    FROM file_asset_version
    WHERE id = v_job.file_asset_version_id;

    IF v_version_sha256 IS NULL
       OR v_job.object_sha256 IS DISTINCT FROM v_version_sha256
       OR p_object_sha256 IS DISTINCT FROM v_version_sha256
    THEN
        RAISE EXCEPTION 'callback digest does not match the version content identity';
    END IF;

    -- An infected canonical verdict is terminal for the automated lifecycle.
    -- Only a reviewed maintenance repair may clear it; a later clean callback
    -- for another job/attempt must not overwrite it.
    IF EXISTS (
        SELECT 1
        FROM file_asset_version_scan_state s
        WHERE s.file_asset_version_id = v_job.file_asset_version_id
          AND s.scan_status = 'infected'
    ) AND p_verdict <> 'malicious' THEN
        RAISE EXCEPTION
            'infected version requires a reviewed maintenance repair before another verdict';
    END IF;

    UPDATE supplier_attachment_scan_job
    SET status = CASE p_verdict
                     WHEN 'clean' THEN 'clean'
                     WHEN 'malicious' THEN 'infected'
                     ELSE 'error'
                 END,
        verdict = p_verdict,
        callback_event_id = p_event_id,
        callback_received_at = now(),
        callback_timestamp = p_callback_timestamp,
        callback_body_sha256 = p_body_sha256,
        failure_code = p_failure_code,
        lease_expires_at = NULL,
        updated_at = now()
    WHERE id = v_job.id;

    v_scan_status := CASE p_verdict
                         WHEN 'clean' THEN 'clean'
                         WHEN 'malicious' THEN 'infected'
                         ELSE 'error'
                     END;
    v_availability := CASE p_verdict
                          WHEN 'clean' THEN 'available'
                          WHEN 'malicious' THEN 'quarantined'
                          ELSE 'unavailable'
                      END;

    INSERT INTO file_asset_version_scan_state
        (file_asset_version_id, scan_status, availability_status, provider_code,
         policy_code, verdict_at, verified_at, last_scan_job_id, updated_at)
    VALUES
        (v_job.file_asset_version_id, v_scan_status, v_availability,
         p_provider_id, 'default_v1', now(), now(), v_job.id, now())
    ON CONFLICT (file_asset_version_id) DO UPDATE
    SET scan_status = EXCLUDED.scan_status,
        availability_status = EXCLUDED.availability_status,
        provider_code = EXCLUDED.provider_code,
        verdict_at = EXCLUDED.verdict_at,
        verified_at = EXCLUDED.verified_at,
        last_scan_job_id = EXCLUDED.last_scan_job_id,
        updated_at = now()
    WHERE file_asset_version_scan_state.scan_status <> 'infected'
       OR EXCLUDED.scan_status = 'infected';

    -- Projection rules:
    --  * malicious: every non-deleted attachment of the version is quarantined,
    --    regardless of its previous projection (security override).
    --  * clean/error: only pending_validation and legacy_unverified history rows
    --    follow the verdict. available/rejected/deleted history is not
    --    rewritten by this function; a later reviewed repair owns those cases.
    IF p_verdict = 'malicious' THEN
        UPDATE supplier_application_attachment
        SET attachment_status = 'quarantined',
            scan_status = 'infected',
            verified_at = NULL
        WHERE file_asset_version_id = v_job.file_asset_version_id
          AND deleted_at IS NULL;
    ELSE
        UPDATE supplier_application_attachment
        SET attachment_status = CASE p_verdict
                                    WHEN 'clean' THEN 'available'
                                    ELSE 'pending_validation'
                                END,
            scan_status = CASE p_verdict
                              WHEN 'clean' THEN 'clean'
                              ELSE 'error'
                          END,
            verified_at = CASE WHEN p_verdict = 'clean' THEN now() ELSE NULL END
        WHERE file_asset_version_id = v_job.file_asset_version_id
          AND deleted_at IS NULL
          AND attachment_status IN ('pending_validation', 'legacy_unverified');
    END IF;

    RETURN QUERY SELECT v_scan_status, v_availability;
END;
$$;

ALTER FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint)
    TO nomi_runtime;

-- E.5a terminal-verdict guard. nomi_runtime keeps column-level UPDATE on the
-- job table for claim/lease/dispatch bookkeeping, but must never be able to
-- write a clean/infected verdict or callback evidence directly. Only the
-- SECURITY DEFINER verdict function (current_user = nomi_migration) may do so.
-- Dispatch recovery may still set status queued/submitted/error without a
-- verdict; that is delivery state, not scan approval.
-- DEPLOYMENT GATE: enable this trigger only after the callback handler calls
-- nomi_apply_scan_verdict (stage 3). The current legacy handler writes the job
-- directly and would fail closed with 500 if the trigger ran first.
CREATE OR REPLACE FUNCTION nomi_guard_scan_job_terminal_state()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF current_user NOT IN ('nomi_migration', 'nomi_maintenance') THEN
        -- A previously terminal job is immutable for runtime. Checking only NEW
        -- would let runtime downgrade clean/infected to error/queued/submitted.
        IF OLD.status IN ('clean', 'infected')
           OR OLD.verdict IN ('clean', 'malicious')
        THEN
            RAISE EXCEPTION
                'a terminal scan result cannot be changed by runtime';
        END IF;
        IF NEW.status IN ('clean', 'infected')
           OR NEW.verdict IN ('clean', 'malicious')
        THEN
            RAISE EXCEPTION
                'terminal scan verdict may only be written by nomi_apply_scan_verdict';
        END IF;
        IF NEW.callback_event_id IS DISTINCT FROM OLD.callback_event_id
           OR NEW.callback_received_at IS DISTINCT FROM OLD.callback_received_at
           OR NEW.callback_timestamp IS DISTINCT FROM OLD.callback_timestamp
           OR NEW.callback_body_sha256 IS DISTINCT FROM OLD.callback_body_sha256
        THEN
            RAISE EXCEPTION
                'callback evidence may only be written by nomi_apply_scan_verdict';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_scan_job_terminal_state
    BEFORE UPDATE ON supplier_attachment_scan_job
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_scan_job_terminal_state();

-- E.6 product-image trigger validated against canonical owner/state, not an
-- attachment. The existing trigger name is reused with a new body. The trigger
-- also proves the product/model/variant target belongs to the same enterprise;
-- binding is therefore not the first time target ownership is checked.
-- detected_mime_type is nullable for legacy versions: the immutable version
-- value wins when present, otherwise the historical product_image snapshot is
-- the compatibility fallback. New sessions always carry the detected value.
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
        JOIN product AS product_row
          ON product_row.id = NEW.product_id
         AND product_row.enterprise_id = NEW.enterprise_id
        LEFT JOIN product_model AS model_row
          ON model_row.id = NEW.model_id
         AND model_row.product_id = NEW.product_id
        LEFT JOIN product_variant AS variant_row
          ON variant_row.id = NEW.variant_id
         AND variant_row.model_id = NEW.model_id
        WHERE asset.id = NEW.file_asset_id
          AND asset.ownership_scope = 'enterprise_owned'
          AND asset.owner_enterprise_id = NEW.enterprise_id
          AND asset.archived_at IS NULL
          AND NEW.enterprise_id IS NOT NULL
          AND (NEW.model_id IS NULL OR model_row.id IS NOT NULL)
          AND (NEW.variant_id IS NULL OR variant_row.id IS NOT NULL)
          AND (NEW.variant_id IS NULL OR NEW.model_id IS NOT NULL)
          AND COALESCE(version.detected_mime_type, NEW.mime_type)
              IN ('image/jpeg', 'image/png')
          AND scan.scan_status = 'clean'
          AND scan.availability_status = 'available'
    ) THEN
        RAISE EXCEPTION
            'product image must reference a clean available version owned by the product enterprise';
    END IF;
    RETURN NEW;
END;
$$;

-- E.7 read-only reader contract.
CREATE VIEW v_file_asset_version_access AS
SELECT
    fa.id AS file_asset_id,
    fa.owner_enterprise_id,
    fa.visibility,
    fa.archived_at,
    fa.ownership_scope,
    fv.id AS file_asset_version_id,
    fv.version_no,
    fv.storage_key,
    fv.sha256,
    fv.byte_size,
    fv.original_name,
    fv.detected_mime_type,
    fv.created_at AS version_created_at,
    COALESCE(s.scan_status, 'not_scanned') AS scan_status,
    COALESCE(s.availability_status, 'unavailable') AS availability_status,
    s.provider_code,
    s.policy_code,
    s.verified_at
FROM file_asset fa
JOIN file_asset_version fv ON fv.file_asset_id = fa.id
LEFT JOIN file_asset_version_scan_state s ON s.file_asset_version_id = fv.id;

-- E.8 maintenance audit writer. nomi_maintenance has no direct INSERT on
-- platform_audit_event; it may only call this SECURITY DEFINER function, which
-- fixes the actor type and validates the payload. The audit table is append-only
-- for runtime and maintenance (PART F revokes UPDATE/DELETE); the database owner
-- remains able to alter it, so connection/statement logging is the independent
-- record. p_metadata must carry the ticket/reason and affected ids.
CREATE OR REPLACE FUNCTION nomi_record_maintenance_audit(
    p_action text,
    p_resource_type text,
    p_resource_id uuid,
    p_outcome text,
    p_request_id text,
    p_metadata jsonb
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_id uuid;
BEGIN
    IF p_action IS NULL OR btrim(p_action) = ''
       OR p_resource_type IS NULL OR btrim(p_resource_type) = ''
       OR p_outcome NOT IN ('success', 'denied', 'failure')
    THEN
        RAISE EXCEPTION 'invalid maintenance audit payload';
    END IF;

    INSERT INTO platform_audit_event
        (actor_account_id, actor_type, action, resource_type, resource_id,
         outcome, request_id, metadata)
    VALUES
        (NULL, 'maintenance_operator', p_action, p_resource_type, p_resource_id,
         p_outcome, p_request_id, COALESCE(p_metadata, '{}'::jsonb))
    RETURNING id INTO v_id;

    RETURN v_id;
END;
$$;

ALTER FUNCTION nomi_record_maintenance_audit(text, text, uuid, text, text, jsonb)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_record_maintenance_audit(text, text, uuid, text, text, jsonb)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_record_maintenance_audit(text, text, uuid, text, text, jsonb)
    TO nomi_maintenance;

-- ===========================================================================
-- PART F — Privileges and rollout ordering
-- ===========================================================================
-- Default privileges grant nomi_runtime ALL on newly created tables, so every
-- new object is revoked explicitly and then granted the minimum set.

REVOKE ALL ON enterprise_upload_session FROM nomi_runtime;
GRANT SELECT, INSERT ON enterprise_upload_session TO nomi_runtime;
GRANT UPDATE (revoked_at) ON enterprise_upload_session TO nomi_runtime;

REVOKE INSERT, UPDATE, DELETE ON file_asset FROM nomi_runtime;
GRANT UPDATE (visibility) ON file_asset TO nomi_runtime;

REVOKE INSERT, UPDATE, DELETE ON file_asset_version FROM nomi_runtime;

REVOKE INSERT, UPDATE, DELETE ON file_asset_version_scan_state FROM nomi_runtime;
GRANT SELECT ON file_asset_version_scan_state TO nomi_runtime;

REVOKE UPDATE ON supplier_attachment_scan_job FROM nomi_runtime;
GRANT UPDATE (status, verdict, dispatch_attempts, lease_expires_at,
              last_dispatch_error, updated_at)
    ON supplier_attachment_scan_job TO nomi_runtime;

-- F.2 Maintenance break-glass privileges: minimum surface only. Membership in
-- nomi_maintenance is granted by an administrator for a bounded window; these
-- object privileges are what the role can do once it has that membership.
-- Nothing here is granted to nomi_runtime or nomi_operator.
REVOKE ALL ON file_asset, file_asset_version, file_asset_version_scan_state
    FROM nomi_maintenance;
GRANT USAGE ON SCHEMA public TO nomi_maintenance;
GRANT SELECT ON file_asset, file_asset_version, file_asset_version_scan_state
    TO nomi_maintenance;
GRANT UPDATE (owner_enterprise_id) ON file_asset TO nomi_maintenance;
GRANT DELETE ON file_asset_version TO nomi_maintenance;
GRANT UPDATE (scan_status, availability_status, verdict_at, verified_at,
              last_scan_job_id, updated_at)
    ON file_asset_version_scan_state TO nomi_maintenance;

-- Audit is append-only for application roles. Runtime still inserts its own
-- events; maintenance writes only through nomi_record_maintenance_audit (E.8).
REVOKE UPDATE, DELETE ON platform_audit_event FROM nomi_runtime;
REVOKE UPDATE, DELETE ON platform_audit_event FROM nomi_maintenance;
REVOKE INSERT ON platform_audit_event FROM nomi_maintenance;

-- Rollout ordering (hard gate; see §11.13). A single migration cannot both add
-- the guard/revokes and keep the legacy runtime path alive:
--   stage 1 (this file's schema/functions except E.1/E.5a/F):
--     create the session table, canonical state, completion/verdict functions
--     and grants; legacy upload and callback paths continue to run.
--   stage 2 (application release):
--     create sessions through the new API, call the completion function, route
--     product-image binding through the session target, call the verdict
--     function from the callback handler.
--   stage 3 (forward migration):
--     create trg_guard_file_asset_owner and trg_guard_scan_job_terminal_state,
--     then apply the revokes above, in the same release as the cutover.
-- Enabling E.1 or E.5a before the code cutover makes the legacy path fail
-- closed with 500; revoking before the cutover makes it fail with 42501.
-- nomi_runtime never receives INSERT on file_asset/version or UPDATE on the
-- canonical state. Its job-table UPDATE remains for claim/lease/dispatch only;
-- the E.5a trigger blocks clean/infected verdicts and callback evidence.

-- ===========================================================================
-- PART G — Reconciliation queries (read-only; run before enabling readers)
-- ===========================================================================

-- G.1 canonical state versus the legacy attachment projection.
SELECT
    v.id AS file_asset_version_id,
    s.scan_status AS canonical_scan_status,
    s.availability_status AS canonical_availability,
    array_agg(DISTINCT a.scan_status) FILTER (WHERE a.id IS NOT NULL) AS attachment_scan_status,
    array_agg(DISTINCT a.attachment_status) FILTER (WHERE a.id IS NOT NULL) AS attachment_status,
    count(a.id) AS attachment_rows
FROM file_asset_version v
LEFT JOIN file_asset_version_scan_state s ON s.file_asset_version_id = v.id
LEFT JOIN supplier_application_attachment a
  ON a.file_asset_version_id = v.id
 AND a.deleted_at IS NULL
GROUP BY v.id, s.scan_status, s.availability_status
HAVING s.scan_status IS NULL
    OR (s.scan_status = 'clean' AND s.availability_status = 'available'
        AND NOT (array_agg(DISTINCT a.scan_status) FILTER (WHERE a.id IS NOT NULL) = ARRAY['clean']::varchar[]))
    OR (s.scan_status = 'infected'
        AND NOT (array_agg(DISTINCT a.attachment_status) FILTER (WHERE a.id IS NOT NULL) = ARRAY['quarantined']::varchar[]))
    -- Fail-closed rows: a version with attachments but an unknown canonical
    -- scan state came from an unrecognized or conflicting pair in D.3 and must
    -- be reviewed before readers are enabled.
    OR (s.scan_status = 'unknown' AND count(a.id) > 0)
    -- More than one distinct projection pair means a conflicting legacy row.
    OR (count(DISTINCT (a.scan_status, a.attachment_status))
        FILTER (WHERE a.id IS NOT NULL) > 1)
    -- NULL statuses are impossible after B.10 but remain a reconciliation row.
    OR (count(*) FILTER (
            WHERE a.id IS NOT NULL
              AND (a.scan_status IS NULL OR a.attachment_status IS NULL)) > 0)
    -- No attachment but a live job must be canonical pending.
    OR (count(a.id) = 0
        AND EXISTS (
            SELECT 1 FROM supplier_attachment_scan_job j
            WHERE j.file_asset_version_id = v.id
              AND j.status IN ('queued', 'submitted'))
        AND s.scan_status IS DISTINCT FROM 'pending')
    -- No attachment and no live job must be canonical not_scanned.
    OR (count(a.id) = 0
        AND NOT EXISTS (
            SELECT 1 FROM supplier_attachment_scan_job j
            WHERE j.file_asset_version_id = v.id
              AND j.status IN ('queued', 'submitted'))
        AND s.scan_status IS DISTINCT FROM 'not_scanned')
ORDER BY v.id;

-- G.2 product images whose canonical binding no longer validates.
SELECT pi.id AS product_image_id, pi.file_asset_id, pi.file_asset_version_id
FROM product_image pi
LEFT JOIN v_file_asset_version_access v
  ON v.file_asset_id = pi.file_asset_id
 AND v.file_asset_version_id = pi.file_asset_version_id
WHERE v.file_asset_id IS NULL
   OR v.owner_enterprise_id IS DISTINCT FROM pi.enterprise_id
   OR v.storage_key IS DISTINCT FROM pi.storage_key
   OR v.scan_status <> 'clean'
   OR v.availability_status <> 'available'
   OR v.archived_at IS NOT NULL;

-- G.3 jobs whose terminal verdict disagrees with canonical state.
SELECT j.id AS scan_job_id, j.status AS job_status, j.verdict,
       s.scan_status AS canonical_scan_status
FROM supplier_attachment_scan_job j
LEFT JOIN file_asset_version_scan_state s
  ON s.file_asset_version_id = j.file_asset_version_id
WHERE j.status IN ('clean', 'infected', 'error')
  AND (
      s.file_asset_version_id IS NULL
      OR (j.status = 'clean' AND s.scan_status <> 'clean')
      OR (j.status = 'infected' AND s.scan_status <> 'infected')
      OR (j.status = 'error' AND s.scan_status <> 'error')
  );

-- ===========================================================================
-- PART H — Forward-only policy and test mapping
-- ===========================================================================
-- Every migration produced from this draft is forward-only. Downgrades raise
-- and instruct a reviewed forward repair; no destructive rollback deletes rows.
--
-- The required PG16 tests are listed in the design document, revision 4
-- §11.10. All are NOT RUN. In particular:
--   * runtime direct INSERT on file_asset/file_asset_version is denied AND the
--     INSERT trigger blocks it even if the grant is restored;
--   * the completion function rejects missing/expired/revoked/consumed tokens,
--     foreign memberships and intent mismatches;
--   * conflicting prechecks raise and abort;
--   * the backfill is deterministic and rerunnable with stable counts;
--   * duplicate active jobs per (version, provider) are rejected;
--   * repeated callbacks are idempotent, changed evidence conflicts, and an
--     event id reused by another job returns a stable 409/23505;
--   * relation exactly-one-target and unique keys are enforced;
--   * PART A passes as nomi_migration without CREATEROLE/ADMIN OPTION, and
--     raises for a wrong membership instead of attempting a REVOKE;
--   * session creation rejects a foreign membership/product/model/variant and
--     the intent cannot be retargeted; completion re-validates the target;
--   * E.5a rejects runtime writes of clean/infected verdicts and callback
--     evidence while still allowing queued/submitted/error dispatch state.
