-- Alembic bootstrap copy of docs/database/002_product_catalog.sql
-- Canonical initial schema payload; changes after baseline belong in Alembic revisions.
-- GNB product catalog schema
-- Depends on 001_enterprise_factory_base.sql.
-- PostgreSQL 16+. Design migration; execute only through the reviewed migration pipeline.
-- Enterprise-entered product data is not enriched or overwritten by background crawling.
BEGIN;

-- Platform-maintained taxonomy for GNB-wide search and aggregation.
CREATE TABLE gnb_product_category (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scheme_code VARCHAR(80) NOT NULL,
    scheme_version VARCHAR(40) NOT NULL,
    category_code VARCHAR(120) NOT NULL,
    category_name VARCHAR(240) NOT NULL,
    parent_id UUID REFERENCES gnb_product_category(id) ON DELETE RESTRICT,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (scheme_code, scheme_version, category_code)
);
CREATE INDEX ix_gnb_product_category_parent
    ON gnb_product_category (scheme_code, scheme_version, parent_id);

-- Enterprise-owned folders/categories. These never replace the GNB taxonomy.
CREATE TABLE enterprise_product_category (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    parent_id UUID,
    category_name VARCHAR(160) NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, enterprise_id),
    FOREIGN KEY (parent_id, enterprise_id)
        REFERENCES enterprise_product_category(id, enterprise_id) ON DELETE RESTRICT
);
CREATE INDEX ix_enterprise_product_category_tree
    ON enterprise_product_category (enterprise_id, parent_id);

-- Product is an enterprise catalog record, not proof that the enterprise manufactures it.
CREATE TABLE product (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    product_name VARCHAR(300) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, enterprise_id)
);
CREATE INDEX ix_product_enterprise_name
    ON product (enterprise_id, lower(product_name));

CREATE TABLE product_gnb_category (
    product_id UUID NOT NULL REFERENCES product(id) ON DELETE RESTRICT,
    category_id UUID NOT NULL REFERENCES gnb_product_category(id) ON DELETE RESTRICT,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    confirmed_by_enterprise BOOLEAN NOT NULL DEFAULT FALSE,
    confirmed_at TIMESTAMPTZ,
    PRIMARY KEY (product_id, category_id)
);
CREATE UNIQUE INDEX uq_product_primary_gnb_category
    ON product_gnb_category (product_id) WHERE is_primary = TRUE;

CREATE TABLE product_enterprise_category (
    product_id UUID NOT NULL,
    enterprise_id UUID NOT NULL,
    category_id UUID NOT NULL,
    PRIMARY KEY (product_id, category_id),
    FOREIGN KEY (product_id, enterprise_id)
        REFERENCES product(id, enterprise_id) ON DELETE RESTRICT,
    FOREIGN KEY (category_id, enterprise_id)
        REFERENCES enterprise_product_category(id, enterprise_id) ON DELETE RESTRICT
);
CREATE INDEX ix_product_enterprise_category_category
    ON product_enterprise_category (enterprise_id, category_id);

-- One product may have multiple enterprise-defined model numbers.
CREATE TABLE product_model (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES product(id) ON DELETE RESTRICT,
    model_code VARCHAR(160),
    model_name VARCHAR(240),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, product_id)
);
CREATE UNIQUE INDEX uq_product_model_code
    ON product_model (product_id, model_code)
    WHERE model_code IS NOT NULL AND model_code <> '';

-- A model can have multiple spec combinations/variants.
CREATE TABLE product_variant (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL,
    model_id UUID NOT NULL,
    variant_code VARCHAR(160),
    variant_name VARCHAR(240),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, model_id),
    FOREIGN KEY (model_id, product_id)
        REFERENCES product_model(id, product_id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX uq_product_variant_code
    ON product_variant (model_id, variant_code)
    WHERE variant_code IS NOT NULL AND variant_code <> '';

-- Flexible, enterprise-defined parameter names, values and units.
CREATE TABLE product_variant_specification (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    variant_id UUID NOT NULL REFERENCES product_variant(id) ON DELETE RESTRICT,
    attribute_name VARCHAR(160) NOT NULL,
    attribute_value TEXT NOT NULL,
    unit_code VARCHAR(48),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_product_variant_specification_variant
    ON product_variant_specification (variant_id, sort_order);

-- MOQ can be stated at product, model or exact variant level.
CREATE TABLE product_moq (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES product(id) ON DELETE RESTRICT,
    model_id UUID,
    variant_id UUID,
    minimum_quantity NUMERIC(20, 6) NOT NULL CHECK (minimum_quantity > 0),
    unit_code VARCHAR(48) NOT NULL,
    note VARCHAR(500),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (variant_id IS NULL OR model_id IS NOT NULL),
    FOREIGN KEY (model_id, product_id)
        REFERENCES product_model(id, product_id) ON DELETE RESTRICT,
    FOREIGN KEY (variant_id, model_id)
        REFERENCES product_variant(id, model_id) ON DELETE RESTRICT
);
CREATE INDEX ix_product_moq_product ON product_moq (product_id, model_id, variant_id);

-- Images may describe the whole product, a model, or a specific variant.
CREATE TABLE product_image (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES product(id) ON DELETE RESTRICT,
    model_id UUID,
    variant_id UUID,
    storage_key TEXT NOT NULL UNIQUE,
    original_filename VARCHAR(500),
    mime_type VARCHAR(160) NOT NULL,
    size_bytes BIGINT CHECK (size_bytes IS NULL OR size_bytes > 0),
    checksum_sha256 CHAR(64)
        CHECK (checksum_sha256 IS NULL OR checksum_sha256 ~ '^[0-9a-fA-F]{64}$'),
    caption VARCHAR(300),
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (variant_id IS NULL OR model_id IS NOT NULL),
    FOREIGN KEY (model_id, product_id)
        REFERENCES product_model(id, product_id) ON DELETE RESTRICT,
    FOREIGN KEY (variant_id, model_id)
        REFERENCES product_variant(id, model_id) ON DELETE RESTRICT
);
CREATE INDEX ix_product_image_product ON product_image (product_id, sort_order);
CREATE UNIQUE INDEX uq_product_primary_image
    ON product_image (product_id) WHERE is_primary = TRUE;

-- A product may be made at multiple factories; this relation records the actual role.
CREATE TABLE product_factory_relation (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES product(id) ON DELETE RESTRICT,
    factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
    production_relation_type VARCHAR(40) NOT NULL
        CHECK (production_relation_type IN (
            'self_manufactured', 'oem', 'odm',
            'contract_manufactured', 'authorized_production', 'other'
        )),
    relation_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (relation_status IN ('active', 'ended', 'disputed', 'unknown')),
    valid_from DATE,
    valid_until DATE,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from),
    UNIQUE (product_id, factory_profile_id, production_relation_type)
);
CREATE INDEX ix_product_factory_relation_factory
    ON product_factory_relation (factory_profile_id, relation_status);

COMMIT;
