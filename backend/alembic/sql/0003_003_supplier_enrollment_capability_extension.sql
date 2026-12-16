-- Alembic bootstrap copy of docs/database/003_supplier_enrollment_capability_extension.sql
-- Canonical initial schema payload; changes after baseline belong in Alembic revisions.
-- Nomi supplier enrollment and capability extension
-- PostgreSQL 16 | DESIGN MIGRATION ONLY; NOT EXECUTED.
-- Requires 001_enterprise_factory_base.sql and 002_product_catalog.sql.
-- Additive only: does not alter or drop the existing 37 tables.
BEGIN;

CREATE TABLE IF NOT EXISTS supplier_application (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 applicant_account_id UUID NOT NULL,
 application_kind VARCHAR(24) NOT NULL CHECK (application_kind IN ('new_supplier','existing_factory')),
 enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 target_factory_profile_id UUID REFERENCES factory_profile(id) ON DELETE RESTRICT,
 status VARCHAR(24) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','submitted','under_review','supplement_required','approved','rejected','withdrawn','closed')),
 current_revision_no INTEGER NOT NULL DEFAULT 0 CHECK (current_revision_no >= 0),
 submitted_at TIMESTAMPTZ, decided_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK (application_kind='new_supplier' OR target_factory_profile_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_supplier_application_applicant ON supplier_application(applicant_account_id,status,updated_at DESC);
CREATE INDEX IF NOT EXISTS ix_supplier_application_review ON supplier_application(status,submitted_at);
CREATE INDEX IF NOT EXISTS ix_supplier_application_target_factory ON supplier_application(target_factory_profile_id,status) WHERE target_factory_profile_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS supplier_application_revision (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 application_id UUID NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
 revision_no INTEGER NOT NULL CHECK (revision_no > 0),
 payload JSONB NOT NULL,
 submitted_by_account_id UUID NOT NULL,
 submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 content_sha256 CHAR(64),
 UNIQUE(application_id,revision_no)
);
CREATE TABLE IF NOT EXISTS supplier_application_step (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 application_id UUID NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
 step_code VARCHAR(32) NOT NULL CHECK (step_code IN ('enterprise','factory','products','equipment_capacity','quality_qualification','site_media','submit')),
 step_status VARCHAR(20) NOT NULL DEFAULT 'empty' CHECK (step_status IN ('empty','in_progress','complete','needs_update')),
 draft_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(application_id,step_code)
);
CREATE TABLE IF NOT EXISTS supplier_application_review_event (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 application_id UUID NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
 revision_id UUID NOT NULL REFERENCES supplier_application_revision(id) ON DELETE RESTRICT,
 reviewer_account_id UUID NOT NULL,
 action VARCHAR(32) NOT NULL CHECK (action IN ('start_review','request_supplement','approve','reject','withdraw','reopen')),
 comment TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_supplier_review_application ON supplier_application_review_event(application_id,created_at DESC);
CREATE TABLE IF NOT EXISTS supplier_application_attachment (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 application_id UUID NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
 revision_id UUID REFERENCES supplier_application_revision(id) ON DELETE RESTRICT,
 step_code VARCHAR(32) NOT NULL,
 storage_key TEXT NOT NULL,
 file_name VARCHAR(255), mime_type VARCHAR(160), file_size_bytes BIGINT CHECK(file_size_bytes IS NULL OR file_size_bytes>=0),
 uploaded_by_account_id UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_supplier_application_attachment ON supplier_application_attachment(application_id,revision_id);

CREATE TABLE IF NOT EXISTS supplier_admission (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
 factory_profile_id UUID REFERENCES factory_profile(id) ON DELETE RESTRICT,
 application_id UUID NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
 admission_status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK(admission_status IN ('active','suspended','expired','revoked')),
 valid_from DATE NOT NULL DEFAULT CURRENT_DATE, valid_until DATE,
 approved_at TIMESTAMPTZ NOT NULL DEFAULT now(), approved_by_account_id UUID NOT NULL,
 CHECK(valid_until IS NULL OR valid_until>=valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_admission_enterprise_factory
 ON supplier_admission(enterprise_id,factory_profile_id) WHERE factory_profile_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_admission_enterprise_only
 ON supplier_admission(enterprise_id) WHERE factory_profile_id IS NULL;
CREATE INDEX IF NOT EXISTS ix_supplier_admission_search ON supplier_admission(admission_status,valid_until);

-- Claim is intentionally separate from supplier enrollment and from enterprise knowledge files.
CREATE TABLE IF NOT EXISTS enterprise_claim_request (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 applicant_account_id UUID NOT NULL,
 enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 requested_relation_type VARCHAR(32) NOT NULL CHECK(requested_relation_type IN ('owner','operator','authorized_manager','partner','other')),
 status VARCHAR(24) NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','submitted','under_review','supplement_required','approved','rejected','withdrawn','revoked')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), submitted_at TIMESTAMPTZ, decided_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_claim_request_factory ON enterprise_claim_request(factory_profile_id,status);
CREATE TABLE IF NOT EXISTS factory_claim_revision (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 claim_request_id UUID NOT NULL REFERENCES enterprise_claim_request(id) ON DELETE RESTRICT,
 revision_no INTEGER NOT NULL CHECK(revision_no>0), payload JSONB NOT NULL,
 submitted_by_account_id UUID NOT NULL,
 submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE(claim_request_id,revision_no)
);
CREATE TABLE IF NOT EXISTS claim_attachment (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 claim_request_id UUID NOT NULL REFERENCES enterprise_claim_request(id) ON DELETE RESTRICT,
 revision_id UUID REFERENCES factory_claim_revision(id) ON DELETE RESTRICT,
 storage_key TEXT NOT NULL, file_name VARCHAR(255), mime_type VARCHAR(160),
 uploaded_by_account_id UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS factory_claim_review_event (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 claim_request_id UUID NOT NULL REFERENCES enterprise_claim_request(id) ON DELETE RESTRICT,
 revision_id UUID NOT NULL REFERENCES factory_claim_revision(id) ON DELETE RESTRICT,
 reviewer_account_id UUID NOT NULL,
 action VARCHAR(32) NOT NULL CHECK(action IN ('start_review','request_supplement','approve','reject','revoke')),
 comment TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Approved claim materializes into the pre-existing relation table enterprise_factory_relation.
CREATE UNIQUE INDEX IF NOT EXISTS uq_enterprise_factory_relation_active
 ON enterprise_factory_relation(enterprise_id,factory_profile_id,relation_type)
 WHERE relation_status='active';

-- Shared private file-asset base. Business-purpose links remain separate and enforce authorization in API.
CREATE TABLE IF NOT EXISTS file_asset (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 storage_key TEXT NOT NULL UNIQUE, original_name VARCHAR(255), mime_type VARCHAR(160),
 byte_size BIGINT CHECK(byte_size IS NULL OR byte_size>=0), sha256 CHAR(64),
 uploaded_by_account_id UUID NOT NULL, ownership_scope VARCHAR(24) NOT NULL
 CHECK(ownership_scope IN ('enterprise_owned','applicant_owned','operator_private','platform_managed','sourced_external')),
 visibility VARCHAR(24) NOT NULL DEFAULT 'private'
 CHECK(visibility IN ('private','shared_with_operator','restricted','public')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), archived_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_file_asset_scope ON file_asset(ownership_scope,visibility,created_at DESC);
CREATE TABLE IF NOT EXISTS file_asset_version (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 file_asset_id UUID NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
 version_no INTEGER NOT NULL CHECK(version_no>0), storage_key TEXT NOT NULL UNIQUE,
 sha256 CHAR(64), byte_size BIGINT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(file_asset_id,version_no)
);
CREATE TABLE IF NOT EXISTS file_asset_relation (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 file_asset_id UUID NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
 relation_type VARCHAR(32) NOT NULL,
 enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 factory_profile_id UUID REFERENCES factory_profile(id) ON DELETE RESTRICT,
 product_id UUID REFERENCES product(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(num_nonnulls(enterprise_id,factory_profile_id,product_id)=1)
);
CREATE INDEX IF NOT EXISTS ix_file_asset_relation_enterprise ON file_asset_relation(enterprise_id);
CREATE INDEX IF NOT EXISTS ix_file_asset_relation_factory ON file_asset_relation(factory_profile_id);

-- Production equipment is a category/quantity profile, not a fixed-asset ledger.
CREATE TABLE IF NOT EXISTS factory_equipment_profile (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 facility_id UUID REFERENCES facility(id) ON DELETE RESTRICT,
 equipment_category VARCHAR(120) NOT NULL, equipment_name VARCHAR(200) NOT NULL,
 quantity NUMERIC(14,2) NOT NULL CHECK(quantity>0),
 equipment_source VARCHAR(20) CHECK(equipment_source IN ('owned','leased','partner_provided','unknown')),
 equipment_status VARCHAR(20) CHECK(equipment_status IN ('in_use','idle','stopped','unknown')),
 notes TEXT, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_equipment_factory ON factory_equipment_profile(factory_profile_id);
CREATE TABLE IF NOT EXISTS gnb_process_category (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), parent_id UUID REFERENCES gnb_process_category(id) ON DELETE RESTRICT,
 industry_code VARCHAR(80), process_code VARCHAR(100) NOT NULL UNIQUE, process_name VARCHAR(200) NOT NULL,
 is_active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS factory_process_capability (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 process_category_id UUID NOT NULL REFERENCES gnb_process_category(id) ON DELETE RESTRICT,
 capability_status VARCHAR(24) NOT NULL CHECK(capability_status IN ('in_use','available_not_in_use','stopped','unknown')),
 execution_mode VARCHAR(20) NOT NULL CHECK(execution_mode IN ('self_performed','outsourced','partner_performed')),
 description TEXT, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_factory_process_factory ON factory_process_capability(factory_profile_id);
CREATE TABLE IF NOT EXISTS factory_process_equipment (
 process_capability_id UUID NOT NULL REFERENCES factory_process_capability(id) ON DELETE RESTRICT,
 equipment_profile_id UUID NOT NULL REFERENCES factory_equipment_profile(id) ON DELETE RESTRICT,
 PRIMARY KEY(process_capability_id,equipment_profile_id)
);
CREATE TABLE IF NOT EXISTS factory_production_line (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 facility_id UUID REFERENCES facility(id) ON DELETE RESTRICT,
 line_name VARCHAR(200), line_type VARCHAR(120), line_count NUMERIC(12,2) NOT NULL DEFAULT 1 CHECK(line_count>0),
 detail_level VARCHAR(16) NOT NULL DEFAULT 'summary' CHECK(detail_level IN ('summary','individual')),
 source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS factory_capacity_record (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 production_line_id UUID REFERENCES factory_production_line(id) ON DELETE RESTRICT,
 product_id UUID REFERENCES product(id) ON DELETE RESTRICT,
 category_id UUID REFERENCES gnb_product_category(id) ON DELETE RESTRICT,
 capacity_type VARCHAR(20) NOT NULL CHECK(capacity_type IN ('designed','normal','actual_output')),
 quantity NUMERIC(20,4) NOT NULL CHECK(quantity>=0), quantity_unit VARCHAR(40) NOT NULL,
 period_type VARCHAR(12) NOT NULL CHECK(period_type IN ('day','month','year','period')),
 period_start DATE, period_end DATE, statistic_date DATE NOT NULL,
 source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(period_end IS NULL OR period_start IS NULL OR period_end>=period_start),
 CHECK(num_nonnulls(product_id,category_id)<=1)
);
CREATE INDEX IF NOT EXISTS ix_factory_capacity_factory ON factory_capacity_record(factory_profile_id,statistic_date DESC);

-- Quality and R&D capability summaries; certificates/reports are separate records.
CREATE TABLE IF NOT EXISTS factory_quality_profile (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), factory_profile_id UUID NOT NULL UNIQUE REFERENCES factory_profile(id) ON DELETE RESTRICT,
 has_quality_system BOOLEAN, has_quality_staff BOOLEAN, has_written_standards BOOLEAN,
 has_traceability_process BOOLEAN, has_inhouse_lab BOOLEAN, uses_third_party_testing BOOLEAN,
 notes TEXT, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS factory_quality_inspection (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 inspection_stage VARCHAR(32) NOT NULL CHECK(inspection_stage IN ('incoming','in_process','semi_finished','final','outgoing','customer_audit','other')),
 description TEXT, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 UNIQUE(factory_profile_id,inspection_stage)
);
CREATE TABLE IF NOT EXISTS factory_rd_profile (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), factory_profile_id UUID NOT NULL UNIQUE REFERENCES factory_profile(id) ON DELETE RESTRICT,
 rd_staff_count INTEGER CHECK(rd_staff_count>=0), technical_staff_count INTEGER CHECK(technical_staff_count>=0),
 has_rd_department BOOLEAN, has_design_capability BOOLEAN, has_prototyping_capability BOOLEAN,
 notes TEXT, statistic_date DATE, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT
);
CREATE TABLE IF NOT EXISTS factory_rd_capability (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 capability_code VARCHAR(48) NOT NULL,
 capability_status VARCHAR(20) NOT NULL CHECK(capability_status IN ('available','unavailable','unknown')),
 description TEXT, source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 UNIQUE(factory_profile_id,capability_code)
);

CREATE TABLE IF NOT EXISTS qualification_type (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), type_code VARCHAR(80) NOT NULL UNIQUE,
 type_name VARCHAR(200) NOT NULL, qualification_group VARCHAR(32) NOT NULL
 CHECK(qualification_group IN ('license','quality_certification','industry_qualification','trade_qualification','government_recognition','other')),
 is_active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS enterprise_qualification (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 factory_profile_id UUID REFERENCES factory_profile(id) ON DELETE RESTRICT,
 qualification_type_id UUID NOT NULL REFERENCES qualification_type(id) ON DELETE RESTRICT,
 certificate_name VARCHAR(240) NOT NULL, certificate_number VARCHAR(160),
 issuing_authority VARCHAR(240), scope TEXT, issued_on DATE, expires_on DATE,
 status VARCHAR(20) NOT NULL DEFAULT 'unverified' CHECK(status IN ('unverified','in_review','verified','rejected','expired','revoked')),
 source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(num_nonnulls(enterprise_id,factory_profile_id)=1),
 CHECK(expires_on IS NULL OR issued_on IS NULL OR expires_on>=issued_on)
);
CREATE INDEX IF NOT EXISTS ix_qualification_enterprise ON enterprise_qualification(enterprise_id,status);
CREATE INDEX IF NOT EXISTS ix_qualification_factory ON enterprise_qualification(factory_profile_id,status);

-- Field evidence and site capture are distinct from generic file attachments.
CREATE TABLE IF NOT EXISTS evidence_record (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), source_record_id UUID REFERENCES data_source_record(id) ON DELETE RESTRICT,
 evidence_type VARCHAR(24) NOT NULL CHECK(evidence_type IN ('self_declaration','document','site_photo','third_party','operator_observation','business_validation','ai_extraction')),
 summary TEXT, collected_at TIMESTAMPTZ, recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 verification_status VARCHAR(20) NOT NULL DEFAULT 'unverified' CHECK(verification_status IN ('unverified','pending','verified','rejected','expired')),
 verified_by_account_id UUID, verified_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS evidence_file (
 evidence_id UUID NOT NULL REFERENCES evidence_record(id) ON DELETE RESTRICT,
 file_asset_id UUID NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
 PRIMARY KEY(evidence_id,file_asset_id)
);
CREATE TABLE IF NOT EXISTS evidence_verification_event (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), evidence_id UUID NOT NULL REFERENCES evidence_record(id) ON DELETE RESTRICT,
 verifier_account_id UUID NOT NULL, method VARCHAR(32) NOT NULL,
 conclusion VARCHAR(20) NOT NULL CHECK(conclusion IN ('verified','not_verified','inconclusive','expired')),
 notes TEXT, verified_at TIMESTAMPTZ NOT NULL DEFAULT now(), valid_until DATE
);
CREATE TABLE IF NOT EXISTS site_capture_record (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
 facility_id UUID REFERENCES facility(id) ON DELETE RESTRICT,
 capture_type VARCHAR(32) NOT NULL, title VARCHAR(240), description TEXT,
 captured_by_account_id UUID, captured_at TIMESTAMPTZ,
 latitude NUMERIC(10,7), longitude NUMERIC(10,7), location_accuracy_m NUMERIC(10,2),
 location_source VARCHAR(20) CHECK(location_source IN ('device_gps','manual','unavailable')),
 uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(latitude IS NULL OR latitude BETWEEN -90 AND 90),
 CHECK(longitude IS NULL OR longitude BETWEEN -180 AND 180)
);
CREATE TABLE IF NOT EXISTS site_capture_file (
 capture_id UUID NOT NULL REFERENCES site_capture_record(id) ON DELETE RESTRICT,
 file_asset_id UUID NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
 rendition_type VARCHAR(16) NOT NULL CHECK(rendition_type IN ('original','watermarked','thumbnail')),
 PRIMARY KEY(capture_id,file_asset_id,rendition_type)
);

-- Authorization is explicit, purpose-bound, time-bound, and revocable.
CREATE TABLE IF NOT EXISTS data_sharing_consent (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
 grantee_type VARCHAR(24) NOT NULL CHECK(grantee_type IN ('platform','buyer','named_partner','api_client')),
 grantee_ref VARCHAR(200), data_scope JSONB NOT NULL, purpose VARCHAR(240) NOT NULL,
 valid_from TIMESTAMPTZ NOT NULL DEFAULT now(), valid_until TIMESTAMPTZ, revoked_at TIMESTAMPTZ,
 granted_by_account_id UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(valid_until IS NULL OR valid_until>valid_from)
);
CREATE INDEX IF NOT EXISTS ix_data_consent_enterprise ON data_sharing_consent(enterprise_id,valid_from,valid_until);
CREATE TABLE IF NOT EXISTS platform_audit_event (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), actor_account_id UUID, actor_type VARCHAR(20) NOT NULL,
 action VARCHAR(100) NOT NULL, resource_type VARCHAR(80) NOT NULL, resource_id UUID,
 outcome VARCHAR(16) NOT NULL CHECK(outcome IN ('success','denied','failure')),
 request_id VARCHAR(100), metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
 occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_platform_audit_resource ON platform_audit_event(resource_type,resource_id,occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_platform_audit_actor ON platform_audit_event(actor_account_id,occurred_at DESC);

COMMIT;
