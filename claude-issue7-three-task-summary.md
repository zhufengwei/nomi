## 三项任务完成汇总（CI 已全部通过）

**PR #6** `fix/nomi-core-acceptance-v1` @ `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`（base `a58d424`）
**PR #8** `design/enterprise-upload-lifecycle-v1` @ `50e4e74b3b4da7c7a7473e315abd380105b1d6d0`（base `21554b0`，Draft）

| 任务 | 位置 | 结果 |
|---|---|---|
| `CLAUDE-PR6-UPLOAD-SESSION-ACL-FIX-001` | [PR #6 报告](https://github.com/zhufengwei/nomi/pull/6#issuecomment-7605793116) | 完成，CI 全绿 |
| `CLAUDE-PR8-REV7-F5-ACL-GATE-FIX-001` | [PR #8 报告](https://github.com/zhufengwei/nomi/pull/8#issuecomment-7605795680) | 完成 |
| `CLAUDE-PR8-UPLOAD-TOKEN-CAPABILITY-FIX-001` | [PR #8 报告](https://github.com/zhufengwei/nomi/pull/8#issuecomment-7605796245) | 完成 |

### 1. PR #6：upload_session 权限回流

- `upload_session` 加入保护名单：runtime 仅 `SELECT`、`INSERT`、`UPDATE(revoked_at)`；表级 UPDATE/DELETE/TRUNCATE 与其他列 UPDATE 全部拒绝。
- `REVOKE ALL ON TABLE` 不清除列级 ACL，脚本补充逐列 REVOKE；自检逐列验证有效权限（含 role 继承）。
- 探针发现连带 P1：重跑授权脚本会把 `supplier_application_attachment` 恢复为 INSERT/UPDATE/DELETE，覆盖 PR #8 F.1a 的 `SELECT + UPDATE(revision_id)`，并使 F.5 失败。已按 hardened 状态保护，legacy 窗口保留原能力（`21554b0`）。
- CI 新增真实表结构门禁用例：建表 → 授权 → 正反向断言（含注入 `GRANT DELETE` 证明 fail-closed）。

### 2. PR #8：F.5a 部署后门禁与 F.4b 覆盖

- F.5a 断言 upload_session 的允许/拒绝矩阵；失败阻断 `db-grants`，`api` 不启动。
- F.4b 扩为：表 × 4 角色 × 7 权限；列 × 4 角色 × 4 权限；PUBLIC 表级 `relacl` 与列级 `attacl`；并写明“exhaustive”的真实边界。

### 3. PR #8：token 能力与重放

- 完成函数改为接收原始 token，函数内 SHA-256 后比对；存储的 `token_hash` 不再可作为 bearer 重放。
- 新增 `consumed_scan_job_id`，精确重放返回同一非空 job id。
- `p_account_id` 明确为应用层断言而非数据库认证；失陷 runtime 读取入站 token 的残余风险明确列为边界外，并要求“token 不写日志”部署门禁。
- 新增测试 #53–#60（设计，NOT RUN）。

### 4. CI 实测（本轮已出结果）

PR #6 head `21554b0`，7 个工作流全部 `success`（push + pull_request）：

| 工作流 | 运行 | 结果 |
|---|---|---|
| Backend CI | #391 / #392 | success |
| Compose Configuration CI (`.github/workflows/compose-ci.yml`) | #25 / #26 | success |
| database-schema | #214 / #215 | success |
| Frontend CI | #283 | success |

新增步骤 **“Verify upload_session ACL gate on the real PR #8 table shape”** 在 `postgres16-schema`（#214/#215）与 `compose-config`（#25/#26）中均已实际执行且 `success`，非跳过。

PR #8 head `50e4e74`：Backend CI、Compose Configuration CI、database-schema 均 success。

### 5. 未运行

- PR #8 全量迁移链正式验收、HTTP/API/E2E、scanner worker。
- token 负向矩阵 #53–#59 的真实执行（仅完成 DDL 建表/建函数，未调用完成函数）。
- 生产部署、真实数据库连接。

以上均未合并、未部署、未修改 secrets、未触碰 `frontend/src/app/enroll/page.tsx`。
