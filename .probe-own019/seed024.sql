-- OWN-022/024 disposable PG16 probe seed.
INSERT INTO user_account (id, identity_provider, subject_id) VALUES
 ('11111111-1111-4111-8111-111111111111','probe','own024-u1'),
 ('11111111-1111-4111-8111-111111111112','probe','own024-u2'),
 ('11111111-1111-4111-8111-111111111113','probe','own024-u3'),
 ('11111111-1111-4111-8111-111111111114','probe','own024-u4'),
 ('11111111-1111-4111-8111-111111111115','probe','own024-u5'),
 ('11111111-1111-4111-8111-111111111116','probe','own024-u6')
ON CONFLICT (id) DO NOTHING;

INSERT INTO enterprise (id, legal_name, country_code) VALUES
 ('22222222-2222-4222-8222-222222222222','OWN024 Enterprise','CN'),
 ('22222222-2222-4222-8222-222222222223','OWN024 Other Enterprise','CN')
ON CONFLICT (id) DO NOTHING;

INSERT INTO enterprise_membership
 (id, user_account_id, enterprise_id, membership_role, membership_status, joined_at)
VALUES
 ('33333333-3333-4333-8333-333333333331','11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222','owner','active',now()),
 ('33333333-3333-4333-8333-333333333333','11111111-1111-4111-8111-111111111113','22222222-2222-4222-8222-222222222222','admin','active',now()),
 ('33333333-3333-4333-8333-333333333334','11111111-1111-4111-8111-111111111114','22222222-2222-4222-8222-222222222222','editor','active',now()),
 ('33333333-3333-4333-8333-333333333335','11111111-1111-4111-8111-111111111115','22222222-2222-4222-8222-222222222222','owner','active',now())
ON CONFLICT (id) DO NOTHING;

INSERT INTO product (id, enterprise_id, product_name)
VALUES ('44444444-4444-4444-8444-444444444444','22222222-2222-4222-8222-222222222222','OWN024 Product')
ON CONFLICT (id) DO NOTHING;

-- Applicant-owned (enterprise-less) application and session.
INSERT INTO supplier_application
 (id, applicant_account_id, application_kind, status)
VALUES ('66666666-6666-4666-8666-666666666661',
        '11111111-1111-4111-8111-111111111116','new_supplier','draft')
ON CONFLICT (id) DO NOTHING;

-- Enterprise-owned application and session.
INSERT INTO supplier_application
 (id, applicant_account_id, application_kind, status, enterprise_id)
VALUES ('66666666-6666-4666-8666-666666666662',
        '11111111-1111-4111-8111-111111111116','new_supplier','draft',
        '22222222-2222-4222-8222-222222222222')
ON CONFLICT (id) DO NOTHING;

INSERT INTO upload_session
 (id, owner_kind, owner_enterprise_id, purpose, token_hash, provider_id,
  storage_key, object_sha256, byte_size, detected_mime_type, original_name,
  created_by_account_id, created_by_membership_id, product_id,
  application_id, step_code, attachment_category, expires_at)
VALUES
 ('55555555-5555-4555-8555-555555555551','enterprise',
  '22222222-2222-4222-8222-222222222222','product_image',
  encode(sha256(convert_to('OWN024_TOKEN_PRODUCT_aaaaa','UTF8')),'hex'),
  'probe_provider','probe/own024/product.png',repeat('a',64),1024,
  'image/png','product.png','11111111-1111-4111-8111-111111111111',
  '33333333-3333-4333-8333-333333333331',
  '44444444-4444-4444-8444-444444444444',NULL,NULL,NULL, now()+interval '1 hour'),
 ('55555555-5555-4555-8555-555555555552','applicant',NULL,
  'supplier_application_attachment',
  encode(sha256(convert_to('OWN024_TOKEN_APPLICANT_bbbbb','UTF8')),'hex'),
  'probe_provider','probe/own024/applicant.pdf',repeat('b',64),2048,
  'application/pdf','applicant.pdf','11111111-1111-4111-8111-111111111116',
  NULL,NULL,'66666666-6666-4666-8666-666666666661','enterprise','evidence',
  now()+interval '1 hour'),
 ('55555555-5555-4555-8555-555555555553','enterprise',
  '22222222-2222-4222-8222-222222222222','supplier_application_attachment',
  encode(sha256(convert_to('OWN024_TOKEN_ENTERPRISE_ccccc','UTF8')),'hex'),
  'probe_provider','probe/own024/enterprise.pdf',repeat('c',64),2048,
  'application/pdf','enterprise.pdf','11111111-1111-4111-8111-111111111111',
  '33333333-3333-4333-8333-333333333331',NULL,
  '66666666-6666-4666-8666-666666666662','enterprise','evidence',
  now()+interval '1 hour')
ON CONFLICT (id) DO NOTHING;
