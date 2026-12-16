## CLAUDE-PR6-UPLOAD-SESSION-ACL-FIX-001 — upload_session 权限回流修复（含附件投影连带修复）

**对应任务:** Issue #7 #7604996071 / PR #6 #7604998884；关联 CHATGPT-OWN-016 / OWN-017。
**起始 HEAD:** `93bf5e616b611f8b0d806a40eb545a4282ca3737`
**新 HEAD:** `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`（`21554b0`）
**Base:** PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`
**性质:** PR #6 权限脚本/CI/部署文档修复；隔离一次性 PG16 探针；未连接真实/生产数据库，未合并、未部署，未改 secrets。

### 1. 提交

| 提交 | 内容 |
|---|---|
| `67a7c51` | `upload_session` 加入保护名单；显式 SELECT/INSERT/UPDATE(revoked_at)；残余列级 ACL 清理；成员继承检查；CI/文档门禁 |
| `21554b0` | 补齐 hardened 状态的 `supplier_application_attachment` 保护（探针发现的连带 P1，见 §4） |

### 2. `grant_runtime_role.sql` 最终行为

- 保护名单（按存在性判断）：`file_asset`、`file_asset_version`、`supplier_attachment_scan_job`、`platform_audit_event`、`file_asset_version_scan_state`、`supplier_application_attachment`（仅 hardened）、`enterprise_upload_session`、`upload_session`、`scan_job_dispatch_proof`、`maintenance_authorization`、`maintenance_exception_approval`。
- 保护表先 `REVOKE ALL ON TABLE`，再逐列 `REVOKE SELECT/INSERT/UPDATE/REFERENCES (col)`（`REVOKE ALL ON TABLE` 不清除列级 ACL），然后最小授权。
- `upload_session`：runtime `SELECT`、`INSERT`、`UPDATE(revoked_at)`；表级 UPDATE/DELETE/TRUNCATE 与其他列 UPDATE 均拒绝。
- `supplier_application_attachment`：legacy 保留 SELECT/INSERT/UPDATE/DELETE；hardened（scan_state 或 upload_session 存在）改为 `SELECT + UPDATE(revision_id)`。
- 普通业务表保持 INSERT/UPDATE/DELETE；序列 USAGE/SELECT；从不授 TRUNCATE。
- 后置自检：逐表逐列有效权限（含 role 继承/残留列级 ACL）；`upload_session` 全列 UPDATE 枚举；hardened 附件列枚举；runtime 不得继承 migration/maintenance/scanner/operator。

### 3. 隔离 PG16 探针（实际执行）

环境：`postgres:16-alpine`，`PostgreSQL 16.15`，一次性容器，结束后已 `docker rm -f` 删除。

执行顺序与结果：

```text
1. backend/scripts/postgres-init-roles.sh               -> 创建 migration/runtime/maintenance
2. alembic upgrade head                                 -> 0024_file_visibility_shared
3. 新版 grant_runtime_role.sql（基线 db-grants）        -> rc=0
4. 创建 nomi_scanner / nomi_operator（探针专用）         -> 成功
5. PR #8 原始 DDL（148 条语句，含 C.1/E.4/F.4b/F.5）     -> rc=0，109 张 public 表
6. 旧版（93bf5e6）grant 脚本                            -> rc=0（无 upload_session 自检）
   有效权限：SELECT=t INSERT=t UPDATE=t DELETE=t token_hash UPDATE=t
7. 新版 grant 脚本（第一次）                             -> rc=0
8. 新版 grant 脚本（第二次，幂等）                       -> rc=0
   有效权限：SELECT=t INSERT=t UPDATE(revoked_at)=t 表级UPDATE=f DELETE=f TRUNCATE=f
              token_hash UPDATE=f consumed_at UPDATE=f
