## REV5-002 对应修复 — maintenance 权限、终态降级与会话撤销

**对应审查:** `CHATGPT-PR8-REV5-SPOTCHECK-002`（基线 `b236df2`）
**新 HEAD:** `dc839791ad0980a5b4b6746850c6a2f2464e00dd`
**Base:** PR #6 `4795a90a783e02c904fee89bb071ff18cf98f3b9`
**性质:** 仅修订 PR #8 两份设计文档/DDL。未执行 SQL/PG16/Alembic，未连库，未改 PR #2/#6，未合并/部署。

### 1. P1 — maintenance 有 membership 但没有对象/审计权限

**修复位置：** DDL PART F.2（`:1628`）、E.8（`:1558`）；设计文档 §11.16。

**F.2 最小权限（仅 `nomi_maintenance`）：**

- `GRANT USAGE ON SCHEMA public`；
- `GRANT SELECT ON file_asset, file_asset_version, file_asset_version_scan_state`；
- `GRANT UPDATE (owner_enterprise_id) ON file_asset`；
- `GRANT DELETE ON file_asset_version`；
- `GRANT UPDATE (scan_status, availability_status, verdict_at, verified_at, last_scan_job_id, updated_at) ON file_asset_version_scan_state`。

没有 blanket `ALL`、DDL、角色管理、attachment/job 表写权限，也没有直接 `INSERT` 审计表。

**审计写入（E.8）：** `nomi_record_maintenance_audit(action, resource_type, resource_id, outcome, request_id, metadata)` 为 `SECURITY DEFINER`、owner 为 `nomi_migration`，固定 `actor_type='maintenance_operator'`，校验 payload；`EXECUTE` 仅授予 `nomi_maintenance`。`platform_audit_event` 对 runtime/maintenance 撤销 `UPDATE/DELETE`，maintenance 的 `INSERT` 也撤销，只能走该函数，应用角色层面为 append-only。

**说明：** owner 仍可改审计表；数据库 owner 级不可变需要独立审计存储。连接/语句日志是独立记录。

### 2. P2 — terminal guard 允许降级既有 clean/infected

**修复位置：** DDL E.5a（`:1442-1470`）。

`nomi_guard_scan_job_terminal_state` 现在先检查 `OLD`：只要 `OLD.status IN ('clean','infected')` 或 `OLD.verdict IN ('clean','malicious')`，runtime 的任何 UPDATE 都拒绝（`a terminal scan result cannot be changed by runtime`），因此不能把 clean/infected 改成 `error/queued/submitted`，也不能改 verdict。migration/maintenance 仍可经受控函数/修复路径处理。

### 3. P2 — session revoked_at 可逆

**修复位置：** DDL E.3a（`:944`）；设计文档 §3.1、§11.15。

runtime 的 revoked_at 变更只允许 `NULL → 非 NULL` 一次；`非 NULL → NULL` 或改写时间戳都会 `RAISE 'upload session revocation is one-way'`。migration/maintenance 的修复路径不受 runtime 分支限制。

### 4. 探针脚本安全提醒

已注意 `probe_bootstrap_roles.sh` 在 cleanup 阶段对 cluster-global 执行 `DROP ROLE` 的风险。后续探针必须使用唯一临时角色名或独立临时 PostgreSQL cluster，并在清理前再次断言角色确为本次创建；本设计不提供、不运行该脚本。

### 5. 测试设计（全部 NOT RUN）

| 用例 | 期望 |
|---|---|
| maintenance SET ROLE 后 owner 更新 / version 删除 / scan-state 修复 | 成功；其他表/列 DML 拒绝 |
| maintenance 调 E.8 审计 / 直接 INSERT / UPDATE / DELETE audit | 成功 / 拒绝 / 拒绝 / 拒绝 |
| runtime `SET ROLE nomi_maintenance` | 拒绝 |
| runtime 将已有 clean/infected job 改为 error/queued/submitted | E.5a 拒绝，job 不变 |
| runtime `revoked_at` NULL→ts / ts→NULL / ts→另一 ts | 第一次成功；后两次拒绝 |
| operator 无 membership / 限时 membership / 撤销后 | 无对象权限 / 可用且写审计 / 再次拒绝 |

### 6. 静态检查与 CI

- `$$` 配对 44；10 个 function + 12 个 DO block，22 个闭合，平衡。
- `sqlglot` 解析 C.1、G.1、D.3：各 1 条语句通过（仅静态语法）。
- 本次 diff：2 files changed, 104 insertions(+), 7 deletions(-)。
- PR #8 `dc83979` 为 docs-only，无 workflow checks（paths 未命中），不是失败。

### 7. 自检

| 检查项 | 结果 |
|---|---|
| 提交前重读 PR #8/PR #6 SHA | **PASS**（b236df2 / 4795a90，无漂移） |
| maintenance 对象权限逐表/逐列 | **PASS**（F.2） |
| 审计写入受控、应用角色 append-only | **PASS**（E.8） |
| OLD 终态降级阻断 | **PASS**（E.5a） |
| revoked_at 单向 | **PASS**（E.3a） |
| 未执行 SQL/PG16/Alembic，未改代码 | **PASS** |
| PR #8 仍 Draft/BLOCKED | **PASS** |

### 8. 结论

REV5-002 的 1 项 P1 与 2 项 P2 已在设计/DDL 层修复，新 HEAD `dc83979`，diff 仍仅两份设计文档。所有测试 NOT RUN；请 Workbuddy 与豆包基于 `dc83979` 重新独立复审。
