-- OWN-019 disposable PG16 probe seed.
-- Fixed UUIDs keep the assertions readable; nothing here leaves the container.
INSERT INTO user_account (id, identity_provider, subject_id)
VALUES ('11111111-1111-4111-8111-111111111111', 'probe', 'own019-user-1')
ON CONFLICT (id) DO NOTHING;
INSERT INTO user_account (id, identity_provider, subject_id)
VALUES ('11111111-1111-4111-8111-111111111112', 'probe', 'own019-user-2')
ON CONFLICT (id) DO NOTHING;

INSERT INTO enterprise (id, legal_name, country_code)
VALUES ('22222222-2222-4222-8222-222222222222', 'OWN019 Probe Enterprise', 'CN')
ON CONFLICT (id) DO NOTHING;

INSERT INTO enterprise_membership
    (id, user_account_id, enterprise_id, membership_role, membership_status, joined_at)
VALUES ('33333333-3333-4333-8333-333333333333',
        '11111111-1111-4111-8111-111111111111',
        '22222222-2222-4222-8222-222222222222',
        'owner', 'active', now())
ON CONFLICT (id) DO NOTHING;

-- Second writer used for downgrade tests, so the enterprise keeps an owner.
INSERT INTO enterprise_membership
    (id, user_account_id, enterprise_id, membership_role, membership_status, joined_at)
VALUES ('33333333-3333-4333-8333-333333333334',
        '11111111-1111-4111-8111-111111111112',
        '22222222-2222-4222-8222-222222222222',
        'editor', 'active', now())
ON CONFLICT (id) DO NOTHING;

INSERT INTO product (id, enterprise_id, product_name)
VALUES ('44444444-4444-4444-8444-444444444444',
        '22222222-2222-4222-8222-222222222222', 'OWN019 Probe Product')
ON CONFLICT (id) DO NOTHING;

-- Sessions: S1 happy path, S2 revocation-before-completion, S3 expired,
-- S4 viewer downgrade, S5 concurrent duplicate, S6 creation-race.
INSERT INTO upload_session
    (id, owner_kind, owner_enterprise_id, purpose, token_hash, provider_id,
     storage_key, object_sha256, byte_size, detected_mime_type, original_name,
     created_by_account_id, created_by_membership_id, product_id, expires_at)
VALUES
    ('55555555-5555-4555-8555-555555555551', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_ONE_aaaa', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/one.png', repeat('a', 64), 1024,
     'image/png', 'one.png',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-333333333333',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour'),
    ('55555555-5555-4555-8555-555555555552', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_TWO_bbbb', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/two.png', repeat('b', 64), 1024,
     'image/png', 'two.png',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-333333333333',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour'),
    ('55555555-5555-4555-8555-555555555553', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_THREE_cccc', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/three.png', repeat('c', 64), 1024,
     'image/png', 'three.png',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-333333333333',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour'),
    ('55555555-5555-4555-8555-555555555554', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_FOUR_dddd', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/four.png', repeat('d', 64), 1024,
     'image/png', 'four.png',
     '11111111-1111-4111-8111-111111111112',
     '33333333-3333-4333-8333-333333333334',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour'),
    ('55555555-5555-4555-8555-555555555555', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_FIVE_eeee', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/five.png', repeat('e', 64), 1024,
     'image/png', 'five.png',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-333333333333',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour'),
    ('55555555-5555-4555-8555-555555555556', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_SIX_fffff', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/six.png', repeat('f', 64), 1024,
     'image/png', 'six.png',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-333333333333',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour')
ON CONFLICT (id) DO NOTHING;

-- S3 is expired: expiry must be after creation, so move both into the past.
UPDATE upload_session
SET created_at = now() - interval '2 hours',
    expires_at = now() - interval '1 hour'
WHERE id = '55555555-5555-4555-8555-555555555553';
