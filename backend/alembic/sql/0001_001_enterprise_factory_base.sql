-- Alembic bootstrap copy of docs/database/001_enterprise_factory_base.sql
-- Canonical initial schema payload; changes after baseline belong in Alembic revisions.
-- GNB first-dimension physical schema proposal
-- Scope: enterprise identity, enterprise channels/contacts, brands, global facilities,
-- source provenance, and append-only change history.
-- Status: DESIGN DDL ONLY. This file has NOT been executed against a database.
-- PostgreSQL 16+. No application/auth tables are created here.

BEGIN;

CREATE TABLE enterprise (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    legal_name VARCHAR(300) NOT NULL,
    country_code CHAR(2) NOT NULL,
    registration_authority VARCHAR(200),
    registration_number VARCHAR(160),
    legal_form VARCHAR(120),
    established_on DATE,
    registration_status VARCHAR(40) NOT NULL DEFAULT 'unknown'
        CHECK (registration_status IN ('active', 'inactive', 'deregistered', 'suspended', 'unknown')),
    registered_country_code CHAR(2),
    registered_admin_area_1 VARCHAR(160),
    registered_city VARCHAR(160),
    registered_address_line TEXT,
    registered_postal_code VARCHAR(40),
    profile_description TEXT,
    record_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (record_status IN ('active', 'archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at TIMESTAMPTZ,
    CHECK (country_code ~ '^[A-Z]{2}$'),
    CHECK (registered_country_code IS NULL OR registered_country_code ~ '^[A-Z]{2}$'),
    CHECK (
        (registration_authority IS NULL AND registration_number IS NULL)
        OR (registration_authority IS NOT NULL AND registration_number IS NOT NULL)
    )
);

CREATE UNIQUE INDEX uq_enterprise_registration_identity
    ON enterprise (country_code, registration_authority, registration_number)
    WHERE registration_authority IS NOT NULL
      AND registration_number IS NOT NULL
      AND record_status = 'active';

CREATE INDEX ix_enterprise_legal_name ON enterprise (lower(legal_name));
CREATE INDEX ix_enterprise_country ON enterprise (country_code);

-- A company may have more than one business role (manufacturer, trader, brand owner, etc.).
CREATE TABLE enterprise_business_type (
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    business_type VARCHAR(48) NOT NULL
        CHECK (business_type IN (
            'manufacturer', 'trader', 'brand_owner', 'distributor',
            'service_provider', 'other'
        )),
    description VARCHAR(300),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (enterprise_id, business_type)
);

-- Official website, independent store, social account, public phone and public email.
CREATE TABLE enterprise_channel (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    channel_type VARCHAR(32) NOT NULL
        CHECK (channel_type IN (
            'official_website', 'independent_site', 'social_media',
            'phone', 'email', 'other'
        )),
    label VARCHAR(160),
    channel_value TEXT NOT NULL,
    language_code VARCHAR(16),
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_enterprise_channel_owner ON enterprise_channel (enterprise_id, channel_type);
CREATE UNIQUE INDEX uq_enterprise_primary_channel
    ON enterprise_channel (enterprise_id, channel_type)
    WHERE is_primary = TRUE;

CREATE TABLE enterprise_contact (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    contact_name VARCHAR(160) NOT NULL,
    job_title VARCHAR(160),
    department VARCHAR(160),
    notes TEXT,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    record_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (record_status IN ('active', 'inactive')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_enterprise_contact_owner ON enterprise_contact (enterprise_id);

CREATE TABLE enterprise_contact_channel (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contact_id UUID NOT NULL REFERENCES enterprise_contact(id) ON DELETE RESTRICT,
    channel_type VARCHAR(24) NOT NULL
        CHECK (channel_type IN ('phone', 'email', 'messaging', 'other')),
    channel_value TEXT NOT NULL,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_enterprise_contact_channel_owner ON enterprise_contact_channel (contact_id);

CREATE TABLE brand (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_name VARCHAR(240) NOT NULL,
    logo_storage_key TEXT,
    positioning TEXT,
    description TEXT,
    brand_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (brand_status IN ('active', 'inactive', 'unknown')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_brand_name ON brand (lower(brand_name));

-- Explicit relation supports owned, agency, authorized and OEM/customer brands.
CREATE TABLE brand_enterprise_relation (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id UUID NOT NULL REFERENCES brand(id) ON DELETE RESTRICT,
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    relation_type VARCHAR(32) NOT NULL
        CHECK (relation_type IN (
            'owner', 'agent', 'authorized_user', 'licensee',
            'oem_customer', 'other'
        )),
    valid_from DATE,
    valid_until DATE,
    relation_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (relation_status IN ('active', 'ended', 'disputed', 'unknown')),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from),
    UNIQUE (brand_id, enterprise_id, relation_type)
);

CREATE INDEX ix_brand_enterprise_relation_enterprise
    ON brand_enterprise_relation (enterprise_id, relation_status);

CREATE TABLE brand_website (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id UUID NOT NULL REFERENCES brand(id) ON DELETE RESTRICT,
    website_type VARCHAR(24) NOT NULL
        CHECK (website_type IN ('brand_website', 'independent_site', 'storefront', 'other')),
    label VARCHAR(160),
    url TEXT NOT NULL,
    language_code VARCHAR(16),
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_brand_website_owner ON brand_website (brand_id);
CREATE UNIQUE INDEX uq_brand_primary_website
    ON brand_website (brand_id, website_type)
    WHERE is_primary = TRUE;

CREATE TABLE brand_target_market (
    brand_id UUID NOT NULL REFERENCES brand(id) ON DELETE RESTRICT,
    country_code CHAR(2) NOT NULL CHECK (country_code ~ '^[A-Z]{2}$'),
    market_note VARCHAR(300),
    PRIMARY KEY (brand_id, country_code)
);

CREATE TABLE factory_profile (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_name VARCHAR(240) NOT NULL,
    profile_description TEXT,
    profile_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (profile_status IN ('active', 'inactive', 'under_review', 'disputed', 'archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at TIMESTAMPTZ
);

CREATE INDEX ix_factory_profile_name ON factory_profile (lower(profile_name));

CREATE TABLE facility (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    facility_name VARCHAR(240),
    facility_kind VARCHAR(24) NOT NULL DEFAULT 'factory'
        CHECK (facility_kind IN ('factory', 'office', 'r_and_d', 'warehouse', 'mixed', 'other')),
    country_code CHAR(2) NOT NULL CHECK (country_code ~ '^[A-Z]{2}$'),
    admin_area_1 VARCHAR(160),
    city VARCHAR(160) NOT NULL,
    admin_area_2 VARCHAR(160),
    address_line TEXT NOT NULL,
    postal_code VARCHAR(40),
    latitude NUMERIC(10, 7),
    longitude NUMERIC(10, 7),
    production_status VARCHAR(24) NOT NULL DEFAULT 'unknown'
        CHECK (production_status IN ('operating', 'temporarily_stopped', 'under_construction', 'closed', 'unknown')),
    notes TEXT,
    record_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (record_status IN ('active', 'archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at TIMESTAMPTZ,
    CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
    CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180)
);

CREATE INDEX ix_facility_country_city ON facility (country_code, city);
CREATE INDEX ix_facility_admin_area ON facility (country_code, admin_area_1, admin_area_2);
CREATE INDEX ix_facility_name ON facility (lower(facility_name))
    WHERE facility_name IS NOT NULL;

-- A facility can be owned, leased, operated, partnered or used for contract manufacturing.
-- The relationship is explicit; it is not inferred from a shared address.
CREATE TABLE enterprise_facility_relation (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    facility_id UUID NOT NULL REFERENCES facility(id) ON DELETE RESTRICT,
    relation_type VARCHAR(32) NOT NULL
        CHECK (relation_type IN (
            'owner', 'lessee', 'operator', 'partner',
            'contract_manufacturer', 'customer', 'other'
        )),
    relation_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (relation_status IN ('active', 'ended', 'disputed', 'unknown')),
    valid_from DATE,
    valid_until DATE,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from),
    UNIQUE (enterprise_id, facility_id, relation_type)
);

CREATE INDEX ix_enterprise_facility_relation_facility
    ON enterprise_facility_relation (facility_id, relation_status);

CREATE TABLE enterprise_factory_relation (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
    relation_type VARCHAR(32) NOT NULL
        CHECK (relation_type IN ('owner', 'operator', 'investor', 'authorized_manager', 'partner', 'other')),
    relation_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (relation_status IN ('active', 'ended', 'disputed', 'unknown')),
    valid_from DATE,
    valid_until DATE,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from),
    UNIQUE (enterprise_id, factory_profile_id, relation_type)
);

CREATE INDEX ix_enterprise_factory_relation_factory
    ON enterprise_factory_relation (factory_profile_id, relation_status);

CREATE TABLE factory_profile_facility (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
    facility_id UUID NOT NULL REFERENCES facility(id) ON DELETE RESTRICT,
    relation_type VARCHAR(32) NOT NULL DEFAULT 'production_site'
        CHECK (relation_type IN ('production_site', 'branch', 'workshop', 'shared_site', 'other')),
    relation_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (relation_status IN ('active', 'ended', 'disputed', 'unknown')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (factory_profile_id, facility_id, relation_type)
);

CREATE INDEX ix_factory_profile_facility_facility
    ON factory_profile_facility (facility_id, relation_status);

CREATE TABLE facility_contact (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    facility_id UUID NOT NULL REFERENCES facility(id) ON DELETE RESTRICT,
    contact_name VARCHAR(160),
    job_title VARCHAR(160),
    notes TEXT,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    record_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (record_status IN ('active', 'inactive')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_facility_contact_owner ON facility_contact (facility_id);

CREATE TABLE facility_contact_channel (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contact_id UUID NOT NULL REFERENCES facility_contact(id) ON DELETE RESTRICT,
    channel_type VARCHAR(24) NOT NULL
        CHECK (channel_type IN ('phone', 'email', 'messaging', 'other')),
    channel_value TEXT NOT NULL,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_facility_contact_channel_owner ON facility_contact_channel (contact_id);

CREATE TABLE facility_media (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    facility_id UUID NOT NULL REFERENCES facility(id) ON DELETE RESTRICT,
    media_type VARCHAR(24) NOT NULL
        CHECK (media_type IN ('exterior_photo', 'workshop_photo', 'other')),
    storage_key TEXT NOT NULL,
    caption VARCHAR(300),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_facility_media_owner ON facility_media (facility_id);

-- Provenance is recorded without silently replacing the enterprise's submitted content.
CREATE TABLE data_source_record (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_type VARCHAR(32) NOT NULL
        CHECK (source_type IN (
            'enterprise_self_submitted', 'operator_researched',
            'public_source', 'third_party', 'system_matched'
        )),
    source_label VARCHAR(300),
    source_url TEXT,
    collected_at TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes TEXT
);

CREATE TABLE enterprise_source_link (
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    source_record_id UUID NOT NULL REFERENCES data_source_record(id) ON DELETE RESTRICT,
    PRIMARY KEY (enterprise_id, source_record_id)
);

CREATE TABLE brand_source_link (
    brand_id UUID NOT NULL REFERENCES brand(id) ON DELETE RESTRICT,
    source_record_id UUID NOT NULL REFERENCES data_source_record(id) ON DELETE RESTRICT,
    PRIMARY KEY (brand_id, source_record_id)
);

CREATE TABLE factory_profile_source_link (
    factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
    source_record_id UUID NOT NULL REFERENCES data_source_record(id) ON DELETE RESTRICT,
    PRIMARY KEY (factory_profile_id, source_record_id)
);

CREATE TABLE facility_source_link (
    facility_id UUID NOT NULL REFERENCES facility(id) ON DELETE RESTRICT,
    source_record_id UUID NOT NULL REFERENCES data_source_record(id) ON DELETE RESTRICT,
    PRIMARY KEY (facility_id, source_record_id)
);

-- Append-only history. Entity references are polymorphic only for audit/history,
-- not for core business relationships; all business relationships above use real FKs.
CREATE TABLE data_change_event (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type VARCHAR(24) NOT NULL
        CHECK (entity_type IN ('enterprise', 'brand', 'factory_profile', 'facility')),
    entity_id UUID NOT NULL,
    action VARCHAR(24) NOT NULL
        CHECK (action IN ('created', 'updated', 'archived', 'restored')),
    changed_fields JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor_type VARCHAR(24) NOT NULL DEFAULT 'enterprise_user'
        CHECK (actor_type IN ('enterprise_user', 'operator', 'system')),
    actor_label VARCHAR(160),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_data_change_event_entity
    ON data_change_event (entity_type, entity_id, changed_at DESC);


-- Enterprise legal representative / locally registered representative role.
-- Store only the person's name and role; do not collect personal identity numbers.
CREATE TABLE enterprise_representative (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    representative_type VARCHAR(40) NOT NULL
        CHECK (representative_type IN (
            'legal_representative', 'registered_director',
            'authorized_representative', 'other'
        )),
    person_name VARCHAR(200) NOT NULL,
    role_title VARCHAR(160),
    valid_from DATE,
    valid_until DATE,
    record_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (record_status IN ('active', 'inactive', 'disputed', 'unknown')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from)
);
CREATE INDEX ix_enterprise_representative_owner
    ON enterprise_representative (enterprise_id, record_status);

-- Logical enterprise registration credential/document record.
-- The binary is stored privately and represented by immutable version rows below.
CREATE TABLE enterprise_document (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    document_type VARCHAR(48) NOT NULL
        CHECK (document_type IN (
            'business_license', 'certificate_of_incorporation',
            'company_registry_extract', 'other_registration_document'
        )),
    display_name VARCHAR(240) NOT NULL,
    issuing_authority VARCHAR(240),
    document_number VARCHAR(160),
    valid_from DATE,
    expires_on DATE,
    verification_status VARCHAR(24) NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN (
            'unverified', 'in_review', 'verified', 'rejected', 'expired', 'disputed'
        )),
    visibility VARCHAR(16) NOT NULL DEFAULT 'private'
        CHECK (visibility IN ('private', 'restricted', 'shared')),
    record_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (record_status IN ('active', 'archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (expires_on IS NULL OR valid_from IS NULL OR expires_on >= valid_from)
);
CREATE INDEX ix_enterprise_document_owner
    ON enterprise_document (enterprise_id, document_type, record_status);

-- Immutable uploaded versions; replacing a file creates a new version row.
CREATE TABLE enterprise_document_version (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES enterprise_document(id) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    storage_key TEXT NOT NULL UNIQUE,
    original_filename VARCHAR(500) NOT NULL,
    mime_type VARCHAR(160) NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    checksum_sha256 CHAR(64) NOT NULL
        CHECK (checksum_sha256 ~ '^[0-9a-fA-F]{64}$'),
    uploaded_by_type VARCHAR(24) NOT NULL DEFAULT 'enterprise_user'
        CHECK (uploaded_by_type IN ('enterprise_user', 'operator', 'system')),
    uploaded_by_label VARCHAR(160),
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, version_number)
);
CREATE INDEX ix_enterprise_document_version_document
    ON enterprise_document_version (document_id, version_number DESC);

COMMIT;
