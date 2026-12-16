BEGIN;
SELECT 'A' AS caller, asset_id, version_id, scan_job_id FROM nomi_complete_upload_session(
  'OWN019_TOKEN_SESSION_FIVE_eeee',
  '11111111-1111-4111-8111-111111111111',
  repeat('e',64), 'probe/own019/five.png', 1024, 'image/png', 'five.png');
SELECT pg_sleep(3);
COMMIT;
