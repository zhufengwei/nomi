-- Platform operator authorization, independent from enterprise membership.
-- PostgreSQL 16 | Forward-only migration; requires 004 identity tables.
BEGIN;

CREATE TABLE IF NOT EXISTS platform_role (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 role_code VARCHAR(80) NOT NULL UNIQUE,
 role_name VARCHAR(160) NOT NULL,
 description TEXT,
 is_system BOOLEAN NOT NULL DEFAULT TRUE,
 role_status VARCHAR(16) NOT NULL DEFAULT 'active'
   CHECK(role_status IN ('active','disabled')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS platform_permission (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 permission_code VARCHAR(120) NOT NULL UNIQUE,
 permission_name VARCHAR(180) NOT NULL,
 resource_type VARCHAR(80) NOT NULL,
 action_code VARCHAR(60) NOT NULL,
 description TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(resource_type,action_code)
);

CREATE TABLE IF NOT EXISTS platform_role_permission (
 role_id UUID NOT NULL REFERENCES platform_role(id) ON DELETE RESTRICT,
 permission_id UUID NOT NULL REFERENCES platform_permission(id) ON DELETE RESTRICT,
 granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(role_id,permission_id)
);

CREATE TABLE IF NOT EXISTS user_platform_role (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_account_id UUID NOT NULL REFERENCES user_account(id) ON DELETE RESTRICT,
 role_id UUID NOT NULL REFERENCES platform_role(id) ON DELETE RESTRICT,
 scope_type VARCHAR(32) NOT NULL DEFAULT 'global'
   CHECK(scope_type IN ('global','admin_area','enterprise')),
 scope_enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
 scope_admin_area_id UUID REFERENCES geo_admin_area(id) ON DELETE RESTRICT,
 assignment_status VARCHAR(16) NOT NULL DEFAULT 'active'
   CHECK(assignment_status IN ('active','revoked','expired')),
 assigned_by_account_id UUID REFERENCES user_account(id) ON DELETE RESTRICT,
 assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 expires_at TIMESTAMPTZ,
 revoked_by_account_id UUID REFERENCES user_account(id) ON DELETE RESTRICT,
 revoked_at TIMESTAMPTZ,
 revoke_reason TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(
   (scope_type='global' AND scope_enterprise_id IS NULL AND scope_admin_area_id IS NULL)
   OR (scope_type='enterprise' AND scope_enterprise_id IS NOT NULL AND scope_admin_area_id IS NULL)
   OR (scope_type='admin_area' AND scope_enterprise_id IS NULL AND scope_admin_area_id IS NOT NULL)
 ),
 CHECK(expires_at IS NULL OR expires_at>assigned_at),
 CHECK(
   (assignment_status='active' AND revoked_at IS NULL AND revoked_by_account_id IS NULL)
   OR
   (assignment_status='revoked' AND revoked_at IS NOT NULL AND revoked_by_account_id IS NOT NULL)
   OR assignment_status='expired'
 )
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_user_platform_role_active_scope
 ON user_platform_role(
   user_account_id,role_id,scope_type,
   COALESCE(scope_enterprise_id,'00000000-0000-0000-0000-000000000000'::uuid),
   COALESCE(scope_admin_area_id,'00000000-0000-0000-0000-000000000000'::uuid)
 )
 WHERE assignment_status='active';
CREATE INDEX IF NOT EXISTS ix_user_platform_role_lookup
 ON user_platform_role(user_account_id,assignment_status,expires_at);
CREATE INDEX IF NOT EXISTS ix_user_platform_role_role
 ON user_platform_role(role_id,assignment_status);

-- Explicit capability catalogue. No account is assigned any platform role by this migration.
INSERT INTO platform_role(role_code,role_name,description) VALUES
 ('supplier_reviewer','Supplier reviewer','Read and review submitted supplier applications'),
 ('supplier_decider','Supplier decision maker','Make supplier application decisions and manage admissions'),
 ('evidence_verifier','Evidence verifier','Record evidence and capability verification outcomes'),
 ('platform_access_manager','Platform access manager','Grant and revoke platform role assignments')
ON CONFLICT(role_code) DO NOTHING;

INSERT INTO platform_permission(permission_code,permission_name,resource_type,action_code,description) VALUES
 ('supplier_application.read','Read supplier applications','supplier_application','read','Read submitted applications and immutable revisions'),
 ('supplier_application.review','Start supplier review','supplier_application','review','Move a submitted application into review'),
 ('supplier_application.request_supplement','Request applicant supplement','supplier_application','request_supplement','Return an application for applicant supplementation'),
 ('supplier_application.decide','Decide supplier application','supplier_application','decide','Approve or reject a reviewed application'),
 ('supplier_admission.manage','Manage supplier admission','supplier_admission','manage','Create, suspend, expire, or revoke supplier admission'),
 ('evidence.verify','Verify evidence','evidence','verify','Record evidence verification results'),
 ('platform_access.manage','Manage platform access','platform_access','manage','Grant and revoke platform role assignments')
ON CONFLICT(permission_code) DO NOTHING;

INSERT INTO platform_role_permission(role_id,permission_id)
SELECT r.id,p.id
FROM platform_role r
JOIN platform_permission p ON p.permission_code IN (
 'supplier_application.read','supplier_application.review','supplier_application.request_supplement'
)
WHERE r.role_code='supplier_reviewer'
ON CONFLICT DO NOTHING;

INSERT INTO platform_role_permission(role_id,permission_id)
SELECT r.id,p.id
FROM platform_role r
JOIN platform_permission p ON p.permission_code IN (
 'supplier_application.read','supplier_application.decide','supplier_admission.manage'
)
WHERE r.role_code='supplier_decider'
ON CONFLICT DO NOTHING;

INSERT INTO platform_role_permission(role_id,permission_id)
SELECT r.id,p.id FROM platform_role r
JOIN platform_permission p ON p.permission_code='evidence.verify'
WHERE r.role_code='evidence_verifier'
ON CONFLICT DO NOTHING;

INSERT INTO platform_role_permission(role_id,permission_id)
SELECT r.id,p.id FROM platform_role r
JOIN platform_permission p ON p.permission_code='platform_access.manage'
WHERE r.role_code='platform_access_manager'
ON CONFLICT DO NOTHING;

COMMIT;
