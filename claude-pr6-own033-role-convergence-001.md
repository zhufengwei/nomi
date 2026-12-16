## OWN-033 — 既有角色属性收敛与 runtime catalog 自检（Claude 修复报告）

**对应审查:** PR #6 #7607337181；Issue #9 AUDIT-001 NOMI-004。
**起始基线:** PR #6 HEAD `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`；base / PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。提交前重读，未漂移。
**新 HEAD:** `b1c3e156250aa2953c19c24b128875fbf69bc666`（`72abf62` 功能提交 + `b1c3e15` CI env 修复）。
**性质:** 仅 PR #6 角色 bootstrap、授权自检、两条 workflow 与部署文档；未改 PR #2/#8/main；未合并、未部署、未执行真实迁移、未改 secrets。

### 1. 根因

`postgres-init-roles.sh` 对 runtime/migration/maintenance 只做 `CREATE ROLE ... WHERE NOT EXISTS`。持久化 volume 中已存在的同名角色（历史上可能是 `SUPERUSER`、`CREATEROLE`、`BYPASSRLS` 或可 LOGIN 的 maintenance）不会被任何 `ALTER ROLE` 收敛，API 继续使用这个主体。`grant_runtime_role.sql` 只检查表 ACL，无法发现角色属性、角色继承和对象 ownership 造成的越权。

### 2. 修复

**`backend/scripts/postgres-init-roles.sh`**

创建逻辑之后无条件执行：

```sql
ALTER ROLE :"migration_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE :"runtime_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE nomi_maintenance NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
```

`ALTER` 不带 `PASSWORD`，既有凭据不轮换；新建角色仍使用部署提供的密码。`ON_ERROR_STOP` 使无法收敛的部署直接失败，不会进入授权阶段。

**`backend/scripts/grant_runtime_role.sql`**

在任何 `GRANT` 之前新增 catalog 自检，失败即中止：

- runtime 与 migration 必须存在、`LOGIN`，且无 `SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS`；
- maintenance 若存在必须 `NOLOGIN` 且无上述管理/绕过属性；
- runtime 不得直接或间接继承任何角色（`pg_has_role(..., 'MEMBER')`，覆盖间接继承）；
- runtime 不得拥有 schema、关系（表/序列/视图）、函数或数据库。

原有表 ACL、列 ACL、PUBLIC、成员写函数矩阵与 fail-closed 自检保持不变。

**CI**

- `database-schema` 新增 `Converge fresh and pre-existing hostile roles`：先用另一组角色名验证 fresh cluster；再创建同名 `SUPERUSER/CREATEROLE/BYPASSRLS` 的 runtime/migration、LOGIN 的 maintenance，运行 bootstrap，断言属性收敛、`pg_authid.rolpassword` 哈希不变、runtime/migration 用原密码可登录、maintenance 不能登录，并重复运行验证幂等。
- `compose-ci` 在测试末尾把已存在的三个角色改为 hostile 属性，`compose up --force-recreate --no-deps db-roles` 重跑 bootstrap，再跑 db-grants；断言属性收敛、密码哈希不变、maintenance 不能登录、grant 脚本自检通过。

### 3. PG16.15 本地实测（一次性容器，已删除）

`postgres:16-alpine`，bootstrap `0001–0005`（88 表）：

```text
== fresh roles (alternate names)
init rc=0
nomi_runtime_fresh   login=t super=f createdb=f createrole=f replication=f bypassrls=f
nomi_migration_fresh login=t super=f createdb=f createrole=f replication=f bypassrls=f
nomi_maintenance     login=f super=f createdb=f createrole=f replication=f bypassrls=f

== hostile roles (SUPERUSER/CREATEROLE/BYPASSRLS, known passwords)
init rc=0
nomi_runtime   login=t super=f createdb=f createrole=f replication=f bypassrls=f
nomi_migration login=t super=f createdb=f createrole=f replication=f bypassrls=f
nomi_maintenance login=f super=f createdb=f createrole=f replication=f bypassrls=f
runtime password preserved
migration password preserved
runtime login with original hostile password: ok
migration login with original hostile password: ok
maintenance login: denied
idempotent rerun rc=0, password hash still equal
```

