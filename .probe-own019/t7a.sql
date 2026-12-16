BEGIN;
SELECT 'A' AS caller, asset_id, version_id FROM nomi_complete_upload_session(
  'OWN019_TOKEN_SESSION_SIX_fffff',
  '11111111-1111-4111-8111-111111111111',
  repeat('f',64), 'probe/own019/six.png', 1024, 'image/png', 'six.png');
SELECT pg_sleep(5);
COMMIT;
