## REV5-003 安全修复 — scan job 信任边界与 maintenance 受控修复

**Task ID:** CLAUDE-PR8-REV5-SECURITY-REPAIR-003
**对应审查:** PR #8 REV5 安全复审（2×P1 + 1×P2）
**起始 HEAD:** `dc839791ad0980a5b4b6746850c6a2f2464e00dd`
**新 HEAD:** `227ed419ea338aab48d4a061386926b1c9a7cdd4`（提交 `227ed41`）
**Base:** PR #6 `4795a90a783e02c904fee89bb071ff18cf98f3b9`
**性质:** 仅 PR #8 两份设计文档/DDL。未连库、未执行 SQL/Alembic、未运行 scanner、未改应用代码、未改 PR #2/#6、未合并/部署。

### 1. S1 — runtime 不得 INSERT/DELETE/UPDATE scan job

**位置：** DDL C.5a–C.5b、E.5b、F.1、F.4；设计文档 §11.17、§11.19。

- `REVOKE ALL ON supplier_attachment_scan_job FROM nomi_runtime;` 后只保留 `SELECT`；没有列级 `UPDATE`，没有 `INSERT`/`DELETE`/`TRUNCATE`。
- 新增 `trg_guard_scan_job_insert_delete`：`BEFORE INSERT OR DELETE`，只有 `current_user = 'nomi_migration'` 可通过；即使授权被误恢复，runtime 仍得到 42501。
- E.5a 改为只允许 `current_user = 'nomi_migration'`；旧的 `nomi_maintenance` 直写分支删除，`OLD` 终态检查保留。
- job 的创建只存在于两个 `SECURITY DEFINER` 函数：`nomi_complete_upload_session`（session 完成）与 `nomi_enqueue_scan_job`（legacy/补扫适配器）。后者还要求调用账号对版本 owner 或附件所属申请企业有 active writer membership，避免 runtime 凭任意 version id 为其他租户排队扫描。
- F.4 使用 `has_table_privilege`、`has_any_column_privilege`、`has_function_privilege`、`pg_has_role` 断言 effective privilege 为 false；这些函数包含角色继承与 default ACL 的效果，所以"无继承/default privilege 回流"由迁移自身在运行时证明，而不只是注释。

### 2. S2 — claim/dispatch/verdict 信任边界

**位置：** DDL PART A、C.5a–C.5b、E.5/E.5d/E.5e、F.3/F.4；设计文档 §11.18。

| 环节 | 主体 | 数据库证明 |
|---|---|---|
| 入队 | `nomi_runtime` | 仅 EXECUTE `nomi_enqueue_scan_job`；校验版本、附件归属与摘要、actor writer membership、version-scoped 幂等键、无重复活跃 job |
| 领取 | `nomi_scanner` | `nomi_claim_scan_jobs`，`FOR UPDATE SKIP LOCKED`，15 分钟 lease，生成 32 字节随机 nonce，只存 SHA-256 到 `scan_job_dispatch_proof`，返回原始 nonce 一次 |
| 回调 | 受信回调服务（持有 scanner 凭证） | provider 签名/MAC 由该服务用自己的密钥验证，数据库不验证；服务调用 `nomi_apply_scan_verdict(..., nonce)` |
| 判定 | `nomi_scanner` | 校验 `session_user`、submitted、live lease、唯一 active proof、nonce 哈希、未过期/未消费/未失效，然后同一事务内消费 proof 并写 job/state/projection |
| 失败 | `nomi_scanner` | `nomi_fail_scan_dispatch` 同样校验 nonce，job→error、nonce 烧毁，下一次 claim 生成新 proof |

明确边界（文档与 DDL 一致）：

- `nomi_runtime` 对 claim/verdict/fail **无 EXECUTE**，对 proof 表**无任何权限**，无法读取或伪造 nonce；即使它插入 job 的权限被误恢复，E.5b 也拒绝。
- 数据库**不能**认证外部 provider，也**不能**区分"合法 scanner"和"持有 scanner 凭证的攻击者"。设计明确要求独立可信回调服务保存 scanner 凭证并验证 provider 签名/MAC；若该服务与 API 共用进程/凭证边界，则本设计不成立。该限制写在 §11.18 与 PART A 注释中，没有宣称 DB 能阻止 scanner 凭证泄露。
- scanner 服务必须在投递前持久化 `(job_id → nonce)`；丢失时回调 42501、版本保持 pending，重新 claim 后重扫，不会写入 clean。

### 3. S3 — maintenance 无直接 DML，改为受控 repair functions

**位置：** DDL E.8、E.9a–E.9d、F.2、F.4；设计文档 §11.16。

- `nomi_maintenance` 对 `file_asset`、`file_asset_version`、`file_asset_version_scan_state`、`platform_audit_event` **没有任何 INSERT/UPDATE/DELETE**；只保留 `USAGE` + `SELECT`（检查）与三个 repair 函数的 EXECUTE。
- E.1/E.2/E.3a/E.5a 不再接受 `nomi_maintenance`，只接受 `nomi_migration`；repair 函数由 `nomi_migration` 拥有，因此函数内 DML 通过，维护角色直写即使授权恢复也被 trigger 拒绝。
- 三个函数均验证：
  - `nomi_repair_file_asset_owner`：资产存在、enterprise_owned、当前 owner 等于票据中的 expected owner、新企业存在且 active、新旧不同；
  - `nomi_delete_file_asset_version`：版本存在、asset 与 sha256 等于票据值、无 attachment/job/product_image 引用，才删除 scan-state + version；
  - `nomi_repair_scan_state`：版本与 canonical state 存在、当前状态等于 expected、目标状态映射合法；`clean/available` 必须有同版本、同摘要、terminal clean 的 evidence job；`pending` 必须有 live job。
