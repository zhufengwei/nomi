-- GAPS-002 / G-06 G-10 fixture — isolated wb_realapi_test ONLY.
-- Covers every attachment_status and scan_status enum value, plus a dual-state
-- conflict (rejected + infected) for priority assertion. Assertions via REAL HTTP.
\set ON_ERROR_STOP on
BEGIN;

-- 8 fresh assets/versions/attachments; all owned by enterprise A application.
INSERT INTO file_asset (id, storage_key, original_name, mime_type, byte_size, uploaded_by_account_id, ownership_scope, visibility)
SELECT CAST(v.id AS uuid), v.key, v.name, 'image/png', 1024, u.id, 'enterprise_owned', 'private'
FROM user_account u,
 (VALUES
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd1','wb-g06/not-scanned.png','not-scanned.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd2','wb-g06/error.png','error.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd3','wb-g06/pending-validation.png','pending-validation.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd4','wb-g06/deleted.png','deleted.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd5','wb-g06/legacy-unverified.png','legacy-unverified.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd6','wb-g06/available-infected.png','available-infected.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd7','wb-g06/dual-conflict.png','dual-conflict.png'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd8','wb-g06/not-scanned-rejected.png','not-scanned-rejected.png')
 ) AS v(id,key,name)
WHERE u.email='supadmin@wb-realapi-test.invalid';

INSERT INTO file_asset_version (id, file_asset_id, version_no, storage_key, byte_size)
VALUES
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde1','cccccccc-cccc-4ccc-8ccc-ccccccccccd1',1,'wb-g06/not-scanned-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde2','cccccccc-cccc-4ccc-8ccc-ccccccccccd2',1,'wb-g06/error-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde3','cccccccc-cccc-4ccc-8ccc-ccccccccccd3',1,'wb-g06/pending-validation-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde4','cccccccc-cccc-4ccc-8ccc-ccccccccccd4',1,'wb-g06/deleted-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde5','cccccccc-cccc-4ccc-8ccc-ccccccccccd5',1,'wb-g06/legacy-unverified-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde6','cccccccc-cccc-4ccc-8ccc-ccccccccccd6',1,'wb-g06/available-infected-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde7','cccccccc-cccc-4ccc-8ccc-ccccccccccd7',1,'wb-g06/dual-conflict-v1.png',1024),
 ('dddddddd-dddd-4ddd-8ddd-dddddddddde8','cccccccc-cccc-4ccc-8ccc-ccccccccccd8',1,'wb-g06/not-scanned-rejected-v1.png',1024);

INSERT INTO supplier_application_attachment
 (application_id, step_code, storage_key, file_name, mime_type, file_size_bytes,
  uploaded_by_account_id, file_asset_id, file_asset_version_id,
  attachment_category, attachment_status, declared_mime_type, detected_mime_type, scan_status)
SELECT 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb','products', v.key, v.name, 'image/png', 1024,
       u.id, CAST(v.fa AS uuid), CAST(v.fv AS uuid), 'product_image', v.astatus, 'image/png','image/png', v.sstatus
FROM user_account u,
 (VALUES
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd1','dddddddd-dddd-4ddd-8ddd-dddddddddde1','wb-g06/not-scanned.png','not-scanned.png','available','not_scanned'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd2','dddddddd-dddd-4ddd-8ddd-dddddddddde2','wb-g06/error.png','error.png','available','error'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd3','dddddddd-dddd-4ddd-8ddd-dddddddddde3','wb-g06/pending-validation.png','pending-validation.png','pending_validation','clean'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd4','dddddddd-dddd-4ddd-8ddd-dddddddddde4','wb-g06/deleted.png','deleted.png','deleted','clean'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd5','dddddddd-dddd-4ddd-8ddd-dddddddddde5','wb-g06/legacy-unverified.png','legacy-unverified.png','legacy_unverified','clean'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd6','dddddddd-dddd-4ddd-8ddd-dddddddddde6','wb-g06/available-infected.png','available-infected.png','available','infected'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd7','dddddddd-dddd-4ddd-8ddd-dddddddddde7','wb-g06/dual-conflict.png','dual-conflict.png','rejected','infected'),
  ('cccccccc-cccc-4ccc-8ccc-ccccccccccd8','dddddddd-dddd-4ddd-8ddd-dddddddddde8','wb-g06/not-scanned-rejected.png','not-scanned-rejected.png','rejected','not_scanned')
 ) AS v(fa,fv,key,name,astatus,sstatus)
WHERE u.email='supadmin@wb-realapi-test.invalid';

COMMIT;
