-- GAPS-002 / G-02 G-05 fixture — isolated wb_realapi_test ONLY.
-- Three non-disclosed enterprises, each with one product + one MOQ, to prove
-- directory detail 404 and no MOQ leakage via REAL HTTP (assertions are HTTP).
\set ON_ERROR_STOP on
BEGIN;

-- Enterprise C: opt-in platform but searchable_fields WITHOUT products.
INSERT INTO enterprise (id, legal_name, country_code, registration_status, record_status, profile_description)
VALUES ('33333333-3333-4333-8333-333333333333', 'WB Test NoProducts C', 'CN', 'active', 'active', 'platform but no products disclosure');
INSERT INTO enterprise_directory_profile (enterprise_id, visibility_scope, searchable_fields, updated_by_account_id)
SELECT '33333333-3333-4333-8333-333333333333', 'platform', '["name"]'::jsonb, id
FROM user_account WHERE email = 'supadmin@wb-realapi-test.invalid';

-- Enterprise D: no directory_profile at all (not opt-in).
INSERT INTO enterprise (id, legal_name, country_code, registration_status, record_status, profile_description)
VALUES ('44444444-4444-4444-8444-444444444444', 'WB Test NoProfile D', 'CN', 'active', 'active', 'no directory profile');

-- Products: B (private+name), C (platform+name), D (no profile). Each has a MOQ.
INSERT INTO product (id, enterprise_id, product_name, description)
VALUES
 ('9b000000-0000-4000-8000-000000000001', '22222222-2222-4222-8222-222222222222', 'WB Hidden B Product', 'non-disclosed B'),
 ('9b000000-0000-4000-8000-000000000002', '33333333-3333-4333-8333-333333333333', 'WB Hidden C Product', 'non-disclosed C'),
 ('9b000000-0000-4000-8000-000000000003', '44444444-4444-4444-8444-444444444444', 'WB Hidden D Product', 'non-disclosed D');

INSERT INTO product_moq (id, product_id, minimum_quantity, unit_code)
VALUES
 ('9c000000-0000-4000-8000-000000000001', '9b000000-0000-4000-8000-000000000001', 77, 'piece'),
 ('9c000000-0000-4000-8000-000000000002', '9b000000-0000-4000-8000-000000000002', 88, 'piece'),
 ('9c000000-0000-4000-8000-000000000003', '9b000000-0000-4000-8000-000000000003', 99, 'piece');

COMMIT;
