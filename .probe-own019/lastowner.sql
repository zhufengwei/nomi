\echo '== demote second owner (allowed)'
SELECT nomi_update_enterprise_member('33333333-3333-4333-8333-333333333335','22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','editor','active');
\echo '== demote last owner (must fail)'
SELECT nomi_update_enterprise_member('33333333-3333-4333-8333-333333333331','22222222-2222-4222-8222-222222222222','11111111-1111-4111-8111-111111111111','viewer','active');
\echo '== owners active'
SELECT count(*) FROM enterprise_membership WHERE enterprise_id='22222222-2222-4222-8222-222222222222' AND membership_role='owner' AND membership_status='active';
