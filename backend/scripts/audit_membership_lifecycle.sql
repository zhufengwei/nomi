-- Pre-migration audit for 0018_membership_lifecycle.
-- Read-only. Non-zero blocker counts must be reconciled before 0018.

SELECT 'duplicate_pending_invitations' AS finding, count(*) AS row_count
FROM (
    SELECT user_account_id, enterprise_id
    FROM enterprise_membership
    WHERE membership_status = 'invited'
    GROUP BY user_account_id, enterprise_id
    HAVING count(*) > 1
) AS duplicates;

SELECT 'invalid_membership_status_times' AS finding, count(*) AS row_count
FROM enterprise_membership
WHERE (membership_status = 'invited'
       AND (joined_at IS NOT NULL OR ended_at IS NOT NULL))
   OR (membership_status = 'active'
       AND (joined_at IS NULL OR ended_at IS NOT NULL))
   OR (membership_status = 'suspended'
       AND joined_at IS NULL)
   OR (membership_status = 'revoked'
       AND (joined_at IS NULL AND ended_at IS NULL));

SELECT 'enterprise_without_active_owner' AS finding, count(*) AS row_count
FROM enterprise AS e
WHERE NOT EXISTS (
    SELECT 1 FROM enterprise_membership AS m
    WHERE m.enterprise_id = e.id
      AND m.membership_role = 'owner'
      AND m.membership_status = 'active'
);

SELECT 'suspended_memberships_for_timestamp_backfill' AS finding, count(*) AS row_count
FROM enterprise_membership
WHERE membership_status = 'suspended';

SELECT 'revoked_memberships_for_timestamp_backfill' AS finding, count(*) AS row_count
FROM enterprise_membership
WHERE membership_status = 'revoked';
