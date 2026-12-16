## REV6 二次修复 — 迁移可执行性、权限回流与 repair 边界

**Task ID:** 对应 `CHATGPT-PR8-REV6-REVIEW-ACCEPTANCE-001` / `DB-REVIEW-PR8-REV6-001` 的合并修复项
**起始 HEAD:** `404f1c61babc542952baecaab1f8b51c2ddbd774`
**新 HEAD:** `405e7b3b6cdc1181485e5cfed3f8a741dca5671b`（`405e7b3`）
**Base:** PR #6 `4795a90a783e02c904fee89bb071ff18cf98f3b9`
**性质:** 仅 PR #8 两份设计文档。未改 PR #6 脚本、未连库、未执行 SQL/Alembic/PG16、未合并/部署。

### 1. P1-1 / P2-2 — C.5a 与 0008 重复列/约束

**已核实 0008：** `dispatch_attempts`、`lease_expires_at`、`last_dispatch_error` 已存在；`ck_supplier_scan_job_submitted_lease` 要求 submitted 必有 lease、其他状态必须 NULL；`ck_supplier_scan_job_dispatch_attempts` 要求 >= 0。

**修复：** DDL C.5a 只新增 `policy_code`、`claimed_by`，不再 ADD 那三列，也不新增/替换 lease/attempts CHECK；复用 0008 约束。claim 只对 submitted 写 lease，fail/terminal 写 NULL lease，符合旧约束。删除旧稿的 `ck_scan_job_lease_status`。

**未完成验证：** 真实 0024 / 104 表基线上以原始未修补 DDL + `ON_ERROR_STOP=1` 全量执行 **NOT RUN**（本任务设计-only，未连库）。Workbuddy 需基于新 HEAD 复跑。

### 2. P1-2 — pgcrypto 依赖

**修复：** `nomi_claim_scan_jobs` 不再使用 `gen_random_bytes(32)`；改为两个核心 `gen_random_uuid()` 拼接成 64-hex nonce（约 244 位随机），不依赖 pgcrypto。verdict 的 64-hex 校验不变。注释与 §11.18 同步。

**未完成验证：** stock PG16 无 pgcrypto 的 claim 探针 **NOT RUN**。

### 3. P2 — owner repair 跨无关企业

**修复：** `nomi_repair_file_asset_owner` 默认要求旧/新企业存在可验证关系（active cooperation、共享 active factory、资产已有 enterprise relation、附件所属申请企业、产品图片所属产品企业）。无关系时必须提供 `maintenance_exception_approval`：

- 由管理员预建，绑定 asset/from/to/ticket/reason；
- 两名不同审批人，且都不是 operator；
- 有 expiry，单次消费（`consumed_at`）；
- repair 在同一事务消费，并写入审计：`relation_evidence`、`exception_approval_id`、两名审批人、旧/新 owner、ticket、reason。

有关系时若仍传 exception id，函数拒绝。新增表与审计列 `exception_approval_id`；F.2/F.4 撤销并断言所有应用角色无表权限。

### 4. P2-1 — 既有 grant 脚本/default privileges 回流

**修复：**

- F.3b 在迁移内收紧 default privileges：撤销 runtime 对未来表的 INSERT/UPDATE/DELETE/TRUNCATE，仅保留 SELECT；未来表必须逐对象显式授权。
- 新增 F.5 部署门禁 DO block：迁移后及**任何** grant/role 脚本执行后重跑，检查 job/asset/version/scan-state、maintenance 直写、default ACL；失败阻断部署。
- 文档 §11.17/§11.21 明确 `grant_runtime_role.sql` 必须改为对象 allowlist（或废弃），并把 F.5 纳入部署验收。该脚本不在 PR #8 内，未修改。

### 5. P2-3 — 授权行与 membership 绑定

**修复：** E.9a 增加 `pg_has_role(session_user,'nomi_maintenance','SET')`。仅撤销 authorization 行或仅撤销 membership 都不足；覆盖“成员已撤销但旧会话仍 SET ROLE”的情况。

### 6. P3 记录（未实现，不宣称）

- callback timestamp 新鲜度；
- 拒绝路径的 denied 审计（同事务 RAISE 会回滚，需连接日志或独立审计通道）；
- scanner 实例级 `claimed_by` 标识。

### 7. 测试状态

| 类别 | 状态 |
|---|---|
| STATIC | PASS（`$$` 66 个平衡；18 function + 15 DO block；C.5x 普通 DDL 由 sqlglot 解析通过） |
| PG16 原始 DDL / 约束 / 权限 / 负向 | **NOT RUN**（未连库） |
| HTTP/API | **NOT RUN** |
| E2E/浏览器 | **NOT RUN** |

新增/更新的设计用例：原始 0024 DDL 全量执行、无 pgcrypto claim、owner 无关系拒绝、exception 成功/自批/过期/复用拒绝、有关系时拒绝 exception、撤销 membership 后 repair 42501、重跑 grant 脚本后 F.5 阻断。

### 8. 自检

| 检查项 | 结果 |
|---|---|
| 起始 HEAD 重读 | PASS（`404f1c61`） |
| C.5a 不再重复 0008 列/约束 | PASS |
| 无 `gen_random_bytes` 调用 | PASS |
| owner repair 默认业务关系 + 双人例外 | PASS |
| default ACL 收紧 + F.5 复检 | PASS |
| E.9a membership 校验 | PASS |
| 仅两份设计文档变更 | PASS |
| 未改 PR #6 脚本/未连库/未合并 | PASS |

### 9. 变更规模

- 2 files changed, 431 insertions(+), 51 deletions(-)（`git show --stat 405e7b3`）。
- 未修改 `backend/scripts/postgres-init-roles.sh`、`grant_runtime_role.sql`，未触碰 PR #6。

### 10. 结论

REV6 验收中的两项 P1（C.5a 重复、pgcrypto）与 P2（owner 跨企业、grant 回流、授权-成员绑定）已在设计层修复。所有 PG16/HTTP/E2E 测试仍为 NOT RUN；请 Workbuddy 在真实 0024 基线上复跑原始 DDL，豆包基于新 HEAD 复审。
