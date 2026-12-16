BEGIN;
INSERT INTO upload_session
    (id, owner_kind, owner_enterprise_id, purpose, token_hash, provider_id,
     storage_key, object_sha256, byte_size, detected_mime_type, original_name,
     created_by_account_id, created_by_membership_id, product_id, expires_at)
VALUES
    ('55555555-5555-4555-8555-555555555557', 'enterprise',
     '22222222-2222-4222-8222-222222222222', 'product_image',
     encode(sha256(convert_to('OWN019_TOKEN_SESSION_SEVEN_ggggg', 'UTF8')), 'hex'),
     'probe_provider', 'probe/own019/seven.png', repeat('1',64), 1024,
     'image/png', 'seven.png',
     '11111111-1111-4111-8111-111111111111',
     '33333333-3333-4333-8333-333333333333',
     '44444444-4444-4444-8444-444444444444', now() + interval '1 hour');
SELECT pg_sleep(5);
ROLLBACK;
