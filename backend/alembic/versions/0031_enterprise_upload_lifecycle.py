"""Add enterprise upload sessions and canonical version scan state.

Revision ID: 0031_enterprise_upload_lifecycle
Revises: 0030_self_service_enterprise

This is the additive schema for Issue #7 (enterprise upload lifecycle):

- ``upload_session`` records a short-lived, single-use, enterprise-scoped
  upload intent that is not tied to a supplier application. Only the SHA-256
  digest of the bearer token is stored.
- ``file_asset_version_scan_state`` becomes the canonical scan/availability
  owner for an immutable file version. ``supplier_application_attachment``
  remains a compatibility projection for legacy application screens.
- ``supplier_attachment_scan_job`` can now bind to a file version without an
  attachment (``attachment_id`` becomes nullable) and keeps all delivery,
  lease, retry and callback evidence columns.
- ``file_asset.owner_enterprise_id`` plus ``file_asset_version.original_name``
  / ``detected_mime_type`` carry canonical ownership and metadata so product
  media and the file center no longer need an application attachment row.
- Controlled SECURITY DEFINER functions own every write to the protected
  upload/scan tables (``upload_session``, ``file_asset``, ``file_asset_version``,
  ``supplier_application_attachment``, ``supplier_attachment_scan_job`` and
  ``file_asset_version_scan_state``). The runtime role receives EXECUTE on the
  API-facing functions only; direct table writes stay revoked by
  ``backend/scripts/grant_runtime_role.sql``.

Upgrade fails closed on conflicting legacy scan-state or version-metadata
projections before backfilling. ``downgrade`` performs a structural rollback
(restoring the 0021 product-image trigger and dropping 0031 objects) and
refuses to run if any version-only scan job exists, so evidence is not silently
discarded. Production rollback should prefer restoring the verified pre-
migration backup or a reviewed forward repair migration.
"""

from alembic import op

revision = "0031_enterprise_upload_lifecycle"
down_revision = "0030_self_service_enterprise"
branch_labels = None
depends_on = None


def _exec(bind, sql: str) -> None:
    bind.exec_driver_sql(sql)


