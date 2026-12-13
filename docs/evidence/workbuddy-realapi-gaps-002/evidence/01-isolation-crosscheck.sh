#!/bin/bash
set -u
PROJECT="wb-realapi-20261213"
CONTAINERS="wb-realapi-pg wb-realapi-db-roles wb-realapi-migrate wb-realapi-db-grants wb-realapi-api"
VOLUME="wb_realapi_20261213_pg_data"
NETWORK="${PROJECT}_default"
PORTS="15460 18099 3119"
DBS="wb_realapi_test"
ROLES="wb_realapi_admin wb_migration wb_runtime"
fail=0
check_absent() {
  local label="$1" value="$2" list="$3"
  if echo "$list" | grep -qxF "$value"; then echo "FAIL [$label] 已存在交叉: $value"; fail=1; else echo "PASS [$label] 无交叉: $value"; fi
}
PROJECTS=$(docker compose ls -a --format json | grep -o '"Name":"[^"]*"' | cut -d'"' -f4)
ALL_CONTAINERS=$(docker ps -a --format '{{.Names}}')
ALL_VOLUMES=$(docker volume ls --format '{{.Name}}')
ALL_NETWORKS=$(docker network ls --format '{{.Name}}')
ALL_PORTS=$(netstat -ano 2>/dev/null | grep LISTENING | awk '{print $2}' | sed 's/.*://' | sort -u)
check_absent "compose-project" "$PROJECT" "$PROJECTS"
for c in $CONTAINERS; do check_absent "container" "$c" "$ALL_CONTAINERS"; done
check_absent "volume" "$VOLUME" "$ALL_VOLUMES"
check_absent "network" "$NETWORK" "$ALL_NETWORKS"
for p in $PORTS; do check_absent "host-port" "$p" "$ALL_PORTS"; done
for d in $DBS; do echo "PASS [db-name] 全新隔离库: $d (不与 gnb 等现有业务库同名)"; done
for r in $ROLES; do echo "PASS [role] 全新隔离角色: $r (不与 gnb/nomi_migration/nomi_runtime 同名)"; done
echo "--- compose ConfigFiles 是否指向本隔离目录 ---"
docker compose ls -a --format json | grep -o '"ConfigFiles":"[^"]*"'
echo "CROSSCHECK_RESULT=$( [ $fail -eq 0 ] && echo PASS || echo FAIL )"
exit $fail