grant 脚本自检（同一实例，bootstrap + 收敛后的角色）：

```text
baseline grant rc=0
runtime SUPERUSER                → rc=3  ERROR: role nomi_runtime has unsafe attributes
inherited role (GRANT aux)       → rc=3  ERROR: nomi_runtime inherits another role
runtime-owned table              → rc=3  ERROR: nomi_runtime owns a schema, relation, function or database
runtime-owned sequence           → rc=3  同上
runtime-owned function           → rc=3  同上
runtime-owned schema             → rc=3  同上
maintenance LOGIN                → rc=3  ERROR: nomi_maintenance must be NOLOGIN ...
每项撤销后恢复 rc=0
```

### 4. CI 结果（新 HEAD `b1c3e15`）

| 工作流 | 运行 | 结果 |
|---|---|---|
| database-schema | https://github.com/zhufengwei/nomi/actions/runs/48700195931 | success |
| Compose Configuration CI（PR） | https://github.com/zhufengwei/nomi/actions/runs/48700196086 | success |
| Compose Configuration CI（push） | https://github.com/zhufengwei/nomi/actions/runs/48700193307 | success |
| Backend CI | https://github.com/zhufengwei/nomi/actions/runs/48700195881 | success |
| Frontend CI | https://github.com/zhufengwei/nomi/actions/runs/48700195803 | success |

新步骤实际执行（非 skipped）：

- `postgres16-schema` step 8 `Converge fresh and pre-existing hostile roles` success；日志可见 fresh `CREATE ROLE`×3 / `ALTER ROLE`×3、hostile `CREATE ROLE`×2 + `ALTER ROLE`、bootstrap 重跑 `ALTER ROLE`×3、断言 DO 与幂等重跑。
- `compose-config` step 14 `Converge pre-existing hostile roles through db-roles` success；日志可见 `ALTER ROLE`×3 注入 hostile、db-roles 重跑 `ALTER ROLE`×3 后 `exited with code 0`、db-grants 自检 `DO`/`GRANT` 后 `exited with code 0`。

**CI 修复过程:** 首轮 `compose-ci` 在 hostile 步骤失败（`72abf62`）：`docker compose up --force-recreate --no-deps db-roles` 使用 `.env.example` 的默认 `POSTGRES_PASSWORD`，而测试栈以 `ci_local_password` 启动，db-roles 连接报 `password authentication failed for user "gnb"`。`b1c3e15` 为该步骤设置与启动步骤一致的 `POSTGRES_PASSWORD`/`CORS_ORIGINS` 后全部通过。

### 5. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| fresh 角色属性安全 | PASS（PG16 + CI） |
| hostile runtime/migration 属性收敛 | PASS（PG16 + CI） |
| hostile maintenance 收敛为 NOLOGIN | PASS（PG16 + CI） |
| 既有密码不轮换（哈希比较 + 原密码登录） | PASS（PG16 + CI） |
| 重复 bootstrap 幂等 | PASS（PG16 + CI） |
| grant 脚本角色属性自检 | PASS |
| runtime 角色继承自检（含间接） | PASS |
| runtime schema/table/sequence/function/database ownership 自检 | PASS |
| 两条 workflow 覆盖 fresh + hostile | PASS |
| PR #6 四条 CI | PASS（最终 HEAD） |
| PR #8 rebase / PR #2 代码 | 未做（不属于本任务） |
| HTTP/API/E2E、真实迁移/部署 | NOT RUN |

### 6. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读 = `f5d6c63` | PASS |
| 仅改 PR #6 脚本/CI/文档 | PASS |
| 未改 PR #2、PR #8、main | PASS |
| 未合并、未部署、未连真实库、未改 secrets | PASS |
| 探针容器已删除 | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |

**结论:** OWN-033 已闭合。PR #6 新 HEAD `b1c3e15`，fresh/hostile 两种角色场景在 PG16 与两条 workflow 中均通过；grant 脚本在授权前对角色属性、继承与 ownership 做 fail-closed 自检。注意 PR #6 HEAD 已前进，PR #8 当前 base 随之移动，后续如要求 PR #8 rebase/基线更新需另派任务。
