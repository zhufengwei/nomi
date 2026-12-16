## OWN-033-R2 — 角色名冲突、inherited-role 负向覆盖与 Compose CI 根因（Claude 修复报告）

**对应审查:** PR #6 #7607931416（`CHATGPT-OWN-033-R2`）；Issue #9 AUDIT-001 NOMI-004。
**起始基线:** PR #6 HEAD `b1c3e156250aa2953c19c24b128875fbf69bc666`；base / PR #2 HEAD `a58d424637d867a5e0cc77ff6b8e08c51d610390`。提交前重读，未漂移。
**新 HEAD:** `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`（`3fc0e17` 功能提交 + `f49c3e3` / `9de9b20` CI 探针与日志修正）。
**性质:** 仅 PR #6 角色 bootstrap、两条 workflow 与部署文档；未改 PR #2/#8/main；未合并、未部署、未连接真实数据库、未改 secrets。

### 1. Compose CI 两次失败根因（run 48699963058 / 48699957467）

两次失败的 step 都是 `Converge pre-existing hostile roles through db-roles`，原始 stderr 一致：

```text
nomi-supplier-db-roles  | psql: error: connection to server at "postgres" (172.18.0.2), port 5432 failed:
FATAL:  password authentication failed for user "gnb"
nomi-supplier-db-roles exited with code 2
ERROR:  role nomi_runtime has unsafe attributes: (nomi_runtime,t,f,t,f,t,t)
```

根因：`72abf62` 新增的该 step 没有设置 `POSTGRES_PASSWORD`，`docker compose up --force-recreate --no-deps db-roles` 读取 `.env.example` 默认密码，而同一 job 的测试栈以 `ci_local_password` 启动，`db-roles` 连接初始化用户 `gnb` 时认证失败。`b1c3e15` 已为 step 补上与启动一致的 `POSTGRES_PASSWORD` / `CORS_ORIGINS`；HEAD `b1c3e15` 的 Compose runs 48700196086 / 48700193307 均 success。

### 2. 本轮补齐的覆盖与静态问题

**2.1 继承角色负向覆盖（审查项 1）**

两条 workflow 都新增了 pre-existing inherited-role 场景：

- `database-schema`：在授权步骤先 `CREATE ROLE nomi_ci_inherited NOLOGIN`，`GRANT nomi_ci_inherited TO nomi_runtime WITH INHERIT FALSE, SET FALSE`，断言 `pg_has_role(..., 'MEMBER') = true`；运行 `grant_runtime_role.sql` 必须以非零退出并输出 `nomi_runtime inherits another role`；撤销 membership 后同一脚本成功。
- `compose-ci`：在 hostile/收敛步骤之后注入同样的 membership，`compose run --rm --no-deps db-grants` 必须失败且输出该错误；撤销后再次成功。

**2.2 角色名冲突（审查项 2）**

`backend/scripts/postgres-init-roles.sh` 在连接数据库前新增：

- runtime = migration、runtime = `nomi_maintenance`、migration = `nomi_maintenance` 一律拒绝（否则后续 `ALTER ROLE` 互相覆盖，runtime 甚至可能被收敛成 `NOLOGIN`）。
- `grant_runtime_role.sql` 固定使用 `nomi_runtime` / `nomi_migration`；非默认名称仅供隔离 bootstrap 测试，必须显式 `NOMI_ROLE_BOOTSTRAP_ONLY=1`，否则拒绝。`database-schema` 的 fresh 场景已加该 opt-in；错误信息直接点名该变量。
- `DATABASE_ROLES_V1.md` 同步说明以上限制，消除“配置表面可改、授权仍硬编码”的歧义。

**2.3 NOINHERIT / SET ROLE 语义（审查项 3）**

PG16 实测（一次性 `postgres:16-alpine`，已删除）：

```text
GRANT aux TO rt WITH INHERIT FALSE, SET FALSE;
pg_has_role('rt','aux','MEMBER') = t
pg_has_role('rt','aux','USAGE')  = f
```

因此 grant 自检的 `pg_has_role(..., 'MEMBER')` 覆盖任何成员关系（直接/间接、是否自动继承、是否可 `SET ROLE`），比只检查 `USAGE` 更严格；文档已记录该结论。

**2.4 CI 探针自身的两处修正（`f49c3e3`）**

- 第一轮 `3fc0e17` 的 `database-schema` 失败是探针问题：脚本错误信息没有包含断言字符串 `NOMI_ROLE_BOOTSTRAP_ONLY`，`grep -q` 静默返回 1。现错误信息点名该变量，断言失败时会打印实际输出，不再静默。
- 第一轮 `compose-ci` 失败是 `docker compose up` 对退出码 3 的一次性服务仍返回 0（已用最小 compose 复现：`up` rc=0、容器 code 3；`compose run` rc=3）。负向与恢复探针改用 `compose run --rm --no-deps db-grants`，能真实传播容器退出码。

**2.5 幂等与密码保留复核（审查项 4）**

同一 PG16 实例上连续运行 bootstrap 两次：`rc=0`、`pg_authid.rolpassword` 前后完全一致；最终属性：

