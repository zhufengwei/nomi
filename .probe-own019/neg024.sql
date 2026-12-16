\echo '== runtime INSERT membership'
INSERT INTO enterprise_membership (user_account_id, enterprise_id, membership_role, membership_status, invited_by)
VALUES ('11111111-1111-4111-8111-111111111112','22222222-2222-4222-8222-222222222222','editor','invited','11111111-1111-4111-8111-111111111111');
\echo '== runtime UPDATE role'
UPDATE enterprise_membership SET membership_role='owner' WHERE id='33333333-3333-4333-8333-333333333333';
\echo '== runtime UPDATE column status'
UPDATE enterprise_membership SET membership_status='revoked' WHERE id='33333333-3333-4333-8333-333333333333';
\echo '== runtime DELETE membership'
DELETE FROM enterprise_membership WHERE id='33333333-3333-4333-8333-333333333333';
\echo '== runtime INSERT event'
INSERT INTO enterprise_membership_event (enterprise_id, membership_id, target_account_id, actor_account_id, action, new_role, new_status)
VALUES ('22222222-2222-4222-8222-222222222222','33333333-3333-4333-8333-333333333333','11111111-1111-4111-8111-111111111113','11111111-1111-4111-8111-111111111113','role_changed','owner','active');
\echo '== runtime SELECT membership (allowed)'
SELECT count(*) FROM enterprise_membership;