- 每次修复在同一事务内调用内部 `nomi_write_maintenance_audit` 插入审计；审计失败抛出异常使修复整体回滚。该 helper 的 EXECUTE 已从 PUBLIC/runtime/maintenance/operator/scanner 全部撤销，F.4 断言 maintenance 不能直接调用，因此不存在"可自由写审计"的替代路径。

### 4. S4 — 操作者真实身份、临时窗口与票据

**位置：** DDL C.5c–C.5d、E.9a；设计文档 §11.12、§11.16。

- 新增 `maintenance_authorization`：`operator_role`、`ticket_ref`、`reason`、`window_start/window_end`、`granted_by_role`、`revoked_at`。
- `nomi_require_maintenance_authorization` 要求 `session_user='nomi_operator'`、该登录存在未撤销且 `now()` 在窗口内的授权行、传入 ticket 与行一致；否则 42501，尚未发生任何 DML。
- `platform_audit_event` 增加 `actor_db_role`、`actor_db_session_user`、`authorization_id`、`ticket_ref`；审计行写入真实 login（session_user）、执行写入的 definer（current_user）、授权行、票据、旧/新值与 reason。
- 谁 bootstrap/grant/revoke：仅数据库/角色管理员（CREATEROLE 或 ADMIN OPTION）创建角色、授予 `nomi_maintenance` → `nomi_operator`、插入授权行；窗口结束后 `UPDATE revoked_at` 并 REVOKE。迁移只断言 runtime 不是成员，从不执行 grant/revoke；API 与 scanner 无法访问授权表。
- 未解决残余：审计表 owner 仍可改行；数据库层对 owner 的 append-only 需要独立不可变审计存储，文档已写明。

### 5. 权限/所有权矩阵

设计文档 §11.17 给出逐对象矩阵（runtime/scanner/maintenance/operator × 表与函数），并覆盖：

- 所有新增/修改对象的 owner 均为 `nomi_migration`；F.4 断言受保护表与 SECURITY DEFINER 函数 owner 不是应用角色。
- 所有 SECURITY DEFINER 函数固定 `search_path = pg_catalog, public`；F.4 断言缺失即中止。
- F.3a 循环撤销所有 `nomi_*` 函数的 PUBLIC EXECUTE，再按矩阵授予角色。
- trigger bypass：表 owner 可 `DISABLE TRIGGER` 或 `session_replication_role=replica`；应用角色既非 owner 也非 superuser（PART A 断言），因此 bypass 只能由 migration/DBA 身份实施，属于可审计的管理动作，不是 API 路径。
- migration executor：`nomi_migration` LOGIN/NOCREATEROLE/无 ADMIN OPTION/非 superuser，拥有表与函数，但迁移不给自己额外能力。

### 6. 测试状态（区分 STATIC / PG16 / HTTP / E2E）

| 类别 | 状态 | 说明 |
|---|---|---|
| STATIC | **PASS（有限）** | `$$` 配对 64/32；18 个 function + 14 个 DO block；C.5a–C.5d 的 7 条普通 DDL 由 `sqlglot` PostgreSQL 方言解析通过（不含 PL/pgSQL 函数体）。 |
| PG16 DDL/权限/负向 | **NOT RUN** | 未连库，未执行任何 SQL 或 Alembic；§11.19 的 25 条用例全部未运行。 |
| HTTP/API | **NOT RUN** | 本任务不含应用代码，未启动服务。 |
| E2E/浏览器 | **NOT RUN** | 未运行前端、未运行 scanner worker/provider。 |

### 7. 自检

| 检查项 | 结果 |
|---|---|
| 提交前重读 PR #8 `dc83979` / PR #6 `4795a90` | PASS（无漂移） |
| runtime 对 job 的 INSERT/UPDATE/DELETE/TRUNCATE 显式 REVOKE | PASS（F.1） |
| F.4 证明无继承/default-ACL/列级回流 | PASS（设计断言） |
| runtime 无 claim/verdict/fail EXECUTE、无 proof 表权限 | PASS（F.3/F.4） |
| verdict 需一次性 nonce + live lease + active proof | PASS（E.5） |
| 明确 DB 不认证 provider、scanner 凭证泄露限制 | PASS（§11.18） |
| maintenance 无 owner/version/scan-state 直接 DML | PASS（F.2/F.4 + trigger） |
| 每个 repair 同事务强制审计、失败回滚 | PASS（E.9） |
| 真实操作者身份 + 临时窗口 + ticket | PASS（C.5c/C.5d/E.9a） |
| OLD 终态保护与 revoked_at 单向保留 | PASS（E.5a/E.3a） |
| 仅两份设计文档变更 | PASS |
| 未合并/部署/迁移/连库/改代码 | PASS |

### 8. 变更规模

- 2 files changed, 1,407 insertions(+), 123 deletions(-)：DDL 1,247/89，设计文档 160/34（`git show --stat 227ed41`）。
- 未修改 `frontend/src/app/enroll/page.tsx`，未触碰 PR #2/#6。

### 9. 结论

REV5-003 的 2 项 P1 与 1 项 P2 已按"设计/DDL 层"修复：runtime 失去全部 job DML 与 scanner API，verdict 绑定一次性 nonce/lease/proof，maintenance 改为三个强制审计的 repair functions，并补齐权限/所有权矩阵与负向测试。所有 PG16/HTTP/E2E 测试均为 NOT RUN；请在提交后基于新 HEAD 由 Workbuddy 与豆包独立复审。
