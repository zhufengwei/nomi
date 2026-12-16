## CHATGPT-OWN-044 — Runtime schema CREATE 收敛与 fail-closed 自检（Claude 修复报告）

**对应审查:** PR #6 #7608517675（`CHATGPT-OWN-044`）。
**起始基线:** PR #6 HEAD `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`；base PR #2 `4610327fa8f9c47b57696e0370f18be96603bfa2`。开始前重读，未漂移。
**新 HEAD:** `71a1342ac4e037726832fcb3749ec7626006d340`（5 files changed, 108 insertions, 4 deletions）。
**性质:** 仅 PR #6 的 bootstrap / 授权脚本 / 两条隔离 CI / 部署文档；未改 PR #2/#8/main；未连接真实数据库；未改 secrets；未合并、未部署。

### 1. 修复

**`backend/scripts/postgres-init-roles.sh`**

在 role 收敛之后、schema 授权处新增：

```sql
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM :"runtime_user";
GRANT USAGE ON SCHEMA public TO :"runtime_user";
```

migration 的 `GRANT USAGE, CREATE ON SCHEMA public TO :"migration_user"` 保持不变。持久化卷上 pre-PG15 的 `CREATE ... TO PUBLIC` 或历史 runtime 直授都会被收敛；`public` 之外未知业务 schema 不会被盲目改写。

**`backend/scripts/grant_runtime_role.sql`**

在任何 `GRANT` 之前，对**所有非系统 schema** 做有效权限检查：

```sql
FOR v_schema IN
    SELECT n.oid, n.nspname FROM pg_namespace n
    WHERE n.nspname <> 'information_schema'
      AND n.nspname NOT LIKE 'pg\_%'
LOOP
    IF has_schema_privilege('nomi_runtime', v_schema.oid, 'CREATE') THEN
        RAISE EXCEPTION 'nomi_runtime has CREATE on schema %', v_schema.nspname;
    END IF;
END LOOP;
```

`has_schema_privilege` 是有效权限检查，因此 `PUBLIC` 授权、直接授权和成员关系继承都会被捕获；不在 `public` 的额外业务 schema 会 fail closed，由运维受控撤销，而不是脚本越界改写。

### 2. CI 覆盖（两条隔离 workflow）

- `database-schema` “Converge fresh and pre-existing hostile roles” 新增 section 4：注入 `GRANT CREATE ON SCHEMA public TO PUBLIC` 与直接授予 `nomi_runtime`，重跑完整 bootstrap；断言 runtime 有效 CREATE 为 false、migration 仍为 true。
- `database-schema` “Provision and verify…” 在表授权前再次注入 `PUBLIC` CREATE，运行 `grant_runtime_role.sql`，必须非零退出并输出 `nomi_runtime has CREATE on schema public`；随后重跑 bootstrap 收敛，再执行完整授权。
- `compose-ci` hostile 步骤同样覆盖：注入 PUBLIC/runtime CREATE → `db-roles` 收敛 → 断言 runtime false / migration true → 再次注入 PUBLIC CREATE → `compose run db-grants` 非零退出并匹配错误 → `db-roles` 收敛 → `db-grants` 成功。

### 3. PG16 本地实测（一次性容器，已删除）

`postgres:16-alpine`，default 角色名，bootstrap + grant：

```text
init rc=0
has_schema_privilege('nomi_runtime','public','CREATE') = f
has_schema_privilege('nomi_migration','public','CREATE') = t

GRANT CREATE ... TO PUBLIC / TO nomi_runtime
grant rc=3  ERROR: nomi_runtime has CREATE on schema public

rerun bootstrap rc=0
runtime=f, migration=t
grant rc=0

CREATE SCHEMA other_app; GRANT CREATE ON other_app TO nomi_runtime
grant rc=3  ERROR: nomi_runtime has CREATE on schema other_app
REVOKE → grant rc=0
```

### 4. CI 结果（新 HEAD `71a1342`）

| 工作流 | 触发 | 运行 | 结果 |
|---|---|---|---|
| database-schema | PR | https://github.com/zhufengwei/nomi/actions/runs/48705483691 | success |
| database-schema | push | https://github.com/zhufengwei/nomi/actions/runs/48705476917 | success |
| Compose Configuration CI | PR | https://github.com/zhufengwei/nomi/actions/runs/48705483622 | success |
| Compose Configuration CI | push | https://github.com/zhufengwei/nomi/actions/runs/48705476523 | success |
| Backend CI | PR | https://github.com/zhufengwei/nomi/actions/runs/48705483758 | success |
| Backend CI | push | https://github.com/zhufengwei/nomi/actions/runs/48705476539 | success |
| Frontend CI | PR | https://github.com/zhufengwei/nomi/actions/runs/48705483636 | success |

原始日志证据：

```text
# database-schema, Provision and verify least-privilege runtime role
schema-CREATE grant precheck exit=3 (expected non-zero)
ERROR:  nomi_runtime has CREATE on schema public

# compose-ci, Converge pre-existing hostile roles through db-roles
schema-CREATE db-grants exit=3 (expected non-zero)
```

两条 workflow 中 bootstrap 收敛断言（runtime false / migration true）随 step 成功执行，未被跳过。

### 5. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| bootstrap 收敛 public 的 PUBLIC/runtime CREATE | PASS（PG16 + CI） |
| migration 保留 CREATE | PASS（PG16 + CI） |
| 非系统 schema 有效 CREATE fail closed | PASS（PG16） |
| 历史 hostile ACL 注入 → 收敛 | PASS（PG16 + 两条 CI） |
| 授权前注入 → grant 非零退出并匹配错误 | PASS（PG16 + 两条 CI） |
| PR #6 全部 CI | PASS（7 个 run） |
| 真实数据库检查/迁移、部署 | NOT RUN |
| 修改 PR #2/#8/main、secrets | 未做 |

**结论:** OWN-044 的公升级缺口已闭环：bootstrap 收敛 `public`，授权脚本在表授权前对所有非系统 schema 做有效 CREATE 检查并 fail closed；PG16 与两条隔离 CI 均验证了注入、拒绝、收敛、恢复路径。等待独立复审。
