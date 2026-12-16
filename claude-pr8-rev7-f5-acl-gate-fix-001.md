## CLAUDE-PR8-REV7-F5-ACL-GATE-FIX-001 — upload_session 部署后权限门禁与 F.4b 覆盖

**对应任务:** PR #8 #7605547749 / Issue #7 #7605547749；审查 CHATGPT-OWN-017。
**起始 HEAD:** `6ede927764c6e21d18238ec835c488f051ca7b31`
**新 HEAD:** `50e4e74b3b4da7c7a7473e315abd380105b1d6d0`
**新 Base:** PR #6 `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`
**性质:** 仅 PR #8 两份设计文档；已 rebase 到 PR #6 最新 HEAD；未合并/部署。

### 1. F.5a — upload_session 部署后门禁

在 F.5 中新增（仅当 `upload_session` 存在时）：

- 允许：`SELECT`、`INSERT`、`UPDATE(revoked_at)`；
- 拒绝：表级 `UPDATE`、`DELETE`、`TRUNCATE`；
- 拒绝：除 `revoked_at` 外每个列的 `UPDATE`（动态遍历 `information_schema.columns`）；
- 使用 `has_table_privilege` / `has_column_privilege` 检查有效权限（含 role 继承与默认 ACL 回流），不只查直接 ACL；
- F.5 注释写明执行顺序与阻断语义：`migrate → db-grants（本脚本 + F.5）→ api`；F.5 失败则 `db-grants` 失败，`api` 不启动；任何授权脚本变更后必须重跑。

### 2. F.4b — 覆盖范围扩展（OWN-017 P2）

旧版只检查表级 7 种权限 + 列级 UPDATE。新版：

- 表：每张保护表 × 4 个应用角色 × `{SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER}`；
- 列：每个列 × 4 个角色 × `{SELECT, INSERT, UPDATE, REFERENCES}`；表级期望值复用，避免“表级 REVOKE 被误认为列级已清理”；
- PUBLIC 表级 ACL（`pg_class.relacl`，grantee 0）；
- PUBLIC 列级 ACL（`pg_attribute.attacl`，grantee 0）；
- PUBLIC `nomi_*` 函数 EXECUTE（原有）；
- 注释明确限定“exhaustive”的真实范围与限制（不枚举 owner 隐式权限；新增应用角色必须加入 `roles` 数组）。

### 3. 证据

**静态（本任务实际执行）**

| 检查 | 结果 |
|---|---|
| pglast/PG parser 解析整份 DDL | PASS，148 条语句 |
| `$$` 定界符 | 72，成对 |
| 20 个函数体 BEGIN/END/IF/LOOP 平衡 | PASS |
| Markdown 表格列数 | PASS |

**共享隔离 PG16 证据（由 `CLAUDE-PR6-UPLOAD-SESSION-ACL-FIX-001` 的真实 DDL 探针产生；PR #8 本任务未额外连库）**

环境：PostgreSQL 16.15，一次性容器；真实 0024 基线 → PR #8 原始 DDL（148 条语句）→ PR #6 重跑授权脚本 → F.5。

```text
注入 GRANT DELETE ON upload_session
  -> F.5: ERROR: runtime has a forbidden upload_session table privilege（退出码 3）
注入 GRANT UPDATE (scan_status) ON supplier_application_attachment
  -> F.5: ERROR: runtime regained an attachment UPDATE column beyond revision_id（退出码 3）
重跑 PR #6 grant_runtime_role.sql 后再次运行 F.5
  -> rc=0
```

该证据同时验证了 PR #6 `21554b0` 对 `supplier_application_attachment` 的 hardened 保护；没有它，F.5 在重跑 db-grants 后会因附件写权限回流而失败。

### 4. 未运行（NOT RUN）

- PR #8 全量迁移链的正式验收执行（本次仅以原始 DDL 在隔离探针中执行）。
- HTTP/API/E2E、scanner worker、生产部署。
- PR #8 任务本身未新增 SQL 执行；F.5/F.4b 的 PG16 结果来自共享探针，不替代 REV7 的独立复测。

### 5. 自检

| 检查项 | 结果 |
|---|---|
| 起始 HEAD 重读 = 6ede927 | PASS |
| rebase 到 PR #6 21554b0 无冲突 | PASS |
| F.5a 覆盖允许/拒绝两类有效权限 | PASS（设计） |
| F.4b 覆盖列 SELECT/INSERT/UPDATE/REFERENCES + PUBLIC | PASS（设计） |
| F.5 注入越权 fail-closed | PASS（PG16 共享探针） |
| 恢复授权后 F.5 通过 | PASS（PG16 共享探针） |
| 未合并/未部署/未执行真实迁移 | PASS |

**结论:** OWN-017 P1（F.5 遗漏 upload_session）与 P2（F.4b 覆盖表述/范围）已闭合；PR #8 新 HEAD `50e4e74`，base `21554b0`。F.5a/F.4b 的独立 REV7 PG16 复测仍为 NOT RUN。
