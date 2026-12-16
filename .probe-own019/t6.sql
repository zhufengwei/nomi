UPDATE upload_session SET revoked_at = now()
WHERE id = '55555555-5555-4555-8555-555555555551';
SELECT * FROM nomi_complete_upload_session(
  'OWN019_TOKEN_SESSION_ONE_aaaa',
  '11111111-1111-4111-8111-111111111111',
  repeat('a',64), 'probe/own019/one.png', 1024, 'image/png', 'one.png');
