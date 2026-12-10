-- Pre-migration audit for 0020_claim_evidence.
-- Read-only. Any non-zero blocker count must be reconciled before 0020.

SELECT 'claim_attachment_cross_request_revision' AS finding, count(*) AS row_count
FROM claim_attachment AS attachment
JOIN factory_claim_revision AS revision ON revision.id = attachment.revision_id
WHERE attachment.revision_id IS NOT NULL
  AND revision.claim_request_id <> attachment.claim_request_id;

SELECT 'claim_review_event_cross_request_revision' AS finding, count(*) AS row_count
FROM factory_claim_review_event AS event
JOIN factory_claim_revision AS revision ON revision.id = event.revision_id
WHERE revision.claim_request_id <> event.claim_request_id;

SELECT 'approved_claim_without_relation_identity' AS finding, count(*) AS row_count
FROM enterprise_claim_request AS claim
WHERE claim.status = 'approved'
  AND NOT EXISTS (
      SELECT 1
      FROM enterprise_factory_relation AS relation
      WHERE relation.enterprise_id = claim.enterprise_id
        AND relation.factory_profile_id = claim.factory_profile_id
        AND relation.relation_type = claim.requested_relation_type
  );

SELECT 'approved_claim_without_enterprise' AS finding, count(*) AS row_count
FROM enterprise_claim_request
WHERE status = 'approved' AND enterprise_id IS NULL;

SELECT 'claims_without_revision' AS finding, count(*) AS row_count
FROM enterprise_claim_request AS claim
WHERE NOT EXISTS (
    SELECT 1 FROM factory_claim_revision AS revision
    WHERE revision.claim_request_id = claim.id
);
