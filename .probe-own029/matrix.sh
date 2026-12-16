#!/usr/bin/env bash
# OWN-029 negative matrix: F.4b/F.5 must fail closed for an incomplete or
# drifted E.11 writer set, and pass only for the full contract.
set -uo pipefail
CT=claude-pr8-probe
P() { docker exec -i -e PGPASSWORD=probe_mig "$CT" psql -U nomi_migration -d gnb -v ON_ERROR_STOP=1 -q "$@"; }
SU() { docker exec -i "$CT" psql -U postgres -d gnb -v ON_ERROR_STOP=1 -q "$@"; }
sigs=(
  'nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)'
  'nomi_respond_membership_invitation(uuid, uuid, boolean)'
  'nomi_revoke_membership_invitation(uuid, uuid, uuid)'
  'nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'
)
run_f4b() { tr -d '\r' < sql/f4b.sql | P >/tmp/f4b.out 2>/tmp/f4b.err; echo $?; }
run_f5() { tr -d '\r' < sql/f5.sql | P >/tmp/f5.out 2>/tmp/f5.err; echo $?; }

assert_both_fail() {
  local label=$1 want=$2 rc4 rc5 msg=''
  rc4=$(run_f4b); rc5=$(run_f5)
  [ "$rc4" -ne 0 ] || msg="${msg}F.4b accepted; "
  [ "$rc5" -ne 0 ] || msg="${msg}F.5 accepted; "
  grep -q "$want" /tmp/f4b.err || msg="${msg}F.4b: $(tail -1 /tmp/f4b.err); "
  grep -q "$want" /tmp/f5.err || msg="${msg}F.5: $(tail -1 /tmp/f5.err); "
  if [ -n "$msg" ]; then
    echo "FAIL $label (rc4=$rc4 rc5=$rc5) $msg"
  else
    echo "PASS $label (rc4=$rc4 rc5=$rc5)"
    echo "  f4b: $(grep -m1 'ERROR:' /tmp/f4b.err)"
    echo "  f5 : $(grep -m1 'ERROR:' /tmp/f5.err)"
  fi
}

assert_both_pass() {
  local label=$1 rc4 rc5
  rc4=$(run_f4b); rc5=$(run_f5)
  if [ "$rc4" -eq 0 ] && [ "$rc5" -eq 0 ]; then
    echo "PASS $label (rc4=0 rc5=0)"
  else
    echo "FAIL $label (rc4=$rc4 rc5=$rc5)"
    tail -2 /tmp/f4b.err; tail -2 /tmp/f5.err
  fi
}

mkdir -p defs
for i in 0 1 2 3; do
  P -tAc "SELECT pg_get_functiondef('public.${sigs[$i]}'::regprocedure) || ';'" > "defs/f$i.sql"
done
restore() {
  local i=$1
  tr -d '\r' < "defs/f$i.sql" | P
  P -c "REVOKE ALL ON FUNCTION public.${sigs[$i]} FROM PUBLIC"
  P -c "GRANT EXECUTE ON FUNCTION public.${sigs[$i]} TO nomi_runtime"
}

echo '== baseline full set'
assert_both_pass baseline

for i in 0 1 2 3; do
  P -c "DROP FUNCTION public.${sigs[$i]}"
  assert_both_fail "missing ${sigs[$i]}" 'E.11 writer set incomplete'
  restore "$i"
done
assert_both_pass 'restored after all four missing scenarios'

echo '== signature drift: 3-argument invite overload'
P -c "CREATE FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid'"
assert_both_fail '3-arg invite overload' 'unexpected overload'
P -c 'DROP FUNCTION public.nomi_invite_enterprise_member(uuid, uuid, uuid)'
assert_both_pass 'restored after overload'

sig=${sigs[1]}
echo '== runtime EXECUTE revoked'
P -c "REVOKE EXECUTE ON FUNCTION public.$sig FROM nomi_runtime"
assert_both_fail 'runtime EXECUTE revoked' 'runtime cannot EXECUTE E.11 writer'
P -c "GRANT EXECUTE ON FUNCTION public.$sig TO nomi_runtime"
assert_both_pass 'restored after runtime EXECUTE revoke'

echo '== PUBLIC EXECUTE granted'
P -c "GRANT EXECUTE ON FUNCTION public.$sig TO PUBLIC"
assert_both_fail 'PUBLIC EXECUTE granted' 'PUBLIC can EXECUTE E.11 writer'
P -c "REVOKE EXECUTE ON FUNCTION public.$sig FROM PUBLIC"
assert_both_pass 'restored after PUBLIC revoke'

echo '== SECURITY INVOKER'
P -c "ALTER FUNCTION public.$sig SECURITY INVOKER"
assert_both_fail 'SECURITY INVOKER' 'not SECURITY DEFINER'
P -c "ALTER FUNCTION public.$sig SECURITY DEFINER"
assert_both_pass 'restored after SECURITY DEFINER'

echo '== wrong owner'
SU -c "ALTER FUNCTION public.$sig OWNER TO nomi_maintenance"
assert_both_fail 'owned by nomi_maintenance' 'not owned by nomi_migration'
SU -c "ALTER FUNCTION public.$sig OWNER TO nomi_migration"
assert_both_pass 'restored after owner'

echo '== search_path reset'
P -c "ALTER FUNCTION public.$sig RESET search_path"
assert_both_fail 'search_path reset' 'lacks the fixed search_path'
P -c "ALTER FUNCTION public.$sig SET search_path = pg_catalog, public"
assert_both_pass 'restored after search_path'

echo '== final full set'
assert_both_pass final
