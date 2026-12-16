BEGIN;
SELECT 'A' AS caller, asset_id, version_id, scan_job_id FROM nomi_complete_upload_session(
 'OWN024_TOKEN_PRODUCT_aaaaa','11111111-1111-4111-8111-111111111111',
 repeat('a',64),'probe/own024/product.png',1024,'image/png','product.png');
SELECT pg_sleep(5);
COMMIT;
