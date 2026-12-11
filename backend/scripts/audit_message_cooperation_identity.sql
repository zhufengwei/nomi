-- Pre-migration audit for 0016_message_identity.
-- Read-only. Any non-zero blocker count stops 0016 until rows are reconciled.
-- Membership episodes are matched at the event time (conversation creation,
-- message creation, read time, cooperation acceptance), never by "current
-- active" preference or an arbitrary DISTINCT ON.

-- 1. Conversation initiator candidates valid at conversation creation.
SELECT 'conversation_initiator_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT c.id, count(em.id) AS candidate_count
    FROM platform_conversation AS c
    LEFT JOIN enterprise_membership AS em
      ON em.user_account_id = c.initiator_account_id
     AND em.enterprise_id = c.initiator_enterprise_id
     AND em.joined_at IS NOT NULL
     AND em.joined_at <= c.created_at
     AND (em.ended_at IS NULL OR em.ended_at > c.created_at)
    WHERE c.conversation_type <> 'system_notification'
    GROUP BY c.id
) AS candidates;

SELECT c.id AS conversation_id, c.initiator_account_id, c.initiator_enterprise_id,
       c.created_at, em.id AS candidate_membership_id, em.membership_status,
       em.joined_at, em.ended_at
FROM platform_conversation AS c
JOIN enterprise_membership AS em
  ON em.user_account_id = c.initiator_account_id
 AND em.enterprise_id = c.initiator_enterprise_id
 AND em.joined_at IS NOT NULL
 AND em.joined_at <= c.created_at
 AND (em.ended_at IS NULL OR em.ended_at > c.created_at)
WHERE c.conversation_type <> 'system_notification'
  AND (
      SELECT count(*)
      FROM enterprise_membership AS em2
      WHERE em2.user_account_id = c.initiator_account_id
        AND em2.enterprise_id = c.initiator_enterprise_id
        AND em2.joined_at IS NOT NULL
        AND em2.joined_at <= c.created_at
        AND (em2.ended_at IS NULL OR em2.ended_at > c.created_at)
  ) <> 1
ORDER BY c.id, em.joined_at, em.id;

-- 2. Message sender candidates valid at message creation.
SELECT 'user_message_sender_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT m.id, count(em.id) AS candidate_count
    FROM platform_message AS m
    LEFT JOIN enterprise_membership AS em
      ON em.user_account_id = m.sender_account_id
     AND em.enterprise_id = m.sender_enterprise_id
     AND em.joined_at IS NOT NULL
     AND em.joined_at <= m.created_at
     AND (em.ended_at IS NULL OR em.ended_at > m.created_at)
    WHERE m.sender_kind = 'user'
    GROUP BY m.id
) AS candidates;

SELECT m.id AS message_id, m.sender_account_id, m.sender_enterprise_id,
       m.created_at, em.id AS candidate_membership_id, em.membership_status,
       em.joined_at, em.ended_at
FROM platform_message AS m
JOIN enterprise_membership AS em
  ON em.user_account_id = m.sender_account_id
 AND em.enterprise_id = m.sender_enterprise_id
 AND em.joined_at IS NOT NULL
 AND em.joined_at <= m.created_at
 AND (em.ended_at IS NULL OR em.ended_at > m.created_at)
WHERE m.sender_kind = 'user'
  AND (
      SELECT count(*)
      FROM enterprise_membership AS em2
      WHERE em2.user_account_id = m.sender_account_id
        AND em2.enterprise_id = m.sender_enterprise_id
        AND em2.joined_at IS NOT NULL
        AND em2.joined_at <= m.created_at
        AND (em2.ended_at IS NULL OR em2.ended_at > m.created_at)
  ) <> 1
ORDER BY m.id, em.joined_at, em.id;

-- 3. Read state: exactly one valid membership side at last_read_at.
SELECT 'read_state_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT rs.conversation_id, rs.account_id, count(em.id) AS candidate_count
    FROM platform_conversation_read_state AS rs
    JOIN platform_conversation AS c ON c.id = rs.conversation_id
    LEFT JOIN enterprise_membership AS em
      ON em.user_account_id = rs.account_id
     AND em.enterprise_id IN (c.initiator_enterprise_id, c.recipient_enterprise_id)
     AND em.joined_at IS NOT NULL
     AND em.joined_at <= rs.last_read_at
     AND (em.ended_at IS NULL OR em.ended_at > rs.last_read_at)
    GROUP BY rs.conversation_id, rs.account_id
) AS candidates;

