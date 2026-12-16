\echo '== invite user2'
SELECT nomi_invite_enterprise_member('22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','11111111-1111-4111-8111-111111111112','editor') AS inv \gset
SELECT :'inv' AS invited_id;
\echo '== duplicate invite'
SELECT nomi_invite_enterprise_member('22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','11111111-1111-4111-8111-111111111112','editor');
\echo '== revoke invitation'
SELECT nomi_revoke_membership_invitation(:'inv','22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111');
\echo '== invite again then decline'
SELECT nomi_invite_enterprise_member('22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','11111111-1111-4111-8111-111111111112','editor') AS inv2 \gset
SELECT nomi_respond_membership_invitation(:'inv2','11111111-1111-4111-8111-111111111112',false);
\echo '== invite third then accept'
SELECT nomi_invite_enterprise_member('22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','11111111-1111-4111-8111-111111111112','editor') AS inv3 \gset
SELECT nomi_respond_membership_invitation(:'inv3','11111111-1111-4111-8111-111111111112',true);
\echo '== update accepted member to viewer'
SELECT nomi_update_enterprise_member(:'inv3','22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','viewer',NULL);
\echo '== admin self-promote'
SELECT nomi_update_enterprise_member('33333333-3333-4333-8333-333333333333','22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111113','owner','active');
\echo '== admin invites admin'
SELECT nomi_invite_enterprise_member('22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111113','11111111-1111-4111-8111-111111111114','admin');
\echo '== cross-tenant invite'
SELECT nomi_invite_enterprise_member('22222222-2222-4222-8222-222222222223','11111111-1111-4111-8111-111111111111','11111111-1111-4111-8111-111111111112','editor');
\echo '== events'
SELECT action, count(*) FROM enterprise_membership_event GROUP BY action ORDER BY action;
