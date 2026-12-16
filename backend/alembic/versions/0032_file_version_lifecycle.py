"""Add file version replacement upload sessions for the enterprise file center.

Revision ID: 0032_file_version_lifecycle
Revises: 0031_enterprise_upload_lifecycle

An existing enterprise-owned ``file_asset`` can receive a new immutable
``file_asset_version`` through the same short-lived upload-session protocol:

- ``upload_session.target_file_asset_id`` binds purpose
  ``enterprise_file_version`` to one active asset of the session enterprise.
  The target is immutable after creation and is re-validated under a share
  lock when the session is created and under a row lock when it is consumed.
- ``nomi_guard_upload_session_target`` validates the canonical owner,
  ownership scope, archived state and restricted visibility for version
  sessions. It complements the existing intent guard without changing the
  legacy purposes.
- ``nomi_guard_upload_session_update`` (SECURITY INVOKER) replaces the 0031
  UPDATE immutability logic so legitimate completion through the SECURITY
  DEFINER function (current_user = owner, session_user = nomi_runtime) is
  accepted while direct runtime UPDATEs remain rejected. INSERT validation
  stays in ``nomi_guard_upload_session`` (SECURITY DEFINER) because it takes
  ``FOR SHARE`` locks on enterprise/membership rows the runtime role cannot
  lock.
- ``nomi_complete_upload_session`` keeps its signature and replay semantics.
  For ``enterprise_file_version`` it locks the target asset, allocates the next
  version number, inserts the immutable version, creates an optional
  version-only scan job and initializes the canonical pending/unavailable scan
  state instead of creating a new asset.
- Existing versions and their scan states are never modified or deleted.

``downgrade`` refuses to run when any ``enterprise_file_version`` upload
session exists, so version-replacement evidence is not silently discarded. It
otherwise restores the 0031 function, constraints and table shape.
"""

from alembic import op

revision = "0032_file_version_lifecycle"
down_revision = "0031_enterprise_upload_lifecycle"
branch_labels = None
depends_on = None


def _exec(bind, sql: str) -> None:
    bind.exec_driver_sql(sql)


