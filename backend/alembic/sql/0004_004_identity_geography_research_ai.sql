-- Alembic bootstrap copy of docs/database/004_identity_geography_research_ai.sql
-- Canonical initial schema payload; changes after baseline belong in Alembic revisions.
-- Nomi remaining foundation domains: identity membership, geography, research isolation, AI inference.
-- PostgreSQL 16 | DESIGN MIGRATION ONLY; NOT EXECUTED.
-- Requires 001, 002, and 003 design migrations. IAM provider integration must be mapped before production.
BEGIN;

-- Platform account identity is separate from enterprise membership.
-- subject_id is the immutable subject from the configured identity provider; never store raw passwords here.
CREATE TABLE IF NOT EXISTS user_account (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 identity_provider VARCHAR(80) NOT NULL,
 subject_id VARCHAR(255) NOT NULL,
 email VARCHAR(320), phone_e164 VARCHAR(32),
 display_name VARCHAR(160),
 account_status VARCHAR(20) NOT NULL DEFAULT 'active'
 CHECK(account_status IN ('pending','active','locked','disabled','closed')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(identity_provider,subject_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_user_account_email_lower
 ON user_account(lower(email)) WHERE email IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_user_account_status ON user_account(account_status);

CREATE TABLE IF NOT EXISTS enterprise_membership (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_account_id UUID NOT NULL REFERENCES user_account(id) ON DELETE RESTRICT,
 enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
 membership_role VARCHAR(24) NOT NULL CHECK(membership_role IN ('owner','admin','editor','viewer')),
 membership_status VARCHAR(20) NOT NULL DEFAULT 'invited'
 CHECK(membership_status IN ('invited','active','suspended','revoked')),
 invited_by UUID REFERENCES user_account(id) ON DELETE RESTRICT,
 joined_at TIMESTAMPTZ, ended_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(ended_at IS NULL OR joined_at IS NULL OR ended_at>=joined_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_enterprise_membership_active
 ON enterprise_membership(user_account_id,enterprise_id) WHERE membership_status='active';
CREATE INDEX IF NOT EXISTS ix_enterprise_membership_enterprise
 ON enterprise_membership(enterprise_id,membership_status,membership_role);

-- Claim tables now reference canonical user_account records.
ALTER TABLE supplier_application
 ADD CONSTRAINT fk_supplier_application_applicant
 FOREIGN KEY(applicant_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE supplier_application_revision
 ADD CONSTRAINT fk_supplier_application_revision_submitter
 FOREIGN KEY(submitted_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE supplier_application_review_event
 ADD CONSTRAINT fk_supplier_application_reviewer
 FOREIGN KEY(reviewer_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE supplier_application_attachment
 ADD CONSTRAINT fk_supplier_application_attachment_uploader
 FOREIGN KEY(uploaded_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE supplier_admission
 ADD CONSTRAINT fk_supplier_admission_approver
 FOREIGN KEY(approved_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE enterprise_claim_request
 ADD CONSTRAINT fk_claim_request_applicant
 FOREIGN KEY(applicant_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE factory_claim_revision
 ADD CONSTRAINT fk_claim_revision_submitter
 FOREIGN KEY(submitted_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE factory_claim_review_event
 ADD CONSTRAINT fk_claim_review_reviewer
 FOREIGN KEY(reviewer_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE claim_attachment
 ADD CONSTRAINT fk_claim_attachment_uploader
 FOREIGN KEY(uploaded_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE file_asset
 ADD CONSTRAINT fk_file_asset_uploader
 FOREIGN KEY(uploaded_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE data_sharing_consent
 ADD CONSTRAINT fk_data_consent_grantor
 FOREIGN KEY(granted_by_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;
ALTER TABLE platform_audit_event
 ADD CONSTRAINT fk_platform_audit_actor
 FOREIGN KEY(actor_account_id) REFERENCES user_account(id) ON DELETE RESTRICT;

-- International geographic dictionary. Names are versioned by source; never infer country from free-text alone.
CREATE TABLE IF NOT EXISTS geo_country (
 country_code CHAR(2) PRIMARY KEY,
 country_name_en VARCHAR(120) NOT NULL,
 country_name_local VARCHAR(160),
 is_active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS geo_admin_area (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 country_code CHAR(2) NOT NULL REFERENCES geo_country(country_code) ON DELETE RESTRICT,
 parent_id UUID REFERENCES geo_admin_area(id) ON DELETE RESTRICT,
 admin_level SMALLINT NOT NULL CHECK(admin_level BETWEEN 1 AND 5),
 area_code VARCHAR(80), name_en VARCHAR(160) NOT NULL, name_local VARCHAR(200),
 source_name VARCHAR(120), source_version VARCHAR(80), is_active BOOLEAN NOT NULL DEFAULT TRUE,
 UNIQUE(country_code,source_name,source_version,area_code)
);
CREATE INDEX IF NOT EXISTS ix_geo_admin_area_parent ON geo_admin_area(country_code,parent_id);
CREATE INDEX IF NOT EXISTS ix_geo_admin_area_name ON geo_admin_area(country_code,lower(name_en));

CREATE TABLE IF NOT EXISTS industry_scheme (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), scheme_code VARCHAR(60) NOT NULL UNIQUE,
 scheme_name VARCHAR(160) NOT NULL, scheme_version VARCHAR(80), country_code CHAR(2) REFERENCES geo_country(country_code) ON DELETE RESTRICT,
 is_active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS industry_category (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 scheme_id UUID NOT NULL REFERENCES industry_scheme(id) ON DELETE RESTRICT,
 parent_id UUID REFERENCES industry_category(id) ON DELETE RESTRICT,
 category_code VARCHAR(100) NOT NULL, name_en VARCHAR(200) NOT NULL, name_local VARCHAR(240),
 depth SMALLINT NOT NULL DEFAULT 1 CHECK(depth BETWEEN 1 AND 12),
 is_active BOOLEAN NOT NULL DEFAULT TRUE,
 UNIQUE(scheme_id,category_code)
);
CREATE INDEX IF NOT EXISTS ix_industry_category_parent ON industry_category(scheme_id,parent_id);
CREATE TABLE IF NOT EXISTS industrial_cluster (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 country_code CHAR(2) NOT NULL REFERENCES geo_country(country_code) ON DELETE RESTRICT,
 cluster_code VARCHAR(100) NOT NULL UNIQUE,
 cluster_name VARCHAR(200) NOT NULL, description TEXT,
 cluster_level VARCHAR(24) NOT NULL DEFAULT 'local'
 CHECK(cluster_level IN ('city','regional','national','cross_border')),
 source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 is_active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS industrial_cluster_area (
 cluster_id UUID NOT NULL REFERENCES industrial_cluster(id) ON DELETE RESTRICT,
 admin_area_id UUID NOT NULL REFERENCES geo_admin_area(id) ON DELETE RESTRICT,
 match_type VARCHAR(20) NOT NULL DEFAULT 'candidate'
 CHECK(match_type IN ('candidate','confirmed','historical')),
 PRIMARY KEY(cluster_id,admin_area_id)
);
CREATE TABLE IF NOT EXISTS factory_cluster_affiliation (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 cluster_id UUID NOT NULL REFERENCES industrial_cluster(id) ON DELETE RESTRICT,
 affiliation_status VARCHAR(20) NOT NULL DEFAULT 'candidate'
 CHECK(affiliation_status IN ('candidate','enterprise_confirmed','operator_verified','rejected')),
 confirmed_by UUID REFERENCES user_account(id) ON DELETE RESTRICT,
 confirmed_at TIMESTAMPTZ, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 UNIQUE(factory_profile_id,cluster_id)
);
CREATE INDEX IF NOT EXISTS ix_factory_cluster_affiliation ON factory_cluster_affiliation(cluster_id,affiliation_status);

-- Company-operated private research is never an enterprise knowledge asset.
CREATE TABLE IF NOT EXISTS operator_research_note (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID REFERENCES factory_profile(id) ON DELETE RESTRICT,
 enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 note_type VARCHAR(32) NOT NULL,
 content TEXT NOT NULL,
 visibility VARCHAR(24) NOT NULL DEFAULT 'operator_private'
 CHECK(visibility='operator_private'),
 created_by UUID NOT NULL REFERENCES user_account(id) ON DELETE RESTRICT,
 updated_by UUID NOT NULL REFERENCES user_account(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(num_nonnulls(factory_profile_id,enterprise_id)=1)
);
CREATE INDEX IF NOT EXISTS ix_operator_research_factory ON operator_research_note(factory_profile_id,updated_at DESC);
CREATE INDEX IF NOT EXISTS ix_operator_research_enterprise ON operator_research_note(enterprise_id,updated_at DESC);

-- Claims preserve the original declaration independently from its verification.
CREATE TABLE IF NOT EXISTS capability_claim (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 factory_profile_id UUID REFERENCES factory_profile(id) ON DELETE RESTRICT,
 product_id UUID REFERENCES product(id) ON DELETE RESTRICT,
 claim_code VARCHAR(100) NOT NULL, claim_value JSONB NOT NULL,
 unit VARCHAR(40), declaration_source VARCHAR(24) NOT NULL
 CHECK(declaration_source IN ('enterprise_submitted','operator_collected','third_party','ai_inferred')),
 verification_status VARCHAR(20) NOT NULL DEFAULT 'unverified'
 CHECK(verification_status IN ('unverified','pending','verified','rejected','expired')),
 valid_from DATE, valid_until DATE,
 created_by UUID REFERENCES user_account(id) ON DELETE RESTRICT,
 source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(num_nonnulls(enterprise_id,factory_profile_id,product_id)=1),
 CHECK(valid_until IS NULL OR valid_from IS NULL OR valid_until>=valid_from)
);
CREATE INDEX IF NOT EXISTS ix_capability_claim_factory ON capability_claim(factory_profile_id,verification_status);
CREATE INDEX IF NOT EXISTS ix_capability_claim_code ON capability_claim(claim_code);

CREATE TABLE IF NOT EXISTS capability_claim_evidence (
 claim_id UUID NOT NULL REFERENCES capability_claim(id) ON DELETE RESTRICT,
 evidence_id UUID NOT NULL REFERENCES evidence_record(id) ON DELETE RESTRICT,
 relation_type VARCHAR(24) NOT NULL DEFAULT 'supports'
 CHECK(relation_type IN ('supports','contradicts','context')),
 assessment_note TEXT,
 PRIMARY KEY(claim_id,evidence_id)
);
CREATE TABLE IF NOT EXISTS capability_claim_verification_event (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 claim_id UUID NOT NULL REFERENCES capability_claim(id) ON DELETE RESTRICT,
 reviewer_account_id UUID NOT NULL REFERENCES user_account(id) ON DELETE RESTRICT,
 verification_method VARCHAR(32) NOT NULL,
 result VARCHAR(20) NOT NULL CHECK(result IN ('verified','not_verified','inconclusive','expired')),
 notes TEXT, verified_at TIMESTAMPTZ NOT NULL DEFAULT now(), valid_until DATE
);
CREATE INDEX IF NOT EXISTS ix_claim_verification_history ON capability_claim_verification_event(claim_id,verified_at DESC);

-- AI output is a proposal, never a verified fact until a human or trusted process confirms it.
CREATE TABLE IF NOT EXISTS ai_capability_inference (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 inference_type VARCHAR(40) NOT NULL,
 inferred_value JSONB NOT NULL,
 model_provider VARCHAR(80) NOT NULL, model_name VARCHAR(160) NOT NULL, model_version VARCHAR(120),
 prompt_version VARCHAR(120), input_snapshot JSONB NOT NULL,
 confidence NUMERIC(5,4) CHECK(confidence IS NULL OR confidence BETWEEN 0 AND 1),
 status VARCHAR(20) NOT NULL DEFAULT 'proposed'
 CHECK(status IN ('proposed','accepted','rejected','superseded')),
 reviewed_by UUID REFERENCES user_account(id) ON DELETE RESTRICT,
 reviewed_at TIMESTAMPTZ, review_note TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ai_inference_factory ON ai_capability_inference(factory_profile_id,status,created_at DESC);

-- Extraction is bound to an immutable file version and remains unconfirmed until explicitly accepted.
CREATE TABLE IF NOT EXISTS document_extraction (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 file_asset_version_id UUID NOT NULL REFERENCES file_asset_version(id) ON DELETE RESTRICT,
 extractor_provider VARCHAR(80) NOT NULL, extractor_version VARCHAR(120) NOT NULL,
 status VARCHAR(20) NOT NULL DEFAULT 'queued'
 CHECK(status IN ('queued','running','succeeded','failed','cancelled')),
 result_json JSONB, error_code VARCHAR(80), created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 confirmed_by UUID REFERENCES user_account(id) ON DELETE RESTRICT, confirmed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_document_extraction_version ON document_extraction(file_asset_version_id,created_at DESC);

COMMIT;
