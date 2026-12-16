-- Pre-migration audit for 0019_application_evidence.
-- Read-only. Any non-zero count blocks 0019 until reconciled.

SELECT 'review_event_cross_application_revision' AS finding, count(*) AS row_count
FROM supplier_application_review_event AS event
JOIN supplier_application_revision AS revision ON revision.id = event.revision_id
WHERE revision.application_id <> event.application_id;

SELECT 'attachment_cross_application_revision' AS finding, count(*) AS row_count
FROM supplier_application_attachment AS attachment
JOIN supplier_application_revision AS revision ON revision.id = attachment.revision_id
WHERE attachment.revision_id IS NOT NULL
  AND revision.application_id <> attachment.application_id;

SELECT 'admission_enterprise_mismatch' AS finding, count(*) AS row_count
FROM supplier_admission AS admission
JOIN supplier_application AS application ON application.id = admission.application_id
WHERE admission.enterprise_id <> application.enterprise_id;

SELECT 'admission_factory_mismatch' AS finding, count(*) AS row_count
FROM supplier_admission AS admission
JOIN supplier_application AS application ON application.id = admission.application_id
WHERE (application.application_kind = 'existing_factory'
       AND admission.factory_profile_id IS DISTINCT FROM application.target_factory_profile_id)
   OR (application.application_kind = 'new_supplier'
       AND admission.factory_profile_id IS NOT NULL);

SELECT 'applications_without_revision' AS finding, count(*) AS row_count
FROM supplier_application AS application
WHERE NOT EXISTS (
    SELECT 1 FROM supplier_application_revision AS revision
    WHERE revision.application_id = application.id
);
