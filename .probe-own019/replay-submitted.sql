\echo '== applicant replay after submit'
SELECT * FROM nomi_complete_upload_session('OWN024_TOKEN_APPLICANT_bbbbb',
 '11111111-1111-4111-8111-111111111116', repeat('b',64),
 'probe/own024/applicant.pdf',2048,'application/pdf','applicant.pdf');
\echo '== enterprise application replay after submit'
SELECT * FROM nomi_complete_upload_session('OWN024_TOKEN_ENTERPRISE_ccccc',
 '11111111-1111-4111-8111-111111111111', repeat('c',64),
 'probe/own024/enterprise.pdf',2048,'application/pdf','enterprise.pdf');
