\set ON_ERROR_STOP on

-- Run only after the intended first operator has completed a verified OIDC login.
-- Example:
-- psql "$DATABASE_URL" -v identity_provider='nomi-oidc' -v subject_id='OIDC_SUBJECT' \
--   -f backend/scripts/bootstrap_first_platform_operator.sql

SELECT
  CASE WHEN count(*) = 1 THEN 'true' ELSE 'false' END AS account_found,
  min(id::text) AS operator_id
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

SELECT set_config('nomi.bootstrap.operator_id', :'operator_id', false);

BEGIN;
DO $bootstrap$
DECLARE
  v_operator_id uuid := current_setting('nomi.bootstrap.operator_id')::uuid;
  v_role_id uuid;
  v_assignment_id uuid;
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM user_account
    WHERE id=v_operator_id AND account_status='active'
  ) THEN
    RAISE EXCEPTION 'Bootstrap stopped: operator account is no longer active';
  END IF;

  IF EXISTS (
    SELECT 1 FROM user_platform_role WHERE assignment_status='active'
  ) THEN
    RAISE EXCEPTION 'Bootstrap stopped: an active platform role assignment already exists';
  END IF;

  SELECT id INTO v_role_id
  FROM platform_role
  WHERE role_code='platform_access_manager' AND role_status='active';

  IF v_role_id IS NULL THEN
    RAISE EXCEPTION 'Bootstrap stopped: platform_access_manager role is missing or disabled';
  END IF;

  INSERT INTO user_platform_role
    (user_account_id,role_id,scope_type,assignment_status,assigned_by_account_id)
  VALUES
    (v_operator_id,v_role_id,'global','active',v_operator_id)
  RETURNING id INTO v_assignment_id;

  INSERT INTO platform_audit_event
    (actor_account_id,actor_type,action,resource_type,resource_id,outcome,request_id,metadata)
  VALUES
    (
      v_operator_id,
      'bootstrap_operator',
      'platform_access.bootstrap_first_operator',
      'user_platform_role',
      v_assignment_id,
      'success',
      'out-of-band-bootstrap',
      jsonb_build_object('role_code','platform_access_manager','bootstrap_method','manual_psql')
    );
END
$bootstrap$;
COMMIT;
