set -euo pipefail
psql_cli() {
  docker compose --env-file .env.example exec -T postgres psql -U nomi_migration -d gnb -v ON_ERROR_STOP=1 "$@"
}
create_writers() {
  psql_cli <<'SQL'
CREATE OR REPLACE FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)
RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
CREATE OR REPLACE FUNCTION public.nomi_respond_membership_invitation(uuid, uuid, boolean)
RETURNS text LANGUAGE sql AS 'SELECT NULL::text';
CREATE OR REPLACE FUNCTION public.nomi_revoke_membership_invitation(uuid, uuid, uuid)
RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
CREATE OR REPLACE FUNCTION public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)
RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
SQL
}
drop_writers() {
  psql_cli -c 'DROP FUNCTION IF EXISTS public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)'
  psql_cli -c 'DROP FUNCTION IF EXISTS public.nomi_respond_membership_invitation(uuid, uuid, boolean)'
  psql_cli -c 'DROP FUNCTION IF EXISTS public.nomi_revoke_membership_invitation(uuid, uuid, uuid)'
  psql_cli -c 'DROP FUNCTION IF EXISTS public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'
}
run_grants() {
  psql_cli < backend/scripts/grant_runtime_role.sql
}
assert_hardened() {
  psql_cli <<'SQL'
DO $$
BEGIN
  IF NOT has_table_privilege('nomi_runtime', 'enterprise_membership', 'SELECT') THEN
    RAISE EXCEPTION 'runtime lost enterprise_membership SELECT';
  END IF;
  IF has_table_privilege('nomi_runtime', 'enterprise_membership', 'INSERT')
     OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
     OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'DELETE')
     OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'TRUNCATE')
     OR has_any_column_privilege('nomi_runtime', 'enterprise_membership', 'INSERT')
     OR has_any_column_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
  THEN
    RAISE EXCEPTION 'runtime regained direct enterprise_membership DML';
  END IF;
  IF to_regclass('public.enterprise_membership_event') IS NOT NULL THEN
    IF has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'TRUNCATE')
       OR has_any_column_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
       OR has_any_column_privilege('nomi_runtime', 'enterprise_membership_event', 'UPDATE')
    THEN
      RAISE EXCEPTION 'runtime can forge enterprise_membership_event rows';
    END IF;
  END IF;
END $$;
SQL
}
assert_legacy() {
  psql_cli <<'SQL'
DO $$
BEGIN
  IF NOT has_table_privilege('nomi_runtime', 'enterprise_membership', 'INSERT') THEN
    RAISE EXCEPTION 'incomplete writer set must keep legacy INSERT';
  END IF;
  IF NOT has_table_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
     OR NOT has_table_privilege('nomi_runtime', 'enterprise_membership', 'DELETE')
  THEN
    RAISE EXCEPTION 'incomplete writer set must keep legacy UPDATE/DELETE';
  END IF;
  IF to_regclass('public.enterprise_membership_event') IS NOT NULL
     AND NOT has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
  THEN
    RAISE EXCEPTION 'incomplete writer set must keep legacy event INSERT';
  END IF;
END $$;
SQL
}
create_writers
run_grants
assert_hardened
for target in \
  'nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)' \
  'nomi_respond_membership_invitation(uuid, uuid, boolean)' \
  'nomi_revoke_membership_invitation(uuid, uuid, uuid)' \
  'nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'
do
  psql_cli -c "DROP FUNCTION public.${target}"
  run_grants
  assert_legacy
  create_writers
done
psql_cli -c 'DROP FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)'
psql_cli -c "CREATE FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid'"
run_grants
assert_legacy
psql_cli -c 'DROP FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid)'
create_writers
run_grants
assert_hardened
run_grants
assert_hardened
psql_cli -c 'GRANT INSERT ON enterprise_membership TO nomi_runtime'
if psql_cli <<'SQL'
DO $$
BEGIN
  IF has_table_privilege('nomi_runtime', 'enterprise_membership', 'INSERT') THEN
    RAISE EXCEPTION 'over-grant detected';
  END IF;
END $$;
SQL
then
  echo 'enterprise_membership ACL gate failed to detect an over-grant' >&2
  exit 1
fi
psql_cli -c 'REVOKE INSERT ON enterprise_membership FROM nomi_runtime'
drop_writers
psql_cli -c 'DROP FUNCTION IF EXISTS public.nomi_membership_writers_complete()'
