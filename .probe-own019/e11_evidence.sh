#!/usr/bin/env bash
set -uo pipefail
P() { psql -h localhost -U nomi_migration -d gnb -v ON_ERROR_STOP=1 "$@"; }
create_all() {
  P <<'SQL' >/dev/null
CREATE OR REPLACE FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
CREATE OR REPLACE FUNCTION public.nomi_respond_membership_invitation(uuid, uuid, boolean) RETURNS text LANGUAGE sql AS 'SELECT NULL::text';
CREATE OR REPLACE FUNCTION public.nomi_revoke_membership_invitation(uuid, uuid, uuid) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
CREATE OR REPLACE FUNCTION public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
SQL
}
priv() {
  P -tAc "select has_table_privilege('nomi_runtime','enterprise_membership','SELECT'), has_table_privilege('nomi_runtime','enterprise_membership','INSERT'), has_table_privilege('nomi_runtime','enterprise_membership','UPDATE'), has_table_privilege('nomi_runtime','enterprise_membership','DELETE'), has_any_column_privilege('nomi_runtime','enterprise_membership','UPDATE'), has_table_privilege('nomi_runtime','enterprise_membership_event','INSERT')"
}
run_grant() { P -f /tmp/grants-new.sql >/dev/null 2>&1; echo "grant rc=$?"; }

echo "== scenario full-set"
create_all; run_grant; echo -n "priv: "; priv
echo "== helper"; P -tAc "select nomi_membership_writers_complete()"
for f in \
  'nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)' \
  'nomi_respond_membership_invitation(uuid, uuid, boolean)' \
  'nomi_revoke_membership_invitation(uuid, uuid, uuid)' \
  'nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'; do
  echo "== scenario missing $f"
  P -c "DROP FUNCTION public.$f" >/dev/null
  run_grant; echo -n "priv: "; priv; echo -n "complete: "; P -tAc "select nomi_membership_writers_complete()"
  create_all
done
echo "== scenario signature drift"
P -c 'DROP FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)' >/dev/null
P -c "CREATE FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid'" >/dev/null
run_grant; echo -n "priv: "; priv; echo -n "complete: "; P -tAc "select nomi_membership_writers_complete()"
P -c 'DROP FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid)' >/dev/null
create_all
echo "== scenario restored full-set"
run_grant; echo -n "priv: "; priv
echo "== scenario idempotent rerun"
run_grant; run_grant; echo -n "priv: "; priv
echo "== scenario missing event table not required, helper only checks four writers"
P -tAc "select nomi_membership_writers_complete()"