SELECT rs.conversation_id, rs.account_id, rs.last_read_at,
       c.initiator_enterprise_id, c.recipient_enterprise_id,
       em.id AS candidate_membership_id, em.enterprise_id AS candidate_enterprise_id,
       em.membership_status, em.joined_at, em.ended_at
FROM platform_conversation_read_state AS rs
JOIN platform_conversation AS c ON c.id = rs.conversation_id
JOIN enterprise_membership AS em
  ON em.user_account_id = rs.account_id
 AND em.enterprise_id IN (c.initiator_enterprise_id, c.recipient_enterprise_id)
 AND em.joined_at IS NOT NULL
 AND em.joined_at <= rs.last_read_at
 AND (em.ended_at IS NULL OR em.ended_at > rs.last_read_at)
WHERE (
    SELECT count(*)
    FROM enterprise_membership AS em2
    WHERE em2.user_account_id = rs.account_id
      AND em2.enterprise_id IN (c.initiator_enterprise_id, c.recipient_enterprise_id)
      AND em2.joined_at IS NOT NULL
      AND em2.joined_at <= rs.last_read_at
      AND (em2.ended_at IS NULL OR em2.ended_at > rs.last_read_at)
) <> 1
ORDER BY rs.conversation_id, rs.account_id, em.joined_at, em.id;

-- 4. Cooperation acceptor candidates valid at acceptance.
SELECT 'cooperation_acceptor_candidate_count' AS finding,
       count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
       count(*) FILTER (WHERE candidate_count = 1) AS unique_candidate,
       count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
FROM (
    SELECT ecr.id, count(em.id) AS candidate_count
    FROM enterprise_cooperation_relationship AS ecr
    LEFT JOIN enterprise_membership AS em
      ON em.user_account_id = ecr.accepted_by_account_id
     AND em.enterprise_id = ecr.recipient_enterprise_id
     AND em.joined_at IS NOT NULL
     AND em.joined_at <= ecr.accepted_at
     AND (em.ended_at IS NULL OR em.ended_at > ecr.accepted_at)
    GROUP BY ecr.id
) AS candidates;

SELECT ecr.id AS cooperation_id, ecr.accepted_by_account_id,
       ecr.recipient_enterprise_id, ecr.accepted_at,
       em.id AS candidate_membership_id, em.membership_status,
       em.joined_at, em.ended_at
FROM enterprise_cooperation_relationship AS ecr
JOIN enterprise_membership AS em
  ON em.user_account_id = ecr.accepted_by_account_id
 AND em.enterprise_id = ecr.recipient_enterprise_id
 AND em.joined_at IS NOT NULL
 AND em.joined_at <= ecr.accepted_at
 AND (em.ended_at IS NULL OR em.ended_at > ecr.accepted_at)
WHERE (
    SELECT count(*)
    FROM enterprise_membership AS em2
    WHERE em2.user_account_id = ecr.accepted_by_account_id
      AND em2.enterprise_id = ecr.recipient_enterprise_id
      AND em2.joined_at IS NOT NULL
      AND em2.joined_at <= ecr.accepted_at
      AND (em2.ended_at IS NULL OR em2.ended_at > ecr.accepted_at)
) <> 1
ORDER BY ecr.id, em.joined_at, em.id;

-- 5. Cross-party and source-identity checks unchanged.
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

SELECT 'cooperation_source_conversation_party_mismatch' AS finding, count(*) AS row_count
FROM enterprise_cooperation_relationship AS ecr
WHERE NOT EXISTS (
    SELECT 1 FROM platform_conversation AS c
    WHERE c.id = ecr.source_conversation_id
      AND c.initiator_enterprise_id = ecr.initiator_enterprise_id
      AND c.recipient_enterprise_id = ecr.recipient_enterprise_id
);
