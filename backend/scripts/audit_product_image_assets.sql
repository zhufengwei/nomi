-- Pre-migration audit for 0021_product_image_asset.
-- Read-only. Any non-zero blocker count must be reconciled before 0021.
-- Product images must map to one canonical file asset version through an
-- enterprise-owned, clean, available supplier application attachment of the
-- product's enterprise.

SELECT 'product_image_without_enterprise' AS finding, count(*) AS row_count
FROM product_image AS image
LEFT JOIN product AS product ON product.id = image.product_id
WHERE product.enterprise_id IS NULL;

SELECT 'product_image_storage_key_not_a_file_version' AS finding, count(*) AS row_count
FROM product_image AS image
WHERE NOT EXISTS (
    SELECT 1
    FROM file_asset_version AS version
    WHERE version.storage_key = image.storage_key
);

SELECT 'product_image_storage_key_ambiguous' AS finding, count(*) AS row_count
FROM product_image AS image
WHERE (
    SELECT count(*)
    FROM file_asset_version AS version
    WHERE version.storage_key = image.storage_key
) <> 1;

SELECT 'product_image_asset_not_enterprise_owned' AS finding, count(*) AS row_count
FROM product_image AS image
JOIN file_asset_version AS version ON version.storage_key = image.storage_key
JOIN file_asset AS asset ON asset.id = version.file_asset_id
WHERE asset.ownership_scope <> 'enterprise_owned'
   OR asset.archived_at IS NOT NULL;

SELECT 'product_image_without_clean_attachment' AS finding, count(*) AS row_count
FROM product_image AS image
JOIN product AS product ON product.id = image.product_id
JOIN file_asset_version AS version ON version.storage_key = image.storage_key
WHERE NOT EXISTS (
    SELECT 1
    FROM supplier_application_attachment AS attachment
    JOIN supplier_application AS application
      ON application.id = attachment.application_id
    WHERE attachment.file_asset_id = version.file_asset_id
      AND attachment.file_asset_version_id = version.id
      AND application.enterprise_id = product.enterprise_id
      AND attachment.detected_mime_type IN ('image/jpeg', 'image/png')
      AND attachment.attachment_status = 'available'
      AND attachment.scan_status = 'clean'
      AND attachment.deleted_at IS NULL
);

SELECT 'product_image_storage_key_mismatch' AS finding, count(*) AS row_count
FROM product_image AS image
JOIN file_asset_version AS version
  ON version.id = image.file_asset_version_id
WHERE version.storage_key <> image.storage_key;

SELECT image.id AS product_image_id,
       image.file_asset_version_id,
       image.storage_key AS product_image_storage_key,
       version.storage_key AS version_storage_key
FROM product_image AS image
JOIN file_asset_version AS version
  ON version.id = image.file_asset_version_id
WHERE version.storage_key <> image.storage_key
ORDER BY image.id;

SELECT 'product_image_file_asset_duplicate' AS finding, count(*) AS row_count
FROM (
    SELECT file_asset_id
    FROM product_image
    GROUP BY file_asset_id
    HAVING count(*) > 1
) AS duplicates;

SELECT image.file_asset_id,
       image.id AS product_image_id,
       image.product_id,
       image.storage_key,
       image.created_at
FROM product_image AS image
WHERE image.file_asset_id IS NOT NULL
  AND (
      SELECT count(*)
      FROM product_image AS image2
      WHERE image2.file_asset_id = image.file_asset_id
  ) > 1
ORDER BY image.file_asset_id, image.created_at, image.id;

SELECT 'product_image_cross_enterprise_product' AS finding, count(*) AS row_count
FROM product_image AS image
JOIN product AS product ON product.id = image.product_id
JOIN file_asset_version AS version ON version.storage_key = image.storage_key
WHERE NOT EXISTS (
    SELECT 1
    FROM supplier_application_attachment AS attachment
    JOIN supplier_application AS application
      ON application.id = attachment.application_id
    WHERE attachment.file_asset_id = version.file_asset_id
      AND attachment.file_asset_version_id = version.id
      AND application.enterprise_id = product.enterprise_id
);
