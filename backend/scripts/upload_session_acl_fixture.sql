-- CI/probe fixture: the real PR #8 revision-5 upload_session definition.
--
-- PR #6 does not contain the upload-lifecycle migration yet. This file exists
-- only so the runtime ACL gate can be exercised against the exact table shape
-- that PR #8 will ship, instead of a hand-written marker table. The block
-- below is copied verbatim from
-- docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql (C.1) in PR #8
-- at commit d94573335ef9ca946016a63237f92c6f81f312c5. CI verifies that the
-- CREATE TABLE block below is identical (whitespace/comment-normalized) to C.1
-- at that commit and to C.1 at the current PR #8 branch tip, so this fixture
-- cannot silently drift from the design it claims to exercise. When the real
-- migration lands in this branch, delete this fixture and point the CI step at
-- the migration instead.
--
-- SOURCE_SHA: d94573335ef9ca946016a63237f92c6f81f312c5
--
-- Do not run this file in production.

-- CI-only prerequisite: the database-schema job stops at bootstrap SQL
-- 0001-0005, before Alembic 0006 creates supplier_attachment_scan_job, but
-- C.1 references it. compose-ci runs the real migration, so this statement is
-- a no-op there and the FK targets the real table.
CREATE TABLE IF NOT EXISTS supplier_attachment_scan_job (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid()
);

-- C.1 shared upload session (product images and supplier application evidence).
-- One table serves both purposes; purpose, owner and target are immutable.
-- Enterprise uploads carry owner_enterprise_id and the creator's writer
-- membership. Applicant-owned uploads (new_supplier applications without an
-- enterprise) carry no enterprise and no membership; the applicant account is
-- the owner. created_by_account_id is the uploader and must equal the account
-- that presents the token at completion. The composite product FK proves
-- product ownership; model/variant FKs prove the hierarchy. For application
-- attachments the target is the application + step, validated by E.3a.
CREATE TABLE upload_session (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_kind VARCHAR(16) NOT NULL,
    owner_enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
    purpose VARCHAR(48) NOT NULL,
    product_id UUID,
    model_id UUID,
    variant_id UUID,
    application_id UUID REFERENCES supplier_application(id) ON DELETE RESTRICT,
    step_code VARCHAR(32),
    attachment_category VARCHAR(32),
    token_hash CHAR(64) NOT NULL UNIQUE,
    provider_id VARCHAR(120) NOT NULL,
    asset_id UUID REFERENCES file_asset(id) ON DELETE RESTRICT,
    storage_key VARCHAR(512) NOT NULL,
    object_sha256 CHAR(64) NOT NULL,
    byte_size BIGINT NOT NULL,
    detected_mime_type VARCHAR(160) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    created_by_account_id UUID NOT NULL,
    created_by_membership_id UUID REFERENCES enterprise_membership(id) ON DELETE RESTRICT,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    consumed_at TIMESTAMPTZ,
    consumed_asset_id UUID REFERENCES file_asset(id) ON DELETE RESTRICT,
    consumed_version_id UUID REFERENCES file_asset_version(id) ON DELETE RESTRICT,
    consumed_attachment_id UUID REFERENCES supplier_application_attachment(id) ON DELETE RESTRICT,
    consumed_scan_job_id UUID REFERENCES supplier_attachment_scan_job(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_upload_session_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_upload_session_digest CHECK (object_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_upload_session_size CHECK (byte_size > 0),
    CONSTRAINT ck_upload_session_mime CHECK (detected_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    CONSTRAINT ck_upload_session_owner CHECK (
        (owner_kind = 'enterprise'
         AND owner_enterprise_id IS NOT NULL
         AND created_by_membership_id IS NOT NULL)
        OR (owner_kind = 'applicant'
            AND owner_enterprise_id IS NULL
            AND created_by_membership_id IS NULL)
    ),
    CONSTRAINT ck_upload_session_purpose CHECK (
        purpose IN ('product_image', 'supplier_application_attachment')
    ),
    CONSTRAINT ck_upload_session_target CHECK (
        (purpose = 'product_image'
         AND owner_kind = 'enterprise'
         AND product_id IS NOT NULL
         AND application_id IS NULL
         AND step_code IS NULL
         AND attachment_category IS NULL)
        OR (purpose = 'supplier_application_attachment'
            AND product_id IS NULL
            AND model_id IS NULL
            AND variant_id IS NULL
            AND application_id IS NOT NULL
            AND step_code IS NOT NULL
            AND attachment_category IS NOT NULL)
    ),
    CONSTRAINT ck_upload_session_image_mime CHECK (
        purpose <> 'product_image'
        OR detected_mime_type IN ('image/jpeg', 'image/png')
    ),
    CONSTRAINT ck_upload_session_attachment_mime CHECK (
        purpose <> 'supplier_application_attachment'
        OR detected_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')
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
        (consumed_at IS NULL AND consumed_asset_id IS NULL
         AND consumed_version_id IS NULL AND consumed_attachment_id IS NULL
         AND consumed_scan_job_id IS NULL)
        OR (consumed_at IS NOT NULL AND consumed_asset_id IS NOT NULL
            AND consumed_version_id IS NOT NULL AND consumed_scan_job_id IS NOT NULL
            AND ((purpose = 'product_image' AND consumed_attachment_id IS NULL)
                 OR (purpose = 'supplier_application_attachment'
                     AND consumed_attachment_id IS NOT NULL)))
    ),
    CONSTRAINT fk_upload_session_product_enterprise
        FOREIGN KEY (product_id, owner_enterprise_id)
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
    ON upload_session (owner_enterprise_id, created_at DESC);

CREATE INDEX ix_upload_session_application
    ON upload_session (application_id, created_at DESC)
    WHERE application_id IS NOT NULL;