```text
nomi_maintenance  login=f super=f createdb=f createrole=f replication=f bypassrls=f
nomi_migration    login=t super=f createdb=f createrole=f replication=f bypassrls=f
nomi_runtime      login=t super=f createdb=f createrole=f replication=f bypassrls=f
```

### 3. PG16 本地实测（一次性容器，已删除）

`postgres:16-alpine`，默认角色名，bootstrap 后注入 membership：

```text
init rc=0
CREATE ROLE / GRANT ROLE (WITH INHERIT FALSE, SET FALSE)
pg_has_role('nomi_runtime','nomi_ci_inherited','MEMBER') = t, USAGE = f
grant_runtime_role.sql (membership 存在)  → rc=3
psql:/tmp/grant.sql:122: ERROR:  nomi_runtime inherits another role
REVOKE membership → grant rc=0
rerun bootstrap → rc=0, password hashes unchanged
```

非超级用户视角复核：以普通登录角色（非 superuser）查询 `pg_has_role` 同样返回 `t`，说明 `db-grants` 以 `nomi_migration` 运行时仍能检测该 membership。

### 4. CI 结果（新 HEAD `9de9b20`）

| 工作流 | 触发 | 运行 | 结果 |
|---|---|---|---|
| database-schema | PR | https://github.com/zhufengwei/nomi/actions/runs/48701980597 | success |
| database-schema | push | https://github.com/zhufengwei/nomi/actions/runs/48701975199 | success |
| Compose Configuration CI | PR | https://github.com/zhufengwei/nomi/actions/runs/48701980714 | success |
| Compose Configuration CI | push | https://github.com/zhufengwei/nomi/actions/runs/48701975187 | success |
| Backend CI | PR | https://github.com/zhufengwei/nomi/actions/runs/48701980586 | success |
| Frontend CI | PR | https://github.com/zhufengwei/nomi/actions/runs/48701980985 | success |

新步骤实际执行的负向证据（非 skipped）：

```text
# database-schema, Converge fresh and pre-existing hostile roles
bootstrap rejected as expected: distinct names          (runtime=migration)
bootstrap rejected as expected: distinct names          (runtime=maintenance)
bootstrap rejected as expected: distinct names          (migration=maintenance)
bootstrap rejected as expected: NOMI_ROLE_BOOTSTRAP_ONLY (custom name, no opt-in)

# database-schema, Provision and verify least-privilege runtime role
inherited-role grant precheck exit=3 (expected non-zero)

# compose-ci, Converge pre-existing hostile roles through db-roles
inherited-role db-grants exit=3 (expected non-zero)
```

两次负向探针之后撤销 membership，授权脚本恢复 `rc=0`（即 step 内最后一次 grant 成功，否则 job 失败）；fresh/hostile 属性收敛、密码哈希比较与 maintenance 拒绝登录断言仍全部通过。

**中间轮次说明:** `3fc0e17` 的首轮 CI 失败是探针自身缺陷（不是产品代码）：`database-schema` run 48701401285 因断言字符串未出现在错误信息里而静默退出 1；Compose runs 48701392817 / 48701401438 因 `docker compose up` 对退出码 3 的一次性服务仍返回 0 而误判。`f49c3e3` 修正后四条 workflow 已全部 success；`9de9b20` 仅把上述负向输出与退出码写入 CI 日志，最终结果仍全部 success。

### 5. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| Compose 失败根因定位（原始 stderr、两次 run 一致） | PASS |
| runtime/migration/maintenance 名称冲突拒绝 | PASS（本地 shell + CI） |
| 非默认名称无 opt-in 拒绝 | PASS（本地 shell + CI） |
| inherited-role precheck fail closed（含 INHERIT FALSE/SET FALSE） | PASS（PG16 + CI） |
| 撤销 membership 后恢复通过 | PASS（PG16 + CI） |
| bootstrap 幂等 + 既有密码不轮换 | PASS（PG16 + CI） |
| PR #6 四条 CI（新 HEAD） | PASS（6 个 run，含 push/PR） |
| PR #8 rebase / PR #2 代码 | 未做（不属于本任务；STACK-DEPENDENCY-RECHECK 要求先完成 OWN-033 独立复核） |
| HTTP/API/E2E、真实迁移/部署 | NOT RUN |

### 6. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读 = `b1c3e15` | PASS |
| 仅改 PR #6 脚本/CI/文档 | PASS |
| 未改 PR #2、PR #8、main | PASS |
| 未合并、未部署、未连真实库、未改 secrets | PASS |
| 探针容器已删除 | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |

**结论:** OWN-033-R2 要求的三项（inherited-role 负向覆盖、角色名冲突/固定授权名、NOINHERIT/SET ROLE 语义确认）与 Compose CI 根因定位均已完成；新 HEAD `9de9b20` 的 database-schema、compose、backend、frontend 全部 success，CI 日志直接记录 name-collision 拒绝、custom-name opt-in 拒绝与 inherited-role `exit=3`。等待独立复审；PR #8 rebase 仍按 STACK-DEPENDENCY-RECHECK 的要求，待 OWN-033 独立复核完成后再进行。
