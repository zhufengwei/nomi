-- Pre-migration audit for 0016_message_identity.
-- Read-only. Any non-zero count blocks 0016 until the rows are reconciled.
-- Uses only columns that exist at revision 0015.

SELECT 'conversation_initiator_without_membership' AS finding, count(*) AS row_count
FROM platform_conversation AS c
WHERE c.conversation_type <> 'system_notification'
  AND NOT EXISTS (
      SELECT 1 FROM enterprise_membership AS em
      WHERE em.user_account_id = c.initiator_account_id
        AND em.enterprise_id = c.initiator_enterprise_id
  );

SELECT 'user_message_sender_without_membership' AS finding, count(*) AS row_count
FROM platform_message AS m
WHERE m.sender_kind = 'user'
  AND NOT EXISTS (
      SELECT 1 FROM enterprise_membership AS em
      WHERE em.user_account_id = m.sender_account_id
        AND em.enterprise_id = m.sender_enterprise_id
  );

SELECT 'message_sender_not_conversation_party' AS finding, count(*) AS row_count
FROM platform_message AS m
JOIN platform_conversation AS c ON c.id = m.conversation_id
WHERE m.sender_kind = 'user'
  AND m.sender_enterprise_id NOT IN (
      c.initiator_enterprise_id,
      c.recipient_enterprise_id
  );

SELECT 'read_state_account_not_conversation_party' AS finding, count(*) AS row_count
FROM platform_conversation_read_state AS rs
JOIN platform_conversation AS c ON c.id = rs.conversation_id
WHERE NOT EXISTS (
    SELECT 1 FROM enterprise_membership AS em
    WHERE em.user_account_id = rs.account_id
      AND em.enterprise_id IN (
          c.initiator_enterprise_id,
          c.recipient_enterprise_id
      )
);

SELECT 'cooperation_acceptor_not_recipient_member' AS finding, count(*) AS row_count
FROM enterprise_cooperation_relationship AS ecr
WHERE NOT EXISTS (
    SELECT 1 FROM enterprise_membership AS em
    WHERE em.user_account_id = ecr.accepted_by_account_id
      AND em.enterprise_id = ecr.recipient_enterprise_id
);

SELECT 'cooperation_source_conversation_party_mismatch' AS finding, count(*) AS row_count
FROM enterprise_cooperation_relationship AS ecr
WHERE NOT EXISTS (
    SELECT 1 FROM platform_conversation AS c
    WHERE c.id = ecr.source_conversation_id
      AND c.initiator_enterprise_id = ecr.initiator_enterprise_id
      AND c.recipient_enterprise_id = ecr.recipient_enterprise_id
);
