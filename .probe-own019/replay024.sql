\echo '== applicant first completion'
SELECT 'first' AS phase, asset_id, version_id, scan_job_id, attachment_id
FROM nomi_complete_upload_session('OWN024_TOKEN_APPLICANT_bbbbb',
 '11111111-1111-4111-8111-111111111116', repeat('b',64),
 'probe/own024/applicant.pdf',2048,'application/pdf','applicant.pdf');
\echo '== applicant replay while draft'
SELECT 'replay' AS phase, asset_id, version_id, scan_job_id, attachment_id
FROM nomi_complete_upload_session('OWN024_TOKEN_APPLICANT_bbbbb',
 '11111111-1111-4111-8111-111111111116', repeat('b',64),
 'probe/own024/applicant.pdf',2048,'application/pdf','applicant.pdf');
\echo '== enterprise application first completion'
SELECT 'first' AS phase, asset_id, version_id, scan_job_id, attachment_id
FROM nomi_complete_upload_session('OWN024_TOKEN_ENTERPRISE_ccccc',
 '11111111-1111-4111-8111-111111111111', repeat('c',64),
 'probe/own024/enterprise.pdf',2048,'application/pdf','enterprise.pdf');
\echo '== enterprise application replay while draft'
SELECT 'replay' AS phase, asset_id, version_id, scan_job_id, attachment_id
FROM nomi_complete_upload_session('OWN024_TOKEN_ENTERPRISE_ccccc',
 '11111111-1111-4111-8111-111111111111', repeat('c',64),
 'probe/own024/enterprise.pdf',2048,'application/pdf','enterprise.pdf');
\echo '== product replay control'
SELECT 'replay' AS phase, asset_id, version_id, scan_job_id
FROM nomi_complete_upload_session('OWN024_TOKEN_PRODUCT_aaaaa',
 '11111111-1111-4111-8111-111111111111', repeat('a',64),
 'probe/own024/product.png',1024,'image/png','product.png');
