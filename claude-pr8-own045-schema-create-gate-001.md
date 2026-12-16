## CHATGPT-OWN-045 — DDL F.4/F.5 增加 schema CREATE 有效权限门禁（Claude 设计修订报告）

**对应审查:** PR #8 #7608558123（`CHATGPT-OWN-045`）。
**起始基线:** PR #8 HEAD `dfcb8e283d9f646da44be1b684c45aacd691ba53`；base PR #6 `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`；PR #2 `4610327`。开始前重读，PR #8 未漂移。
**新 HEAD:** `381d3dadf1f41b72b8570a3ae5a3bada9c60e275`（仅两份设计文档）。
**性质:** 仅 PR #8 设计文档/DDL 草案；未改 DDL 业务语义、未实现 API/worker/Alembic、未执行 SQL；保持 `DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED / DO NOT RUN`、Draft；未合并、未部署。

### 1. 修订内容

**F.4（DDL 约 L3838 起）** 与 **F.5（约 L4353 起）** 在原有表/列/函数/PUBLIC/default-ACL 矩阵之前新增 schema CREATE 门禁：

```sql
FOR v_schema IN
    SELECT n.oid, n.nspname FROM pg_namespace n
    WHERE n.nspname <> 'information_schema'
      AND n.nspname NOT LIKE 'pg\_%'
LOOP
    IF has_schema_privilege('nomi_runtime', v_schema.oid, 'CREATE') THEN
        RAISE EXCEPTION 'runtime has CREATE on schema % (direct or PUBLIC); converge before migration', v_schema.nspname;
    END IF;
END LOOP;
IF NOT has_schema_privilege('nomi_migration', 'public', 'CREATE') THEN
    RAISE EXCEPTION 'migration lost CREATE on schema public';
END IF;
```

- 使用 `has_schema_privilege(..., schema_oid, 'CREATE')` 检查**有效权限**，覆盖直接授权、`PUBLIC` 授权和继承路径；
- 检查所有非系统 schema，不只 `public`；额外业务 schema 上的 runtime CREATE 同样 fail closed；
- 不自动修改未知 schema 的 ACL；`public` 的收敛由 PR #6 OWN-044 的 bootstrap 完成，F.4/F.5 只验证结果；
- migration 的 `CREATE` 必须保留，否则门禁同样失败。

**PART H 负向矩阵（DESIGN ONLY，NOT RUN）：**

| 场景 | 期望 |
|---|---|
| `GRANT CREATE ON SCHEMA public TO nomi_runtime` | F.4 与 F.5 raise |
| `GRANT CREATE ON SCHEMA public TO PUBLIC` | F.4 与 F.5 raise |
| `GRANT CREATE ON SCHEMA <business> TO nomi_runtime` | F.4 与 F.5 raise |
| 运行最新 PR #6 OWN-044 bootstrap 收敛 `public` | F.4 与 F.5 pass |
| 撤销注入的授权 | F.4 与 F.5 pass |

同时明确：部署顺序必须先运行最新 PR #6 role/grant gate；PR #6 fresh-stack CI 不能替代历史 PUBLIC CREATE 的收敛验证（OWN-044 已补 hostile ACL 场景）。

### 2. 验证

- 本地 PG16（一次性容器，已删除）仅做**语法/行为探针**：将同一 schema 门禁块在 `postgres:16-alpine` 上执行，成功解析；在 migration 未获 CREATE 的探针环境中按预期抛出 `migration lost CREATE on schema public`。这证明 PL/pgSQL 语法与 has_schema_privilege 用法成立，但**不是**对完整 DDL 的执行。
- 完整 DDL 仍未执行；F.4/F.5 新矩阵按 NOT RUN 记录。
- PR #8 本次为 docs-only fast-forward，`gh pr checks 8` 返回 no checks；不能声称该门禁已有 CI 执行证据。上一 tip `8dcc548` 的 PR #6 workflow runs 只验证 PR #6 自己的 fixture/ACL 门禁，不执行本设计 DDL。

### 3. 依赖基线说明

- 起始时 PR #8 base 为 PR #6 `9de9b20`；PR #6 随后新增 OWN-044 修复并推进到 `71a1342`。本任务只修改 PR #8 设计文档，未 rebase、未改 base；若需要把 PR #8 重新固定到新的 PR #6 SHA，应由后续独立派单执行（rebase 需按实时旧 tip 做 `--force-with-lease`，并更新文档基线）。
- PR #8 描述已同步 Design HEAD `381d3da`，并加入 OWN-045 门禁说明。

### 4. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| F.4/F.5 有效 schema CREATE 门禁 | PASS（设计） |
| 覆盖直接、PUBLIC、额外业务 schema | PASS（设计 + 负向矩阵） |
| migration 保留 CREATE 的断言 | PASS（设计） |
| 与 PR #6 OWN-044 的收敛/自检对齐 | PASS（设计说明） |
| 门禁块 PG16 语法/行为探针 | PASS（单块，非完整 DDL） |
| 完整 DDL / PG16 矩阵 / Alembic / API / E2E | NOT RUN |
| PR #8 CI（docs-only tip） | no checks |
| 合并 / 部署 / 修改 PR #6/#2/main | 未做 |

**结论:** F.4/F.5 已补上 schema CREATE 有效权限门禁与负向矩阵，明确与 PR #6 OWN-044 的收敛关系，并保持 design-only、不宣称 CI 执行。等待独立复审。