def upgrade() -> None:
    bind = op.get_bind()

    # ------------------------------------------------------------------
    # 1. Target asset binding and purpose/target constraints.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        ALTER TABLE public.upload_session
            ADD COLUMN target_file_asset_id UUID
                REFERENCES public.file_asset(id) ON DELETE RESTRICT;

        CREATE INDEX ix_upload_session_target_file_asset
            ON public.upload_session (target_file_asset_id)
            WHERE target_file_asset_id IS NOT NULL;

        ALTER TABLE public.upload_session
            DROP CONSTRAINT ck_upload_session_purpose;
        ALTER TABLE public.upload_session
            ADD CONSTRAINT ck_upload_session_purpose CHECK (
                purpose IN (
                    'product_image',
                    'enterprise_file',
                    'enterprise_file_version',
                    'supplier_application_attachment'
                )
            );

        ALTER TABLE public.upload_session
            DROP CONSTRAINT ck_upload_session_target;
        ALTER TABLE public.upload_session
            ADD CONSTRAINT ck_upload_session_target CHECK (
                (purpose = 'product_image'
                 AND owner_kind = 'enterprise'
                 AND product_id IS NOT NULL
                 AND application_id IS NULL
                 AND step_code IS NULL
                 AND attachment_category IS NULL
                 AND target_file_asset_id IS NULL)
                OR (purpose = 'enterprise_file'
                    AND owner_kind = 'enterprise'
                    AND product_id IS NULL AND model_id IS NULL AND variant_id IS NULL
                    AND application_id IS NULL AND attachment_category IS NULL
                    AND target_file_asset_id IS NULL)
                OR (purpose = 'enterprise_file_version'
                    AND owner_kind = 'enterprise'
                    AND product_id IS NULL AND model_id IS NULL AND variant_id IS NULL
                    AND application_id IS NULL AND attachment_category IS NULL
                    AND step_code IS NULL
                    AND target_file_asset_id IS NOT NULL)
                OR (purpose = 'supplier_application_attachment'
                    AND product_id IS NULL AND model_id IS NULL AND variant_id IS NULL
                    AND application_id IS NOT NULL
                    AND step_code IS NOT NULL
                    AND attachment_category IS NOT NULL
                    AND target_file_asset_id IS NULL)
            );
        """,
    )

    # ------------------------------------------------------------------
    # 2. Upload-session guards.
    # ------------------------------------------------------------------
    #
    # The 0031 guard combined INSERT validation and UPDATE immutability, but
    # compared session_user with the table owner. API completion runs through
    # a SECURITY DEFINER function as nomi_runtime, so session_user is the
    # runtime role while the table owner is the migration role: the 0031
    # UPDATE branch rejected every legitimate completion. Split the guards:
    # - INSERT validation stays SECURITY DEFINER because it takes FOR SHARE
    #   locks on enterprise/membership rows the runtime role cannot lock;
    # - UPDATE rules move to a SECURITY INVOKER trigger that checks
    #   current_user. Completion runs as the function owner (matching the
    #   table owner), while direct runtime UPDATEs see current_user=runtime
    #   and are rejected before any state can change.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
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
        BEGIN
            IF TG_OP = 'UPDATE' THEN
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

        CREATE OR REPLACE FUNCTION public.nomi_guard_upload_session_update()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_table_owner text;
        BEGIN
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
               OR NEW.target_file_asset_id IS DISTINCT FROM OLD.target_file_asset_id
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
                IF current_user <> v_table_owner THEN
                    RAISE EXCEPTION 'upload session intent is immutable after creation';
                END IF;
            END IF;
            IF NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
                IF current_user <> v_table_owner
                   AND (OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL)
                THEN
                    RAISE EXCEPTION 'upload session revocation is one-way';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_guard_upload_session_update
            BEFORE UPDATE ON public.upload_session
            FOR EACH ROW EXECUTE FUNCTION public.nomi_guard_upload_session_update();
        """,
    )

    # ------------------------------------------------------------------
    # 2b. Version-target guard (immutability + INSERT validation).
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
        CREATE OR REPLACE FUNCTION public.nomi_guard_upload_session_target()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_asset public.file_asset%%ROWTYPE;
            v_role text;
            v_table_owner text;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                SELECT pg_catalog.pg_get_userbyid(c.relowner) INTO v_table_owner
                FROM pg_catalog.pg_class c
                WHERE c.oid = 'public.upload_session'::regclass;
                IF NEW.target_file_asset_id IS DISTINCT FROM OLD.target_file_asset_id
                   AND session_user <> v_table_owner
                THEN
                    RAISE EXCEPTION 'upload session target file is immutable after creation';
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.purpose = 'enterprise_file_version' THEN
                IF NEW.owner_kind <> 'enterprise'
                   OR NEW.target_file_asset_id IS NULL
                THEN
                    RAISE EXCEPTION
                        'version upload session requires an enterprise file target';
                END IF;
                SELECT * INTO v_asset
                FROM public.file_asset fa
                WHERE fa.id = NEW.target_file_asset_id
                FOR SHARE;
                IF NOT FOUND
                   OR v_asset.owner_enterprise_id IS DISTINCT FROM NEW.owner_enterprise_id
                   OR v_asset.ownership_scope <> 'enterprise_owned'
                   OR v_asset.archived_at IS NOT NULL
                THEN
                    RAISE EXCEPTION
                        'version upload session target must be an active enterprise-owned file of the session enterprise';
                END IF;
                IF v_asset.visibility = 'restricted' THEN
                    SELECT m.membership_role INTO v_role
                    FROM public.enterprise_membership m
                    WHERE m.id = NEW.created_by_membership_id
                      AND m.user_account_id = NEW.created_by_account_id
                      AND m.enterprise_id = NEW.owner_enterprise_id
                      AND m.membership_status = 'active'
                    FOR SHARE;
                    IF NOT FOUND OR v_role NOT IN ('owner', 'admin') THEN
                        RAISE EXCEPTION
                            'restricted file versions require owner or admin membership';
                    END IF;
                END IF;
            ELSIF NEW.target_file_asset_id IS NOT NULL THEN
                RAISE EXCEPTION
                    'file target is only valid for version upload sessions';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_guard_upload_session_target
            BEFORE INSERT OR UPDATE ON public.upload_session
            FOR EACH ROW EXECUTE FUNCTION public.nomi_guard_upload_session_target();
        """,
    )

    # ------------------------------------------------------------------
    # 3. Completion function: same signature, version-replacement branch.
    # ------------------------------------------------------------------
    _exec(
        bind,
        """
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
            v_target_file public.file_asset%%ROWTYPE;
            v_token_hash char(64);
            v_enterprise_status text;
            v_membership record;
            v_asset uuid;
            v_version uuid;
            v_job uuid;
            v_attachment uuid;
            v_version_no integer;
            v_provider text;
            v_scan_key text;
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

            IF v_session.purpose = 'enterprise_file_version' THEN
                IF v_session.target_file_asset_id IS NULL THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:file_not_found';
                END IF;
                SELECT * INTO v_target_file
                FROM public.file_asset fa
                WHERE fa.id = v_session.target_file_asset_id
                FOR UPDATE;
                IF NOT FOUND
                   OR v_target_file.owner_enterprise_id IS DISTINCT FROM v_session.owner_enterprise_id
                   OR v_target_file.ownership_scope <> 'enterprise_owned'
                   OR v_target_file.archived_at IS NOT NULL
                THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:file_not_found';
                END IF;
                IF v_target_file.visibility = 'restricted'
                   AND v_membership.membership_role NOT IN ('owner', 'admin')
                THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001',
                        MESSAGE = 'nomi_upload:restricted_file_writer_required';
                END IF;

                v_asset := v_target_file.id;
                SELECT COALESCE(MAX(v.version_no), 0) + 1 INTO v_version_no
                FROM public.file_asset_version v
                WHERE v.file_asset_id = v_asset;
                v_version := gen_random_uuid();
                INSERT INTO public.file_asset_version
                    (id, file_asset_id, version_no, storage_key, sha256, byte_size,
                     original_name, detected_mime_type)
                VALUES
                    (v_version, v_asset, v_version_no, p_storage_key, p_object_sha256,
                     p_byte_size, p_original_name, p_detected_mime_type);

                v_provider := btrim(COALESCE(v_session.provider_id, ''));
                IF v_provider <> '' AND lower(v_provider) <> 'unavailable' THEN
                    v_job := gen_random_uuid();
                    v_scan_key := encode(sha256(convert_to(
                        v_provider || ':' || v_version::text || ':'
                        || v_version::text || ':1', 'UTF8')), 'hex');
                    INSERT INTO public.supplier_attachment_scan_job
                        (id, attachment_id, file_asset_version_id, object_sha256,
                         provider_id, status, attempt_number, idempotency_key)
                    VALUES
                        (v_job, NULL, v_version, p_object_sha256, v_provider,
                         'queued', 1, v_scan_key);
                END IF;
                INSERT INTO public.file_asset_version_scan_state
                    (file_asset_version_id, scan_status, availability_status,
                     provider_code, last_scan_job_id)
                VALUES
                    (v_version, 'pending', 'unavailable',
                     NULLIF(v_provider, ''), v_job);
                v_attachment := NULL;
            ELSE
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
            END IF;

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
        """,
    )

    _exec(
        bind,
        """
        REVOKE ALL ON FUNCTION public.nomi_guard_upload_session_target() FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_guard_upload_session_update() FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nomi_runtime') THEN
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_guard_upload_session_target() TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_guard_upload_session_update() TO nomi_runtime';
                EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text) TO nomi_runtime';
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
            v_version_sessions bigint;
        BEGIN
            IF to_regclass('public.upload_session') IS NOT NULL THEN
                SELECT count(*) INTO v_version_sessions
                FROM public.upload_session
                WHERE purpose = 'enterprise_file_version';
                IF v_version_sessions > 0 THEN
                    RAISE EXCEPTION
                        'Cannot downgrade: %% file-version upload session(s) exist. Export or retire version-replacement evidence before downgrading.',
                        v_version_sessions;
                END IF;
            END IF;
        END;
        $$;

        DROP TRIGGER IF EXISTS trg_guard_upload_session_update ON public.upload_session;
        DROP FUNCTION IF EXISTS public.nomi_guard_upload_session_update();
        DROP TRIGGER IF EXISTS trg_guard_upload_session_target ON public.upload_session;
        DROP FUNCTION IF EXISTS public.nomi_guard_upload_session_target();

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

        ALTER TABLE public.upload_session
            DROP CONSTRAINT IF EXISTS ck_upload_session_target;
        ALTER TABLE public.upload_session
            DROP CONSTRAINT IF EXISTS ck_upload_session_purpose;
        DROP INDEX IF EXISTS public.ix_upload_session_target_file_asset;
        ALTER TABLE public.upload_session
            DROP COLUMN IF EXISTS target_file_asset_id;

        ALTER TABLE public.upload_session
            ADD CONSTRAINT ck_upload_session_purpose CHECK (
                purpose IN ('product_image', 'enterprise_file', 'supplier_application_attachment')
            );
        ALTER TABLE public.upload_session
            ADD CONSTRAINT ck_upload_session_target CHECK (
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
            );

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
        """,
    )
