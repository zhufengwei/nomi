## REV6-3 修复 — ACL 矩阵、授权原子性与审批身份边界

**对应审查:** `CHATGPT-PR8-REV6-2-SPOTCHECK-001` / `CHATGPT-OWN-010` 的剩余 P2
**起始 HEAD:** `405e7b3b6cdc1181485e5cfed3f8a741dca5671b`（rebase 前）
**新 HEAD:** `c3e4439329fc2848b83e8b1ebe930469423b6129`
**新 Base:** PR #6 `93bf5e616b611f8b0d806a40eb545a4282ca3737`
**性质:** 仅 PR #8 两份设计文档；已 rebase 到 PR #6 新 HEAD。未连库、未执行 DDL/Alembic、未合并/部署。

### 1. 分支关系

```text
PR #6 base/HEAD: 93bf5e6（CLAUDE-PR6-RUNTIME-ACL-HARDENING-001）
PR #8 rebase:    405e7b3 -> c486033（rebase 到 93bf5e6，无冲突）
PR #8 新提交:    c3e4439
PR #8 diff:      仅两份设计文档
```

`git merge-base HEAD origin/fix/nomi-core-acceptance-v1` = `93bf5e6`；force-with-lease 旧 SHA `405e7b3` 校验通过。

### 2. F.4b — 机器化 ACL 矩阵

旧 F.4 是手写重点断言。新 F.4b 对：

- 9 张保护表 × 4 个应用角色 × 7 个表权限（SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER）；
- 每张保护表的全部列级 UPDATE；
- 全部 `nomi_*` 函数 × 4 个角色 EXECUTE；
- PUBLIC 对全部 `nomi_*` 函数的 EXECUTE；

逐项与 allowlist 比较，不匹配即 `RAISE` 并输出 role/table/privilege。这一检查把 §11.17 矩阵变成迁移内可执行的形式。

### 3. 授权窗口与 membership 原子性

§11.12 增加同事务模板：

```sql
BEGIN;
GRANT nomi_maintenance TO nomi_operator;
INSERT INTO maintenance_authorization (...) VALUES (...);
COMMIT;

BEGIN;
UPDATE maintenance_authorization SET revoked_at = now() WHERE ...;
REVOKE nomi_maintenance FROM nomi_operator;
COMMIT;
```

若托管平台无法让角色管理与表写入同事务，定义 fail-closed 顺序：先授权后插窗口，插窗口失败立即撤销；撤销时先关闭窗口再撤 membership，撤 membership 失败则保持窗口关闭并重试。E.9a 同时检查成员与窗口，任何中间态都拒绝 repair。测试 #37 覆盖。

### 4. 双人审批身份

`maintenance_exception_approval` 新增：

- `requested_by_subject`、`approved_by_subject`、`second_approver_subject`；
- `approval_source`、`approval_reference`；
- 约束：三个 subject 互不相同、两个 approver role 不同。

repair 额外要求 `requested_by_role = session_user`，任一审批人 role 等于 operator 即拒绝；审计写入两名审批人的 role 与 subject、source、reference、票据和旧/新 owner。

明确边界：数据库只证明“记录了两个不同审批主体且不是执行者”，不能证明两个字符串对应真实独立的人。审批表只由管理员从已认证审批系统写入；人工身份与职责分离由审批系统及其审计证明。DB 级证明需要签名审批件，未实现、不宣称。测试 #35 覆盖。

### 5. 测试状态

| 类别 | 状态 |
|---|---|
| STATIC | PASS（`$$` 68 平衡；F.4b 语法结构人工核对；C.5c2 由 sqlglot 解析） |
| PG16 全量 DDL/权限矩阵 | **NOT RUN**（PR #8 设计-only；PR #6 探针未执行 PR #8 DDL） |
| HTTP/API / E2E | **NOT RUN** |

### 6. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读、无漂移 | PASS（405e7b3 / 4795a90） |
| rebase 到 PR #6 93bf5e6 无冲突 | PASS |
| force-with-lease 旧 SHA 校验 | PASS |
| diff 仅两份设计文档 | PASS |
| F.4b 覆盖表×角色×权限、列、函数、PUBLIC | PASS（设计） |
| 窗口/membership 同事务与 fail-closed 顺序 | PASS（设计） |
| 审批 subject/source/reference 与审计绑定 | PASS（设计） |
| 未连库/未执行/未合并 | PASS |

### 7. 结论

REV6-2 复核剩余的 P2（F.4 完整矩阵、授权生命周期原子性、双人审批身份）已在设计层补齐；PR #8 已 rebase 到 PR #6 新 HEAD `93bf5e6`，新 HEAD `c3e4439`。所有 PG16/HTTP/E2E 测试仍为 NOT RUN，需 Workbuddy 在真实 0024 + PR #8 DDL 基线复测、豆包独立复审。
