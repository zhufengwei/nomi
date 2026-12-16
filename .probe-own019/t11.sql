SELECT 'revoke unconsumed session' AS step;
UPDATE upload_session SET revoked_at = now()
WHERE id = '55555555-5555-4555-8555-555555555552';
SELECT * FROM nomi_complete_upload_session(
  'OWN019_TOKEN_SESSION_TWO_bbbb',
  '11111111-1111-4111-8111-111111111111',
  repeat('b',64), 'probe/own019/two.png', 1024, 'image/png', 'two.png');