def upgrade() -> None:
    bind = op.get_bind()

    # ------------------------------------------------------------------
    # 1. Canonical asset owner and immutable version metadata columns.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        ALTER TABLE public.file_asset
            ADD COLUMN owner_enterprise_id UUID REFERENCES public.enterprise(id) ON DELETE RESTRICT;
        CREATE INDEX ix_file_asset_owner_enterprise
            ON public.file_asset (owner_enterprise_id, created_at DESC)
            WHERE owner_enterprise_id IS NOT NULL;

        ALTER TABLE public.file_asset_version
            ADD COLUMN original_name VARCHAR(255),
            ADD COLUMN detected_mime_type VARCHAR(160);
        """,
    )

    # ------------------------------------------------------------------
    # 2. Shared enterprise upload session.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        CREATE TABLE public.upload_session (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_kind VARCHAR(16) NOT NULL,
            owner_enterprise_id UUID REFERENCES public.enterprise(id) ON DELETE RESTRICT,
            purpose VARCHAR(48) NOT NULL,
            product_id UUID,
            model_id UUID,
            variant_id UUID,
            application_id UUID REFERENCES public.supplier_application(id) ON DELETE RESTRICT,
            step_code VARCHAR(32),
            attachment_category VARCHAR(32),
            token_hash CHAR(64) NOT NULL UNIQUE,
            provider_id VARCHAR(120) NOT NULL DEFAULT '',
            storage_key VARCHAR(512) NOT NULL UNIQUE,
            expected_size_bytes BIGINT NOT NULL,
            expected_sha256 CHAR(64),
            declared_mime_type VARCHAR(160) NOT NULL,
            original_name VARCHAR(255) NOT NULL,
            created_by_account_id UUID NOT NULL
                REFERENCES public.user_account(id) ON DELETE RESTRICT,
            created_by_membership_id UUID
                REFERENCES public.enterprise_membership(id) ON DELETE RESTRICT,
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ,
            consumed_at TIMESTAMPTZ,
            consumed_asset_id UUID REFERENCES public.file_asset(id) ON DELETE RESTRICT,
            consumed_version_id UUID REFERENCES public.file_asset_version(id) ON DELETE RESTRICT,
            consumed_attachment_id UUID
                REFERENCES public.supplier_application_attachment(id) ON DELETE RESTRICT,
            consumed_scan_job_id UUID
                REFERENCES public.supplier_attachment_scan_job(id) ON DELETE RESTRICT,
            consumed_object_sha256 CHAR(64),
            consumed_storage_key VARCHAR(512),
            consumed_byte_size BIGINT,
            consumed_detected_mime_type VARCHAR(160),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_upload_session_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_upload_session_storage_key CHECK (
                storage_key <> '' AND storage_key !~ '(^/|\\\\|(^|/)\\.\\.?(/|$))'
            ),
            CONSTRAINT ck_upload_session_expected_hash CHECK (
                expected_sha256 IS NULL OR expected_sha256 ~ '^[0-9a-f]{64}$'
            ),
            CONSTRAINT ck_upload_session_size CHECK (expected_size_bytes > 0),
            CONSTRAINT ck_upload_session_mime CHECK (
                declared_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')
            ),
            CONSTRAINT ck_upload_session_original_name CHECK (original_name <> ''),
            CONSTRAINT ck_upload_session_owner CHECK (
                (owner_kind = 'enterprise'
                 AND owner_enterprise_id IS NOT NULL
                 AND created_by_membership_id IS NOT NULL)
                OR (owner_kind = 'applicant'
                    AND owner_enterprise_id IS NULL
                    AND created_by_membership_id IS NULL)
            ),
            CONSTRAINT ck_upload_session_purpose CHECK (
                purpose IN ('product_image', 'enterprise_file', 'supplier_application_attachment')
            ),
            CONSTRAINT ck_upload_session_target CHECK (
                (purpose = 'product_image'
                 AND owner_kind = 'enterprise'
                 AND product_id IS NOT NULL
                 AND application_id IS NULL
                 AND attachment_category IS NULL)
                OR (purpose = 'enterprise_file'
                    AND owner_kind = 'enterprise'
                    AND product_id IS NULL AND model_id IS NULL AND variant_id IS NULL
                    AND application_id IS NULL AND attachment_category IS NULL)
                OR (purpose = 'supplier_application_attachment'
                    AND product_id IS NULL AND model_id IS NULL AND variant_id IS NULL
                    AND application_id IS NOT NULL
                    AND step_code IS NOT NULL
                    AND attachment_category IS NOT NULL)
            ),
            CONSTRAINT ck_upload_session_image_mime CHECK (
                purpose <> 'product_image'
                OR declared_mime_type IN ('image/jpeg', 'image/png')
            ),
            CONSTRAINT ck_upload_session_step_code CHECK (
                step_code IS NULL
                OR step_code IN ('enterprise', 'factory', 'products',
                                 'equipment_capacity', 'quality_qualification', 'site_media')
            ),
            CONSTRAINT ck_upload_session_attachment_category CHECK (
                attachment_category IS NULL OR attachment_category = 'evidence'
            ),
            CONSTRAINT ck_upload_session_target_hierarchy CHECK (
                variant_id IS NULL OR model_id IS NOT NULL
            ),
            CONSTRAINT ck_upload_session_expiry CHECK (expires_at > created_at),
            CONSTRAINT ck_upload_session_consumed CHECK (
                (consumed_at IS NULL
                 AND consumed_asset_id IS NULL AND consumed_version_id IS NULL
                 AND consumed_attachment_id IS NULL AND consumed_scan_job_id IS NULL
                 AND consumed_object_sha256 IS NULL AND consumed_storage_key IS NULL
                 AND consumed_byte_size IS NULL AND consumed_detected_mime_type IS NULL)
                OR (consumed_at IS NOT NULL
                    AND consumed_asset_id IS NOT NULL AND consumed_version_id IS NOT NULL
                    AND consumed_object_sha256 IS NOT NULL
                    AND consumed_storage_key IS NOT NULL
                    AND consumed_byte_size IS NOT NULL
                    AND consumed_detected_mime_type IS NOT NULL
                    AND ((purpose = 'supplier_application_attachment'
                          AND consumed_attachment_id IS NOT NULL)
                         OR (purpose <> 'supplier_application_attachment'
                             AND consumed_attachment_id IS NULL)))
            ),
            CONSTRAINT ck_upload_session_consumed_hash CHECK (
                consumed_object_sha256 IS NULL OR consumed_object_sha256 ~ '^[0-9a-f]{64}$'
            ),
            CONSTRAINT fk_upload_session_product_enterprise
                FOREIGN KEY (product_id, owner_enterprise_id)
                REFERENCES public.product(id, enterprise_id) ON DELETE RESTRICT,
            CONSTRAINT fk_upload_session_model_product
                FOREIGN KEY (model_id, product_id)
                REFERENCES public.product_model(id, product_id) ON DELETE RESTRICT,
            CONSTRAINT fk_upload_session_variant_model
                FOREIGN KEY (variant_id, model_id)
                REFERENCES public.product_variant(id, model_id) ON DELETE RESTRICT
        );

        CREATE INDEX ix_upload_session_enterprise
            ON public.upload_session (owner_enterprise_id, created_at DESC);
        CREATE INDEX ix_upload_session_application
            ON public.upload_session (application_id, created_at DESC)
            WHERE application_id IS NOT NULL;
        CREATE INDEX ix_upload_session_expiry
            ON public.upload_session (expires_at)
            WHERE consumed_at IS NULL AND revoked_at IS NULL;
        """,
    )

    # ------------------------------------------------------------------
    # 3. Scan jobs bind to immutable versions; canonical scan state.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        ALTER TABLE public.supplier_attachment_scan_job
            ALTER COLUMN attachment_id DROP NOT NULL;

        ALTER TABLE public.supplier_attachment_scan_job
            ADD CONSTRAINT fk_scan_job_file_asset_version
            FOREIGN KEY (file_asset_version_id)
            REFERENCES public.file_asset_version(id) ON DELETE RESTRICT;

        CREATE UNIQUE INDEX uq_supplier_scan_job_active_version_provider
            ON public.supplier_attachment_scan_job (file_asset_version_id, provider_id)
            WHERE status IN ('queued', 'submitted');

        CREATE UNIQUE INDEX uq_supplier_scan_job_version_only_attempt
            ON public.supplier_attachment_scan_job (file_asset_version_id, attempt_number)
            WHERE attachment_id IS NULL;

        CREATE TABLE public.file_asset_version_scan_state (
            file_asset_version_id UUID PRIMARY KEY
                REFERENCES public.file_asset_version(id) ON DELETE CASCADE,
            scan_status VARCHAR(20) NOT NULL,
            availability_status VARCHAR(20) NOT NULL,
            provider_code VARCHAR(120),
            policy_code VARCHAR(64) NOT NULL DEFAULT 'default_v1',
            verdict_at TIMESTAMPTZ,
            verified_at TIMESTAMPTZ,
            last_scan_job_id UUID
                REFERENCES public.supplier_attachment_scan_job(id) ON DELETE SET NULL,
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
            ON public.file_asset_version_scan_state (file_asset_version_id)
            WHERE scan_status = 'clean' AND availability_status = 'available';
        """,
    )

    # ------------------------------------------------------------------
    # 4. Fail-closed prechecks and deterministic backfill of legacy rows.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        DO $$
        DECLARE
            v_conflicts bigint;
        BEGIN
            SELECT count(*) INTO v_conflicts
            FROM (
                SELECT a.file_asset_version_id
                FROM public.supplier_application_attachment a
                WHERE a.file_asset_version_id IS NOT NULL
                  AND a.deleted_at IS NULL
                GROUP BY a.file_asset_version_id
                HAVING count(DISTINCT (a.attachment_status, a.scan_status)) > 1
            ) conflicting_versions;
            IF v_conflicts > 0 THEN
                RAISE EXCEPTION
                    'Cannot backfill canonical scan state: %% file version(s) have conflicting legacy attachment states. Reconcile supplier_application_attachment before upgrading.',
                    v_conflicts;
            END IF;

            SELECT count(*) INTO v_conflicts
            FROM (
                SELECT a.file_asset_version_id
                FROM public.supplier_application_attachment a
                WHERE a.file_asset_version_id IS NOT NULL
                  AND a.deleted_at IS NULL
                GROUP BY a.file_asset_version_id
                HAVING count(DISTINCT (a.file_name, a.detected_mime_type)) > 1
            ) conflicting_metadata;
            IF v_conflicts > 0 THEN
                RAISE EXCEPTION
                    'Cannot backfill canonical version metadata: %% file version(s) have conflicting legacy attachment metadata. Reconcile supplier_application_attachment before upgrading.',
                    v_conflicts;
            END IF;

            SELECT count(*) INTO v_conflicts
            FROM (
                SELECT fa.id
                FROM public.file_asset fa
                JOIN (
                    SELECT a.file_asset_id, sa.enterprise_id
                    FROM public.supplier_application_attachment a
                    JOIN public.supplier_application sa ON sa.id = a.application_id
                    WHERE sa.enterprise_id IS NOT NULL
                    UNION
                    SELECT pi.file_asset_id, pi.enterprise_id
                    FROM public.product_image pi
                    UNION
                    SELECT r.file_asset_id, r.enterprise_id
                    FROM public.file_asset_relation r
                    WHERE r.enterprise_id IS NOT NULL
                    UNION
                    SELECT r.file_asset_id, p.enterprise_id
                    FROM public.file_asset_relation r
                    JOIN public.product p ON p.id = r.product_id
                    WHERE r.product_id IS NOT NULL
                ) candidates ON candidates.file_asset_id = fa.id
                WHERE fa.ownership_scope = 'enterprise_owned'
                GROUP BY fa.id
                HAVING count(DISTINCT candidates.enterprise_id) > 1
            ) conflicting_owners;
            IF v_conflicts > 0 THEN
                RAISE EXCEPTION
                    'Cannot backfill canonical asset owner: %% enterprise-owned asset(s) have multiple candidate enterprises. Reconcile before upgrading.',
                    v_conflicts;
            END IF;
        END;
        $$;

        -- Deterministic owner backfill: only a single unambiguous candidate.
        UPDATE public.file_asset fa
        SET owner_enterprise_id = candidate.enterprise_id
        FROM (
            SELECT candidates.file_asset_id,
                   min(candidates.enterprise_id::text)::uuid AS enterprise_id
            FROM (
                SELECT a.file_asset_id, sa.enterprise_id
                FROM public.supplier_application_attachment a
                JOIN public.supplier_application sa ON sa.id = a.application_id
                WHERE sa.enterprise_id IS NOT NULL
                UNION
                SELECT pi.file_asset_id, pi.enterprise_id
                FROM public.product_image pi
                UNION
                SELECT r.file_asset_id, r.enterprise_id
                FROM public.file_asset_relation r
                WHERE r.enterprise_id IS NOT NULL
                UNION
                SELECT r.file_asset_id, p.enterprise_id
                FROM public.file_asset_relation r
                JOIN public.product p ON p.id = r.product_id
                WHERE r.product_id IS NOT NULL
            ) candidates
            GROUP BY candidates.file_asset_id
            HAVING count(DISTINCT candidates.enterprise_id) = 1
        ) candidate
        WHERE fa.id = candidate.file_asset_id
          AND fa.ownership_scope = 'enterprise_owned'
          AND fa.owner_enterprise_id IS NULL;

        -- Deterministic version metadata backfill from the single legacy projection.
        UPDATE public.file_asset_version fav
        SET original_name = latest.file_name,
            detected_mime_type = latest.detected_mime_type
        FROM (
            SELECT DISTINCT ON (a.file_asset_version_id)
                   a.file_asset_version_id,
                   a.file_name,
                   a.detected_mime_type
            FROM public.supplier_application_attachment a
            WHERE a.file_asset_version_id IS NOT NULL
              AND a.deleted_at IS NULL
            ORDER BY a.file_asset_version_id, a.created_at DESC, a.id DESC
        ) latest
        WHERE fav.id = latest.file_asset_version_id
          AND (fav.original_name IS NULL OR fav.detected_mime_type IS NULL);

        -- Deterministic canonical scan-state backfill for every live legacy projection.
        INSERT INTO public.file_asset_version_scan_state
            (file_asset_version_id, scan_status, availability_status, provider_code,
             verdict_at, verified_at, last_scan_job_id)
        SELECT
            latest.file_asset_version_id,
            CASE
                WHEN latest.attachment_status = 'available' AND latest.scan_status = 'clean'
                    THEN 'clean'
                WHEN latest.attachment_status = 'quarantined' OR latest.scan_status = 'infected'
                    THEN 'infected'
                WHEN latest.scan_status = 'pending' THEN 'pending'
                WHEN latest.scan_status = 'error' THEN 'error'
                WHEN latest.scan_status = 'not_scanned' THEN 'not_scanned'
                ELSE 'unknown'
            END,
            CASE
                WHEN latest.attachment_status = 'available' AND latest.scan_status = 'clean'
                    THEN 'available'
                WHEN latest.attachment_status = 'quarantined' OR latest.scan_status = 'infected'
                    THEN 'quarantined'
                ELSE 'unavailable'
            END,
            job.provider_code,
            CASE WHEN latest.attachment_status = 'available' AND latest.scan_status = 'clean'
                 THEN latest.verified_at END,
            CASE WHEN latest.attachment_status = 'available' AND latest.scan_status = 'clean'
                 THEN latest.verified_at END,
            job.last_scan_job_id
        FROM (
            SELECT DISTINCT ON (a.file_asset_version_id)
                   a.id AS attachment_id,
                   a.file_asset_version_id,
                   a.attachment_status,
                   a.scan_status,
                   a.verified_at,
                   a.created_at
            FROM public.supplier_application_attachment a
            WHERE a.file_asset_version_id IS NOT NULL
              AND a.deleted_at IS NULL
            ORDER BY a.file_asset_version_id, a.created_at DESC, a.id DESC
        ) latest
        LEFT JOIN LATERAL (
            SELECT j.id AS last_scan_job_id, j.provider_id AS provider_code
            FROM public.supplier_attachment_scan_job j
            WHERE j.attachment_id = latest.attachment_id
              AND j.file_asset_version_id = latest.file_asset_version_id
            ORDER BY j.created_at DESC, j.id DESC
            LIMIT 1
        ) job ON TRUE
        ON CONFLICT (file_asset_version_id) DO NOTHING;
        """,
    )

    # ------------------------------------------------------------------
    # 5. Product image trigger now validates canonical scan state (or the
    #    legacy projection when no canonical row exists for the version).
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        CREATE OR REPLACE FUNCTION public.nomi_validate_product_image_asset()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM public.file_asset AS asset
                JOIN public.file_asset_version AS version
                  ON version.id = NEW.file_asset_version_id
                 AND version.file_asset_id = asset.id
                 AND version.storage_key = NEW.storage_key
                LEFT JOIN public.file_asset_version_scan_state AS scan_state
                  ON scan_state.file_asset_version_id = version.id
                WHERE asset.id = NEW.file_asset_id
                  AND asset.ownership_scope = 'enterprise_owned'
                  AND asset.archived_at IS NULL
                  AND (
                      asset.owner_enterprise_id = NEW.enterprise_id
                      OR (asset.owner_enterprise_id IS NULL AND EXISTS (
                          SELECT 1
                          FROM public.supplier_application_attachment owner_attachment
                          JOIN public.supplier_application owner_application
                            ON owner_application.id = owner_attachment.application_id
                          WHERE owner_attachment.file_asset_id = asset.id
                            AND owner_attachment.file_asset_version_id = version.id
                            AND owner_application.enterprise_id = NEW.enterprise_id
                      ))
                  )
                  AND (
                      (scan_state.file_asset_version_id IS NOT NULL
                       AND scan_state.scan_status = 'clean'
                       AND scan_state.availability_status = 'available'
                       AND COALESCE(
                           version.detected_mime_type,
                           (SELECT a.detected_mime_type
                            FROM public.supplier_application_attachment a
                            WHERE a.file_asset_id = asset.id
                              AND a.file_asset_version_id = version.id
                              AND a.deleted_at IS NULL
                            ORDER BY a.created_at DESC, a.id DESC
                            LIMIT 1)
                       ) IN ('image/jpeg', 'image/png'))
                      OR (scan_state.file_asset_version_id IS NULL AND EXISTS (
                          SELECT 1
                          FROM public.supplier_application_attachment attachment
                          JOIN public.supplier_application application
                            ON application.id = attachment.application_id
                          WHERE attachment.file_asset_id = asset.id
                            AND attachment.file_asset_version_id = version.id
                            AND application.enterprise_id = NEW.enterprise_id
                            AND attachment.detected_mime_type IN ('image/jpeg', 'image/png')
                            AND attachment.attachment_status = 'available'
                            AND attachment.scan_status = 'clean'
                            AND attachment.deleted_at IS NULL
                      ))
                  )
            ) THEN
                RAISE EXCEPTION
                    'product image must reference a clean scanned image asset of the product enterprise';
            END IF;
            RETURN NEW;
        END;
        $$;
        """,
    )

    # ------------------------------------------------------------------
    # 6. Controlled write functions (SECURITY DEFINER, fixed search_path).
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        -- Upload-session intent guard: ownership/purpose/target are immutable
        -- and creation re-validates active writer membership or applicant
        -- ownership under a share lock.
        CREATE OR REPLACE FUNCTION public.nomi_guard_upload_session()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_application public.supplier_application%%ROWTYPE;
            v_enterprise_status text;
            v_membership record;
            v_table_owner text;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                SELECT pg_catalog.pg_get_userbyid(c.relowner) INTO v_table_owner
                FROM pg_catalog.pg_class c
                WHERE c.oid = 'public.upload_session'::regclass;
                IF NEW.owner_kind IS DISTINCT FROM OLD.owner_kind
                   OR NEW.owner_enterprise_id IS DISTINCT FROM OLD.owner_enterprise_id
                   OR NEW.purpose IS DISTINCT FROM OLD.purpose
                   OR NEW.product_id IS DISTINCT FROM OLD.product_id
                   OR NEW.model_id IS DISTINCT FROM OLD.model_id
                   OR NEW.variant_id IS DISTINCT FROM OLD.variant_id
                   OR NEW.application_id IS DISTINCT FROM OLD.application_id
                   OR NEW.step_code IS DISTINCT FROM OLD.step_code
                   OR NEW.attachment_category IS DISTINCT FROM OLD.attachment_category
                   OR NEW.token_hash IS DISTINCT FROM OLD.token_hash
                   OR NEW.provider_id IS DISTINCT FROM OLD.provider_id
                   OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
                   OR NEW.expected_size_bytes IS DISTINCT FROM OLD.expected_size_bytes
                   OR NEW.expected_sha256 IS DISTINCT FROM OLD.expected_sha256
                   OR NEW.declared_mime_type IS DISTINCT FROM OLD.declared_mime_type
                   OR NEW.original_name IS DISTINCT FROM OLD.original_name
                   OR NEW.created_by_account_id IS DISTINCT FROM OLD.created_by_account_id
                   OR NEW.created_by_membership_id IS DISTINCT FROM OLD.created_by_membership_id
                   OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
                   OR NEW.consumed_at IS DISTINCT FROM OLD.consumed_at
                   OR NEW.consumed_asset_id IS DISTINCT FROM OLD.consumed_asset_id
                   OR NEW.consumed_version_id IS DISTINCT FROM OLD.consumed_version_id
                   OR NEW.consumed_attachment_id IS DISTINCT FROM OLD.consumed_attachment_id
                   OR NEW.consumed_scan_job_id IS DISTINCT FROM OLD.consumed_scan_job_id
                   OR NEW.consumed_object_sha256 IS DISTINCT FROM OLD.consumed_object_sha256
                   OR NEW.consumed_storage_key IS DISTINCT FROM OLD.consumed_storage_key
                   OR NEW.consumed_byte_size IS DISTINCT FROM OLD.consumed_byte_size
                   OR NEW.consumed_detected_mime_type IS DISTINCT FROM OLD.consumed_detected_mime_type
                THEN
                    IF session_user <> v_table_owner THEN
                        RAISE EXCEPTION 'upload session intent is immutable after creation';
                    END IF;
                END IF;
                IF NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
                    IF session_user <> v_table_owner
                       AND (OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL)
                    THEN
                        RAISE EXCEPTION 'upload session revocation is one-way';
                    END IF;
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.owner_kind = 'enterprise' THEN
                SELECT e.record_status INTO v_enterprise_status
                FROM public.enterprise e
                WHERE e.id = NEW.owner_enterprise_id
                FOR SHARE;
                IF NOT FOUND OR v_enterprise_status <> 'active' THEN
                    RAISE EXCEPTION 'upload session enterprise must be active';
                END IF;
                SELECT m.membership_status, m.membership_role INTO v_membership
                FROM public.enterprise_membership m
                WHERE m.id = NEW.created_by_membership_id
                  AND m.user_account_id = NEW.created_by_account_id
                  AND m.enterprise_id = NEW.owner_enterprise_id
                FOR SHARE;
                IF NOT FOUND
                   OR v_membership.membership_status <> 'active'
                   OR v_membership.membership_role NOT IN ('owner', 'admin', 'editor')
                THEN
                    RAISE EXCEPTION
                        'upload session requires an active writer membership for the session enterprise';
                END IF;
                IF NEW.purpose = 'product_image' AND NOT EXISTS (
                    SELECT 1 FROM public.product p
                    WHERE p.id = NEW.product_id
                      AND p.enterprise_id = NEW.owner_enterprise_id
                ) THEN
                    RAISE EXCEPTION 'upload session product must belong to the session enterprise';
                END IF;
                RETURN NEW;
            END IF;

            -- applicant-owned session: legacy supplier application evidence.
            SELECT * INTO v_application
            FROM public.supplier_application sa
            WHERE sa.id = NEW.application_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'upload session application does not exist';
            END IF;
            IF v_application.status NOT IN ('draft', 'supplement_required') THEN
                RAISE EXCEPTION 'attachments may only be added to an editable application';
            END IF;
            IF NEW.owner_kind <> 'applicant'
               OR NEW.created_by_account_id <> v_application.applicant_account_id
               OR v_application.enterprise_id IS NOT NULL
            THEN
                RAISE EXCEPTION
                    'applicant upload session requires the applicant account of an enterprise-less application';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_guard_upload_session
            BEFORE INSERT OR UPDATE ON public.upload_session
            FOR EACH ROW EXECUTE FUNCTION public.nomi_guard_upload_session();

        -- Internal artifact writer shared by both completion functions.
        CREATE OR REPLACE FUNCTION public.nomi_insert_upload_objects(
            p_purpose text,
            p_owner_kind text,
            p_owner_enterprise_id uuid,
            p_application_id uuid,
            p_step_code text,
            p_attachment_category text,
            p_account_id uuid,
            p_provider_id text,
            p_storage_key text,
            p_object_sha256 text,
            p_byte_size bigint,
            p_detected_mime_type text,
            p_original_name text
        ) RETURNS TABLE (
            asset_id uuid, version_id uuid, scan_job_id uuid, attachment_id uuid
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_asset_id uuid := gen_random_uuid();
            v_version_id uuid := gen_random_uuid();
            v_job_id uuid;
            v_attachment_id uuid;
            v_provider text := btrim(COALESCE(p_provider_id, ''));
            v_key text;
        BEGIN
            INSERT INTO public.file_asset
                (id, storage_key, original_name, mime_type, byte_size, sha256,
                 uploaded_by_account_id, ownership_scope, visibility, owner_enterprise_id)
            VALUES
                (v_asset_id, p_storage_key, p_original_name, p_detected_mime_type,
                 p_byte_size, p_object_sha256, p_account_id,
                 CASE WHEN p_owner_kind = 'enterprise'
                      THEN 'enterprise_owned' ELSE 'applicant_owned' END,
                 'private', p_owner_enterprise_id);
            INSERT INTO public.file_asset_version
                (id, file_asset_id, version_no, storage_key, sha256, byte_size,
                 original_name, detected_mime_type)
            VALUES
                (v_version_id, v_asset_id, 1, p_storage_key, p_object_sha256,
                 p_byte_size, p_original_name, p_detected_mime_type);
            IF p_purpose = 'supplier_application_attachment' THEN
                v_attachment_id := gen_random_uuid();
                INSERT INTO public.supplier_application_attachment
                    (id, application_id, revision_id, step_code, storage_key, file_name,
                     mime_type, file_size_bytes, uploaded_by_account_id, file_asset_id,
                     file_asset_version_id, attachment_category, attachment_status,
                     declared_mime_type, detected_mime_type, sha256, scan_status)
                VALUES
                    (v_attachment_id, p_application_id, NULL, p_step_code, p_storage_key,
                     p_original_name, p_detected_mime_type, p_byte_size, p_account_id,
                     v_asset_id, v_version_id, COALESCE(p_attachment_category, 'evidence'),
                     'pending_validation', p_detected_mime_type, p_detected_mime_type,
                     p_object_sha256, 'pending');
            END IF;
            IF v_provider <> '' AND lower(v_provider) <> 'unavailable' THEN
                v_job_id := gen_random_uuid();
                v_key := encode(sha256(convert_to(
                    v_provider || ':' || COALESCE(v_attachment_id::text, v_version_id::text)
                    || ':' || v_version_id::text || ':1', 'UTF8')), 'hex');
                INSERT INTO public.supplier_attachment_scan_job
                    (id, attachment_id, file_asset_version_id, object_sha256, provider_id,
                     status, attempt_number, idempotency_key)
                VALUES
                    (v_job_id, v_attachment_id, v_version_id, p_object_sha256, v_provider,
                     'queued', 1, v_key);
            END IF;
            INSERT INTO public.file_asset_version_scan_state
                (file_asset_version_id, scan_status, availability_status, provider_code,
                 last_scan_job_id)
            VALUES
                (v_version_id, 'pending', 'unavailable', NULLIF(v_provider, ''), v_job_id);
            asset_id := v_asset_id;
            version_id := v_version_id;
            scan_job_id := v_job_id;
            attachment_id := v_attachment_id;
            RETURN NEXT;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.nomi_complete_upload_session(
            p_raw_token text,
            p_account_id uuid,
            p_object_sha256 text,
            p_storage_key text,
            p_byte_size bigint,
            p_detected_mime_type text,
            p_original_name text
        ) RETURNS TABLE (
            asset_id uuid, version_id uuid, scan_job_id uuid, attachment_id uuid,
            purpose text, product_id uuid, model_id uuid, variant_id uuid, application_id uuid
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_session public.upload_session%%ROWTYPE;
            v_application public.supplier_application%%ROWTYPE;
            v_token_hash char(64);
            v_enterprise_status text;
            v_membership record;
            v_asset uuid;
            v_version uuid;
            v_job uuid;
            v_attachment uuid;
        BEGIN
            IF p_raw_token IS NULL
               OR p_raw_token !~ '^[A-Za-z0-9_-]{20,200}$'
               OR p_object_sha256 IS NULL
               OR p_object_sha256 !~ '^[0-9a-f]{64}$'
               OR p_storage_key IS NULL OR p_storage_key = ''
               OR p_byte_size IS NULL OR p_byte_size <= 0
               OR p_detected_mime_type IS NULL
               OR p_original_name IS NULL OR p_original_name = ''
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:invalid_credential';
            END IF;
            v_token_hash := encode(sha256(convert_to(p_raw_token, 'UTF8')), 'hex');
            SELECT * INTO v_session
            FROM public.upload_session s
            WHERE s.token_hash = v_token_hash
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:session_not_found';
            END IF;
            IF p_account_id IS NULL OR v_session.created_by_account_id <> p_account_id THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:credential_other_account';
            END IF;
            IF v_session.revoked_at IS NOT NULL THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:credential_revoked';
            END IF;
            IF v_session.expires_at <= now() THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:credential_expired';
            END IF;

            IF v_session.owner_kind = 'enterprise' THEN
                SELECT e.record_status INTO v_enterprise_status
                FROM public.enterprise e
                WHERE e.id = v_session.owner_enterprise_id
                FOR SHARE;
                IF NOT FOUND OR v_enterprise_status <> 'active' THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:session_enterprise_inactive';
                END IF;
                SELECT m.membership_status, m.membership_role INTO v_membership
                FROM public.enterprise_membership m
                WHERE m.id = v_session.created_by_membership_id
                  AND m.user_account_id = p_account_id
                  AND m.enterprise_id = v_session.owner_enterprise_id
                FOR SHARE;
                IF NOT FOUND
                   OR v_membership.membership_status <> 'active'
                   OR v_membership.membership_role NOT IN ('owner', 'admin', 'editor')
                THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:writer_membership_required';
                END IF;
            END IF;

            IF v_session.purpose = 'supplier_application_attachment' THEN
                SELECT * INTO v_application
                FROM public.supplier_application sa
                WHERE sa.id = v_session.application_id
                FOR SHARE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:application_not_found';
                END IF;
                IF v_application.status NOT IN ('draft', 'supplement_required') THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:application_not_editable';
                END IF;
                IF v_session.owner_kind = 'applicant' THEN
                    IF v_application.enterprise_id IS NOT NULL
                       OR v_application.applicant_account_id <> p_account_id
                    THEN
                        RAISE EXCEPTION USING ERRCODE = 'P0001',
                            MESSAGE = 'nomi_upload:application_owner_mismatch';
                    END IF;
                ELSIF v_application.enterprise_id IS DISTINCT FROM v_session.owner_enterprise_id THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:application_enterprise_mismatch';
                END IF;
            END IF;

            IF v_session.consumed_at IS NOT NULL THEN
                IF p_object_sha256 = v_session.consumed_object_sha256
                   AND p_storage_key = v_session.consumed_storage_key
                   AND p_byte_size = v_session.consumed_byte_size
                   AND p_detected_mime_type = v_session.consumed_detected_mime_type
                   AND p_original_name = v_session.original_name
                THEN
                    asset_id := v_session.consumed_asset_id;
                    version_id := v_session.consumed_version_id;
                    scan_job_id := v_session.consumed_scan_job_id;
                    attachment_id := v_session.consumed_attachment_id;
                    purpose := v_session.purpose;
                    product_id := v_session.product_id;
                    model_id := v_session.model_id;
                    variant_id := v_session.variant_id;
                    application_id := v_session.application_id;
                    RETURN NEXT;
                    RETURN;
                END IF;
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:consumed_content_mismatch';
            END IF;

            IF p_byte_size <> v_session.expected_size_bytes THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:size_mismatch';
            END IF;
            IF p_detected_mime_type <> v_session.declared_mime_type THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:mime_mismatch';
            END IF;
            IF v_session.expected_sha256 IS NOT NULL
               AND p_object_sha256 <> v_session.expected_sha256
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:checksum_mismatch';
            END IF;
            IF p_storage_key <> v_session.storage_key
               OR p_original_name <> v_session.original_name
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:content_mismatch';
            END IF;
            IF v_session.purpose = 'product_image'
               AND p_detected_mime_type NOT IN ('image/jpeg', 'image/png')
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:mime_mismatch';
            END IF;

            SELECT h.asset_id, h.version_id, h.scan_job_id, h.attachment_id
            INTO v_asset, v_version, v_job, v_attachment
            FROM public.nomi_insert_upload_objects(
                v_session.purpose,
                v_session.owner_kind,
                v_session.owner_enterprise_id,
                v_session.application_id,
                v_session.step_code,
                v_session.attachment_category,
                p_account_id,
                v_session.provider_id,
                p_storage_key,
                p_object_sha256,
                p_byte_size,
                p_detected_mime_type,
                p_original_name
            ) h;

            UPDATE public.upload_session AS s
            SET consumed_at = now(),
                consumed_asset_id = v_asset,
                consumed_version_id = v_version,
                consumed_attachment_id = v_attachment,
                consumed_scan_job_id = v_job,
                consumed_object_sha256 = p_object_sha256,
                consumed_storage_key = p_storage_key,
                consumed_byte_size = p_byte_size,
                consumed_detected_mime_type = p_detected_mime_type
            WHERE s.id = v_session.id
              AND s.consumed_at IS NULL;

            asset_id := v_asset;
            version_id := v_version;
            scan_job_id := v_job;
            attachment_id := v_attachment;
            purpose := v_session.purpose;
            product_id := v_session.product_id;
            model_id := v_session.model_id;
            variant_id := v_session.variant_id;
            application_id := v_session.application_id;
            RETURN NEXT;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.nomi_complete_legacy_attachment_upload(
            p_raw_token text,
            p_account_id uuid,
            p_application_id uuid,
            p_provider_id text,
            p_storage_key text,
            p_object_sha256 text,
            p_byte_size bigint,
            p_detected_mime_type text,
            p_original_name text
        ) RETURNS TABLE (
            asset_id uuid, version_id uuid, scan_job_id uuid, attachment_id uuid
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_token_hash char(64);
            v_intent public.supplier_attachment_upload_intent%%ROWTYPE;
            v_application public.supplier_application%%ROWTYPE;
            v_existing record;
            v_job uuid;
            v_asset uuid;
            v_version uuid;
            v_attachment uuid;
        BEGIN
            IF p_raw_token IS NULL
               OR p_raw_token !~ '^[A-Za-z0-9_-]{20,200}$'
               OR p_object_sha256 IS NULL
               OR p_object_sha256 !~ '^[0-9a-f]{64}$'
               OR p_storage_key IS NULL OR p_storage_key = ''
               OR p_byte_size IS NULL OR p_byte_size <= 0
               OR p_detected_mime_type IS NULL
               OR p_original_name IS NULL OR p_original_name = ''
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:invalid_credential';
            END IF;
            v_token_hash := encode(sha256(convert_to(p_raw_token, 'UTF8')), 'hex');
            SELECT * INTO v_intent
            FROM public.supplier_attachment_upload_intent intent
            WHERE intent.token_sha256 = v_token_hash
              AND intent.application_id = p_application_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:invalid_credential';
            END IF;
            IF v_intent.created_by_account_id <> p_account_id THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:credential_other_account';
            END IF;
            IF v_intent.revoked_at IS NOT NULL THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:credential_revoked';
            END IF;
            IF v_intent.consumed_at IS NULL AND v_intent.expires_at <= now() THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:credential_expired';
            END IF;
            IF p_byte_size <> v_intent.expected_size_bytes THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:size_mismatch';
            END IF;
            IF p_detected_mime_type <> v_intent.declared_mime_type THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:mime_mismatch';
            END IF;
            IF v_intent.expected_sha256 IS NOT NULL
               AND p_object_sha256 <> v_intent.expected_sha256
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:checksum_mismatch';
            END IF;
            IF p_storage_key <> v_intent.storage_key
               OR p_original_name <> v_intent.original_filename
            THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:content_mismatch';
            END IF;

            SELECT * INTO v_application
            FROM public.supplier_application sa
            WHERE sa.id = p_application_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:application_not_found';
            END IF;
            IF v_application.enterprise_id IS NULL THEN
                IF v_application.applicant_account_id <> p_account_id THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:application_not_found';
                END IF;
            ELSIF NOT EXISTS (
                SELECT 1
                FROM public.enterprise_membership em
                JOIN public.enterprise e ON e.id = em.enterprise_id
                WHERE em.enterprise_id = v_application.enterprise_id
                  AND em.user_account_id = p_account_id
                  AND em.membership_status = 'active'
                  AND em.membership_role IN ('owner', 'admin', 'editor')
                  AND e.record_status = 'active'
            ) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:application_not_found';
            END IF;

            IF v_intent.consumed_at IS NOT NULL THEN
                IF v_intent.consumed_attachment_id IS NULL THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:credential_already_used';
                END IF;
                SELECT a.id, a.file_asset_id, a.file_asset_version_id
                INTO v_existing
                FROM public.supplier_application_attachment a
                WHERE a.id = v_intent.consumed_attachment_id
                  AND a.application_id = p_application_id
                  AND a.uploaded_by_account_id = p_account_id
                  AND a.file_name = v_intent.original_filename
                  AND a.detected_mime_type = p_detected_mime_type
                  AND a.file_size_bytes = p_byte_size
                  AND a.sha256 = p_object_sha256
                  AND a.deleted_at IS NULL;
                IF NOT FOUND THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:consumed_content_mismatch';
                END IF;
                SELECT j.id INTO v_job
                FROM public.supplier_attachment_scan_job j
                WHERE j.attachment_id = v_existing.id
                ORDER BY j.created_at DESC, j.id DESC
                LIMIT 1;
                asset_id := v_existing.file_asset_id;
                version_id := v_existing.file_asset_version_id;
                scan_job_id := v_job;
                attachment_id := v_existing.id;
                RETURN NEXT;
                RETURN;
            END IF;

            IF v_application.status NOT IN ('draft', 'supplement_required') THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001',
                    MESSAGE = 'nomi_upload:application_not_editable';
            END IF;

            SELECT h.asset_id, h.version_id, h.scan_job_id, h.attachment_id
            INTO v_asset, v_version, v_job, v_attachment
            FROM public.nomi_insert_upload_objects(
                'supplier_application_attachment',
                CASE WHEN v_application.enterprise_id IS NULL
                     THEN 'applicant' ELSE 'enterprise' END,
                v_application.enterprise_id,
                p_application_id,
                v_intent.step_code,
                'evidence',
                p_account_id,
                p_provider_id,
                p_storage_key,
                p_object_sha256,
                p_byte_size,
                p_detected_mime_type,
                p_original_name
            ) h;

            UPDATE public.supplier_attachment_upload_intent AS intent
            SET consumed_at = now(), consumed_attachment_id = v_attachment
            WHERE intent.id = v_intent.id
              AND intent.consumed_at IS NULL
              AND intent.revoked_at IS NULL;

            asset_id := v_asset;
            version_id := v_version;
            scan_job_id := v_job;
            attachment_id := v_attachment;
            RETURN NEXT;
        END;
        $$;
        """,
    )

    # ------------------------------------------------------------------
    # 7. Scanner verdict writer and job queue functions.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        CREATE OR REPLACE FUNCTION public.nomi_apply_scan_verdict(
            p_provider_id text,
            p_job_id uuid,
            p_attachment_id uuid,
            p_file_asset_version_id uuid,
            p_object_sha256 text,
            p_verdict text,
            p_failure_code text,
            p_event_id text,
            p_callback_timestamp bigint,
            p_callback_body_sha256 text
        ) RETURNS jsonb
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_job public.supplier_attachment_scan_job%%ROWTYPE;
            v_attachment record;
            v_existing record;
            v_updated uuid;
            v_job_status text;
            v_job_verdict text;
            v_attachment_status text;
            v_attachment_scan text;
            v_verified timestamptz;
            v_scan_status text;
            v_availability text;
        BEGIN
            IF p_verdict NOT IN ('clean', 'malicious', 'error') THEN
                RETURN jsonb_build_object('code', 'mismatch');
            END IF;
            IF p_event_id IS NULL OR p_event_id = '' OR p_callback_timestamp IS NULL
               OR p_callback_body_sha256 IS NULL
            THEN
                RETURN jsonb_build_object('code', 'event_conflict');
            END IF;

            SELECT j.id, j.callback_body_sha256, j.callback_timestamp
            INTO v_existing
            FROM public.supplier_attachment_scan_job j
            WHERE j.callback_event_id = p_event_id;
            IF FOUND THEN
                IF v_existing.id = p_job_id
                   AND v_existing.callback_body_sha256 = p_callback_body_sha256
                   AND v_existing.callback_timestamp = p_callback_timestamp
                THEN
                    RETURN jsonb_build_object('code', 'duplicate');
                END IF;
                RETURN jsonb_build_object('code', 'event_conflict');
            END IF;

            SELECT * INTO v_job
            FROM public.supplier_attachment_scan_job j
            WHERE j.id = p_job_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RETURN jsonb_build_object('code', 'not_found');
            END IF;
            IF v_job.provider_id IS DISTINCT FROM p_provider_id
               OR v_job.attachment_id IS DISTINCT FROM p_attachment_id
               OR v_job.file_asset_version_id IS DISTINCT FROM p_file_asset_version_id
               OR v_job.object_sha256 IS DISTINCT FROM p_object_sha256
            THEN
                RETURN jsonb_build_object('code', 'mismatch');
            END IF;
            IF v_job.status <> 'submitted'
               OR v_job.lease_expires_at IS NULL
               OR v_job.lease_expires_at <= now()
            THEN
                RETURN jsonb_build_object('code', 'not_awaiting');
            END IF;

            IF v_job.attachment_id IS NOT NULL THEN
                SELECT a.id, a.attachment_status, a.scan_status INTO v_attachment
                FROM public.supplier_application_attachment a
                WHERE a.id = v_job.attachment_id
                  AND a.file_asset_version_id = p_file_asset_version_id
                  AND a.sha256 = p_object_sha256
                  AND a.deleted_at IS NULL
                FOR UPDATE;
                IF NOT FOUND
                   OR v_attachment.attachment_status <> 'pending_validation'
                   OR v_attachment.scan_status <> 'pending'
                THEN
                    RETURN jsonb_build_object('code', 'attachment_not_awaiting');
                END IF;
            END IF;

            IF p_verdict = 'clean' THEN
                v_job_status := 'clean'; v_job_verdict := 'clean';
                v_attachment_status := 'available'; v_attachment_scan := 'clean';
                v_verified := now(); v_scan_status := 'clean'; v_availability := 'available';
            ELSIF p_verdict = 'malicious' THEN
                v_job_status := 'infected'; v_job_verdict := 'malicious';
                v_attachment_status := 'quarantined'; v_attachment_scan := 'infected';
                v_verified := NULL; v_scan_status := 'infected'; v_availability := 'quarantined';
            ELSE
                v_job_status := 'error'; v_job_verdict := 'error';
                v_attachment_status := 'pending_validation'; v_attachment_scan := 'error';
                v_verified := NULL; v_scan_status := 'error'; v_availability := 'unavailable';
            END IF;

            IF v_job.attachment_id IS NOT NULL THEN
                UPDATE public.supplier_application_attachment
                SET attachment_status = v_attachment_status,
                    scan_status = v_attachment_scan,
                    verified_at = v_verified
                WHERE id = v_job.attachment_id
                  AND file_asset_version_id = p_file_asset_version_id
                  AND sha256 = p_object_sha256
                RETURNING id INTO v_updated;
                IF v_updated IS NULL THEN
                    RETURN jsonb_build_object('code', 'attachment_state');
                END IF;
            END IF;

            UPDATE public.supplier_attachment_scan_job
            SET status = v_job_status,
                verdict = v_job_verdict,
                failure_code = p_failure_code,
                callback_event_id = p_event_id,
                callback_received_at = now(),
                callback_timestamp = p_callback_timestamp,
                callback_body_sha256 = p_callback_body_sha256,
                lease_expires_at = NULL,
                updated_at = now()
            WHERE id = p_job_id;

            INSERT INTO public.file_asset_version_scan_state
                (file_asset_version_id, scan_status, availability_status, provider_code,
                 verdict_at, verified_at, last_scan_job_id, updated_at)
            VALUES
                (p_file_asset_version_id, v_scan_status, v_availability, p_provider_id,
                 now(), v_verified, p_job_id, now())
            ON CONFLICT (file_asset_version_id) DO UPDATE
            SET scan_status = EXCLUDED.scan_status,
                availability_status = EXCLUDED.availability_status,
                provider_code = EXCLUDED.provider_code,
                verdict_at = EXCLUDED.verdict_at,
                verified_at = EXCLUDED.verified_at,
                last_scan_job_id = EXCLUDED.last_scan_job_id,
                updated_at = now();

            RETURN jsonb_build_object('code', 'ok', 'verdict', p_verdict);
        EXCEPTION
            WHEN unique_violation THEN
                RETURN jsonb_build_object('code', 'evidence_conflict');
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.nomi_enqueue_scan_job(
            p_attachment_id uuid,
            p_file_asset_version_id uuid,
            p_object_sha256 text,
            p_provider_id text,
            p_attempt_number integer
        ) RETURNS TABLE (
            id uuid, attachment_id uuid, file_asset_version_id uuid, object_sha256 text,
            provider_id text, status text, attempt_number integer, idempotency_key text,
            dispatch_attempts integer, lease_expires_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_provider text := btrim(COALESCE(p_provider_id, ''));
            v_key text;
        BEGIN
            IF v_provider = '' OR lower(v_provider) = 'unavailable' THEN
                RAISE EXCEPTION 'A configured scanner provider identity is required';
            END IF;
            IF p_attempt_number IS NULL OR p_attempt_number < 1 THEN
                RAISE EXCEPTION 'attempt_number must be positive';
            END IF;
            v_key := encode(sha256(convert_to(
                v_provider || ':' || p_attachment_id::text || ':'
                || p_file_asset_version_id::text || ':' || p_attempt_number::text,
                'UTF8')), 'hex');
            INSERT INTO public.supplier_attachment_scan_job
                (id, attachment_id, file_asset_version_id, object_sha256,
                 provider_id, status, attempt_number, idempotency_key)
            SELECT gen_random_uuid(), a.id, a.file_asset_version_id, a.sha256,
                   v_provider, 'queued', p_attempt_number, v_key
            FROM public.supplier_application_attachment a
            WHERE a.id = p_attachment_id
              AND a.file_asset_version_id = p_file_asset_version_id
              AND a.sha256 = p_object_sha256
              AND a.deleted_at IS NULL
              AND a.attachment_status = 'pending_validation'
              AND a.scan_status = 'pending'
            ON CONFLICT (idempotency_key) DO NOTHING;
            RETURN QUERY
            SELECT j.id, j.attachment_id, j.file_asset_version_id, j.object_sha256::text,
                   j.provider_id::text, j.status::text, j.attempt_number,
                   j.idempotency_key::text, j.dispatch_attempts, j.lease_expires_at
            FROM public.supplier_attachment_scan_job j
            WHERE j.idempotency_key = v_key;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.nomi_claim_scan_jobs(
            p_provider_id text,
            p_batch_size integer,
            p_lease_seconds integer,
            p_max_dispatch_attempts integer
        ) RETURNS TABLE (
            id uuid, attachment_id uuid, file_asset_version_id uuid, object_sha256 text,
            provider_id text, attempt_number integer, idempotency_key text,
            dispatch_attempts integer, lease_expires_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_provider text := btrim(COALESCE(p_provider_id, ''));
        BEGIN
            IF v_provider = '' OR lower(v_provider) = 'unavailable' THEN
                RETURN;
            END IF;
            UPDATE public.supplier_attachment_scan_job AS job
            SET status = 'error', verdict = 'error', lease_expires_at = NULL,
                last_dispatch_error = COALESCE(
                    job.last_dispatch_error, 'dispatch lease expired; retry limit reached'
                ),
                updated_at = now()
            WHERE job.provider_id = v_provider
              AND job.status = 'submitted'
              AND job.lease_expires_at <= now()
              AND job.dispatch_attempts >= p_max_dispatch_attempts;

            RETURN QUERY
            WITH claimable AS (
                SELECT j.id
                FROM public.supplier_attachment_scan_job j
                WHERE j.provider_id = v_provider
                  AND j.dispatch_attempts < p_max_dispatch_attempts
                  AND (
                      j.status = 'queued'
                      OR (j.status = 'submitted' AND j.lease_expires_at <= now())
                  )
                ORDER BY j.created_at, j.id
                FOR UPDATE SKIP LOCKED
                LIMIT p_batch_size
            )
            UPDATE public.supplier_attachment_scan_job AS job
            SET status = 'submitted',
                dispatch_attempts = job.dispatch_attempts + 1,
                lease_expires_at = now() + make_interval(secs => p_lease_seconds),
                last_dispatch_error = NULL,
                updated_at = now()
            FROM claimable
            WHERE job.id = claimable.id
            RETURNING job.id, job.attachment_id, job.file_asset_version_id,
                      job.object_sha256::text, job.provider_id::text, job.attempt_number,
                      job.idempotency_key::text, job.dispatch_attempts,
                      job.lease_expires_at;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.nomi_release_scan_job_dispatch_failure(
            p_job_id uuid,
            p_provider_id text,
            p_error_code text,
            p_max_dispatch_attempts integer
        ) RETURNS boolean
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_provider text := btrim(COALESCE(p_provider_id, ''));
            v_error text;
            v_id uuid;
        BEGIN
            IF v_provider = '' OR lower(v_provider) = 'unavailable' THEN
                RAISE EXCEPTION 'A configured scanner provider identity is required';
            END IF;
            v_error := left(regexp_replace(COALESCE(p_error_code, ''), '[^A-Za-z0-9._-]', '', 'g'), 80);
            IF v_error = '' THEN
                v_error := 'dispatch_failed';
            END IF;
            UPDATE public.supplier_attachment_scan_job AS job
            SET status = CASE
                    WHEN job.dispatch_attempts >= p_max_dispatch_attempts THEN 'error'
                    ELSE 'queued'
                END,
                verdict = CASE
                    WHEN job.dispatch_attempts >= p_max_dispatch_attempts THEN 'error'
                    ELSE NULL
                END,
                lease_expires_at = NULL,
                last_dispatch_error = v_error,
                updated_at = now()
            WHERE job.id = p_job_id
              AND job.provider_id = v_provider
              AND job.status = 'submitted'
            RETURNING job.id INTO v_id;
            RETURN v_id IS NOT NULL;
        END;
        $$;
        """,
    )

    # Function privileges: never PUBLIC; runtime gets the API-facing writers.
    _exec(
        bind,
        """
        REVOKE ALL ON FUNCTION public.nomi_guard_upload_session() FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_insert_upload_objects(text, text, uuid, uuid, text, text, uuid, text, text, text, bigint, text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_complete_legacy_attachment_upload(text, uuid, uuid, text, text, text, bigint, text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_apply_scan_verdict(text, uuid, uuid, uuid, text, text, text, text, bigint, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_enqueue_scan_job(uuid, uuid, text, text, integer) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_claim_scan_jobs(text, integer, integer, integer) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_release_scan_job_dispatch_failure(uuid, text, text, integer) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nomi_runtime') THEN
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_guard_upload_session() TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text) TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_complete_legacy_attachment_upload(text, uuid, uuid, text, text, text, bigint, text, text) TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_apply_scan_verdict(text, uuid, uuid, uuid, text, text, text, text, bigint, text) TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_enqueue_scan_job(uuid, uuid, text, text, integer) TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_claim_scan_jobs(text, integer, integer, integer) TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_release_scan_job_dispatch_failure(uuid, text, text, integer) TO nomi_runtime';
            END IF;
        END;
        $$;
        """,
    )


def downgrade() -> None:
    bind = op.get_bind()
    _exec(
        bind,
        """
        DO $$
        DECLARE
            v_version_only_jobs bigint;
        BEGIN
            SELECT count(*) INTO v_version_only_jobs
            FROM public.supplier_attachment_scan_job
            WHERE attachment_id IS NULL;
            IF v_version_only_jobs > 0 THEN
                RAISE EXCEPTION
                    'Cannot downgrade: %% version-only scan job(s) are bound to immutable file versions without a supplier attachment. Export or retire the enterprise uploads before downgrading.',
                    v_version_only_jobs;
            END IF;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.nomi_validate_product_image_asset()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM public.file_asset AS asset
                JOIN public.file_asset_version AS version
                  ON version.id = NEW.file_asset_version_id
                 AND version.file_asset_id = asset.id
                 AND version.storage_key = NEW.storage_key
                JOIN public.supplier_application_attachment AS attachment
                  ON attachment.file_asset_id = asset.id
                 AND attachment.file_asset_version_id = version.id
                JOIN public.supplier_application AS application
                  ON application.id = attachment.application_id
                WHERE asset.id = NEW.file_asset_id
                  AND asset.ownership_scope = 'enterprise_owned'
                  AND asset.archived_at IS NULL
                  AND application.enterprise_id = NEW.enterprise_id
                  AND attachment.detected_mime_type IN ('image/jpeg', 'image/png')
                  AND attachment.attachment_status = 'available'
                  AND attachment.scan_status = 'clean'
                  AND attachment.deleted_at IS NULL
            ) THEN
                RAISE EXCEPTION
                    'product image must reference a clean available attachment of the product enterprise';
            END IF;
            RETURN NEW;
        END;
        $$;
        """,
    )

    _exec(
        bind,
        """
        DROP TRIGGER IF EXISTS trg_guard_upload_session ON public.upload_session;
        DROP FUNCTION IF EXISTS public.nomi_guard_upload_session();
        DROP FUNCTION IF EXISTS public.nomi_complete_legacy_attachment_upload(text, uuid, uuid, text, text, text, bigint, text, text);
        DROP FUNCTION IF EXISTS public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text);
        DROP FUNCTION IF EXISTS public.nomi_insert_upload_objects(text, text, uuid, uuid, text, text, uuid, text, text, text, bigint, text, text);
        DROP FUNCTION IF EXISTS public.nomi_apply_scan_verdict(text, uuid, uuid, uuid, text, text, text, text, bigint, text);
        DROP FUNCTION IF EXISTS public.nomi_enqueue_scan_job(uuid, uuid, text, text, integer);
        DROP FUNCTION IF EXISTS public.nomi_claim_scan_jobs(text, integer, integer, integer);
        DROP FUNCTION IF EXISTS public.nomi_release_scan_job_dispatch_failure(uuid, text, text, integer);

        DROP TABLE IF EXISTS public.upload_session;
        DROP TABLE IF EXISTS public.file_asset_version_scan_state;

        DROP INDEX IF EXISTS public.uq_supplier_scan_job_version_only_attempt;
        DROP INDEX IF EXISTS public.uq_supplier_scan_job_active_version_provider;
        ALTER TABLE public.supplier_attachment_scan_job
            DROP CONSTRAINT IF EXISTS fk_scan_job_file_asset_version;
        ALTER TABLE public.supplier_attachment_scan_job
            ALTER COLUMN attachment_id SET NOT NULL;

        DROP INDEX IF EXISTS public.ix_file_asset_owner_enterprise;
        ALTER TABLE public.file_asset
            DROP COLUMN IF EXISTS owner_enterprise_id;
        ALTER TABLE public.file_asset_version
            DROP COLUMN IF EXISTS original_name,
            DROP COLUMN IF EXISTS detected_mime_type;
        """,
    )
