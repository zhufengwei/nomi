SELECT 'first' AS phase, asset_id, version_id, scan_job_id, attachment_id, purpose
FROM nomi_complete_upload_session(
  'OWN019_TOKEN_SESSION_ONE_aaaa',
  '11111111-1111-4111-8111-111111111111',
  repeat('a',64), 'probe/own019/one.png', 1024, 'image/png', 'one.png');
SELECT 'replay' AS phase, asset_id, version_id, scan_job_id, attachment_id, purpose
FROM nomi_complete_upload_session(
  'OWN019_TOKEN_SESSION_ONE_aaaa',
  '11111111-1111-4111-8111-111111111111',
  repeat('a',64), 'probe/own019/one.png', 1024, 'image/png', 'one.png');
SELECT 'counts' AS phase,
  (SELECT count(*) FROM file_asset) AS assets,
  (SELECT count(*) FROM file_asset_version) AS versions,
  (SELECT count(*) FROM supplier_attachment_scan_job) AS jobs;
