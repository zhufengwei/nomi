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

SELECT 'approved_claim_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT claim.id, count(relation.id) AS candidate_count
    FROM enterprise_claim_request AS claim
    LEFT JOIN enterprise_factory_relation AS relation
      ON relation.enterprise_id = claim.enterprise_id
     AND relation.factory_profile_id = claim.factory_profile_id
     AND relation.relation_type = claim.requested_relation_type
    WHERE claim.status = 'approved'
    GROUP BY claim.id
) AS candidates;

SELECT claim.id AS claim_id,
       claim.enterprise_id,
       claim.factory_profile_id,
       claim.requested_relation_type,
       relation.id AS candidate_relation_id,
       relation.relation_type,
       relation.relation_status,
       relation.created_at
FROM enterprise_claim_request AS claim
JOIN enterprise_factory_relation AS relation
  ON relation.enterprise_id = claim.enterprise_id
 AND relation.factory_profile_id = claim.factory_profile_id
 AND relation.relation_type = claim.requested_relation_type
WHERE claim.status = 'approved'
  AND (
      SELECT count(*)
      FROM enterprise_factory_relation AS relation2
      WHERE relation2.enterprise_id = claim.enterprise_id
        AND relation2.factory_profile_id = claim.factory_profile_id
        AND relation2.relation_type = claim.requested_relation_type
  ) <> 1
ORDER BY claim.id, relation.created_at, relation.id;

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
