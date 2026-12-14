\set ON_ERROR_STOP on

-- Grant the platform console role to one already-provisioned active account.
-- This is an out-of-band, audited DBA action; it is not exposed as an HTTP
-- endpoint. Run only after the intended operator has completed a verified
-- OIDC login.
--
-- Example:
-- psql "$DATABASE_URL" \
--   -v identity_provider='nomi_oidc' \
--   -v subject_id='OIDC_SUBJECT' \
--   -v assigned_by_id='ASSIGNING_ACCOUNT_UUID' \
--   -f backend/scripts/bootstrap_platform_admin.sql

SELECT
  CASE WHEN count(*) = 1 THEN 'true' ELSE 'false' END AS account_found,
  min(id::text) AS target_id
FROM user_account
WHERE identity_provider = :'identity_provider'
  AND subject_id = :'subject_id'
  AND account_status = 'active'
\gset

\if :account_found
\else
  \echo 'Bootstrap stopped: exactly one active account for this provider/subject is required.'
  \quit 3
\endif

SELECT set_config('nomi.bootstrap.target_id', :'target_id', false);
SELECT set_config('nomi.bootstrap.assigned_by', :'assigned_by_id', false);

BEGIN;
DO $bootstrap$
DECLARE
  v_target_id uuid := current_setting('nomi.bootstrap.target_id')::uuid;
  v_assigned_by uuid := current_setting('nomi.bootstrap.assigned_by')::uuid;
  v_role_id uuid;
  v_assignment_id uuid;
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM user_account WHERE id = v_target_id AND account_status = 'active'
  ) THEN
    RAISE EXCEPTION 'Bootstrap stopped: target account is not active';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM user_account WHERE id = v_assigned_by AND account_status = 'active'
  ) THEN
    RAISE EXCEPTION 'Bootstrap stopped: assigning account is not active';
  END IF;

  SELECT id INTO v_role_id
  FROM platform_role
  WHERE role_code = 'platform_admin' AND role_status = 'active';

  IF v_role_id IS NULL THEN
    RAISE EXCEPTION 'Bootstrap stopped: platform_admin role is missing or disabled';
  END IF;

  IF EXISTS (
    SELECT 1 FROM user_platform_role
    WHERE user_account_id = v_target_id
      AND role_id = v_role_id
      AND assignment_status = 'active'
      AND (expires_at IS NULL OR expires_at > now())
  ) THEN
    RAISE EXCEPTION 'Bootstrap stopped: target already has an active platform_admin grant';
  END IF;

  INSERT INTO user_platform_role
    (user_account_id, role_id, scope_type, assignment_status, assigned_by_account_id)
  VALUES
    (v_target_id, v_role_id, 'global', 'active', v_assigned_by)
  RETURNING id INTO v_assignment_id;

  INSERT INTO platform_audit_event
    (actor_account_id, actor_type, action, resource_type, resource_id, outcome,
     request_id, metadata)
  VALUES
    (
      v_assigned_by,
      'bootstrap_operator',
      'platform_access.bootstrap_platform_admin',
      'user_platform_role',
      v_assignment_id,
      'success',
      'out-of-band-bootstrap',
      jsonb_build_object(
        'role_code', 'platform_admin',
        'target_user_account_id', v_target_id,
        'bootstrap_method', 'manual_psql'
      )
    );
END
$bootstrap$;
COMMIT;