```

runtime 实际 SQL（`SET ROLE nomi_runtime`）：

```text
SELECT count(*) FROM upload_session;                                  -> 成功
INSERT INTO upload_session (...);                                    -> INSERT 0 1
UPDATE upload_session SET revoked_at = now() WHERE id = ...;         -> UPDATE 1
UPDATE upload_session SET purpose = 'product_image' WHERE ...;       -> ERROR: permission denied
UPDATE upload_session SET token_hash = repeat('e',64) WHERE ...;     -> ERROR: permission denied
DELETE FROM upload_session WHERE ...;                                -> ERROR: permission denied
TRUNCATE upload_session;                                             -> ERROR: permission denied
```

正常业务表与 hardened job：

```text
enterprise INSERT/UPDATE/DELETE        -> t/t/t（保留）
supplier_attachment_scan_job I/U/D     -> f/f/f（hardened 后撤销）
supplier_application_attachment I/U/D  -> f/f/f；revision_id UPDATE=t；scan_status UPDATE=f
```

失败门禁探针：

```text
GRANT DELETE ON upload_session ...; 运行 F.5
  -> ERROR: F.5: runtime has a forbidden upload_session table privilege（退出码 3）
GRANT UPDATE (scan_status) ON supplier_application_attachment ...; 运行 F.5
  -> ERROR: F.5: runtime regained an attachment UPDATE column beyond revision_id（退出码 3）
重跑新版 grant 脚本后再次运行 F.5
  -> rc=0
```

### 4. 探针发现并修复的连带问题（P1）

任务只点名 `upload_session`，但真实顺序“PR #8 DDL → 重跑 db-grants → F.4b/F.5”暴露出第二个回流点：旧/新 grant 脚本都会把 `supplier_application_attachment` 当作普通业务表重新授予 INSERT/UPDATE/DELETE，覆盖 PR #8 F.1a 的 `SELECT + UPDATE(revision_id)`，导致 F.5 直接失败。`21554b0` 按 hardened 状态保护该表，并保留 legacy 窗口的直写能力。修复后 F.5 在重跑授权脚本后通过。

### 5. CI / 部署门禁

- `database-schema.yml`：新增步骤用 `backend/scripts/upload_session_acl_fixture.sql`（PR #8 C.1 的逐字副本）创建真实表结构 → 执行 grant 脚本 → 正反向断言；反向场景先 `GRANT DELETE`，再证明门禁失败。
- `compose-ci.yml`：在真实 compose 数据库上执行同样的建表 → 重跑 grant → 正反向断言。
- fixture 头部注明：真实迁移落地后必须删除 fixture，改指向迁移，不得删除 gate。
- `docs/deployment/DATABASE_ROLES_V1.md`：更新保护表矩阵、列级 REVOKE、upload_session/附件 hardened 语义、`db-grants` 失败阻断 API 启动。

### 6. 未运行（NOT RUN）

- GitHub Actions 的 `database-schema` / `compose-ci` 新一轮运行（提交时 pending）。
- 全栈 `docker compose up` 手工验证、API health、pytest。
- HTTP/API/E2E、真实 scanner、生产部署。
- PR #8 的 app/alembic 测试（本任务不涉及）。

### 7. 自检

| 检查项 | 结果 |
|---|---|
| 起始 HEAD 重读 = 93bf5e6 | PASS |
| 未改 PR #2 / PR #8 / 应用代码 | PASS |
| `grant_runtime_role.sql` 在 PG16 执行 | PASS（rc=0，三次） |
| 旧脚本越权复现（DELETE/UPDATE/列 UPDATE） | PASS（t/t/t） |
| 新脚本最小授权 | PASS（t/t/t + f/f/f） |
| runtime 负向 SQL（DELETE/TRUNCATE/其他列 UPDATE） | PASS（42501） |
| 正常业务表 DML 保留 | PASS |
| 附件 hardened 保护 | PASS（I/U/D=f，revision_id=t） |
| F.5 对两类越权 fail-closed | PASS（退出码 3） |
| 修复后 F.5 通过 | PASS（rc=0） |
| 未连真实库/未合并/未部署 | PASS |

### 8. 结论

`CLAUDE-PR6-UPLOAD-SESSION-ACL-FIX-001` 已完成，PR #6 新 HEAD `21554b0`。真实 upload_session DDL + 重跑授权脚本的 PG16 证据证明：runtime 仅保留 SELECT/INSERT/UPDATE(revoked_at)；DELETE、TRUNCATE、其他列 UPDATE 全部拒绝；F.5 在注入越权时失败、恢复后通过。PR #8 已 rebase 到 `21554b0`。CI 与全栈测试仍为 NOT RUN/pending。
