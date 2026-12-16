## REV6 修复 — 角色 bootstrap 缺口与 enqueue 身份边界

**Task ID:** 对应 `CHATGPT-PR8-REV6-SPOTCHECK-001`
**起始 HEAD:** `227ed419ea338aab48d4a061386926b1c9a7cdd4`
**新 HEAD:** `404f1c61babc542952baecaab1f8b51c2ddbd774`（`404f1c6`）
**Base:** PR #6 `4795a90a783e02c904fee89bb071ff18cf98f3b9`
**性质:** 仅 PR #8 两份设计文档。未改 `backend/scripts/postgres-init-roles.sh`、未改 PR #6、未连库、未执行 SQL/Alembic、未合并/部署。

### 1. P1 — scanner/operator 角色不在现有 bootstrap 脚本中

**审查证据（已独立核实）：** `backend/scripts/postgres-init-roles.sh`（PR #6 `4795a90`）L18–L19 只定义 runtime/migration，L25 循环创建两者，L56–L58 另建 `nomi_maintenance`；没有 `nomi_scanner`/`nomi_operator`，也没有其密码/secret provisioning。而 PR #8 DDL 原文声称所有角色由该脚本创建，PART A 又把五个角色全部列为必需。

**修复位置：** DDL PART A 前置注释、A.2 bootstrap 注释；设计文档 §11.12、§11.13、§11.20。

- 删除"所有角色由脚本创建"的表述，改为两来源事实：
  - 当前脚本创建 `nomi_migration`、`nomi_runtime`、`nomi_maintenance`；
  - `nomi_scanner`、`nomi_operator` **不由当前脚本创建**，必须在迁移前由受控 bootstrap 变更（扩展脚本或独立受审阅脚本）创建。
- DDL 明确 fresh install 只跑当前脚本会在 PART A 以 `required roles missing` fail closed；这是 bootstrap 变更上线前的预期门禁。
- 设计文档新增可执行 bootstrap 流程与责任表：
  - 谁创建：DB/角色管理员（CREATEROLE 或 ADMIN OPTION）；
  - 凭证：部署 secret manager / 环境注入，禁止写入 SQL、仓库或日志；
  - 轮换：scanner 凭证由扫描服务 owner 轮换；operator 为人工 break-glass 凭证；
  - 撤销：管理员撤销 operator 的 `nomi_maintenance` membership 并置 `maintenance_authorization.revoked_at`；
  - 迁移只断言，不创建角色/密码，不 grant/revoke membership。
- 明确实施 follow-up：扩展 `postgres-init-roles.sh` 或新增等价受控 bootstrap，并增加 fresh-install PG16 测试 "bootstrap → PART A 通过"。该 follow-up **不在本设计 PR 内，NOT RUN**。

### 2. P2 — enqueue 的调用者身份只是参数自报

**审查证据（已核实原文）：** `nomi_enqueue_scan_job` 接收 `p_actor_account_id`，用其查询 membership；`session_user` 只能是共享的 `nomi_runtime`，无法证明该 UUID 是当前 HTTP 已认证用户。原注释"A runtime credential alone cannot enqueue scans for an arbitrary tenant's version id"不成立。

**修复位置：** DDL E.5c 注释/函数签名/函数内注释；设计文档 §11.18、§11.19、§11.20。

- 参数更名为 `p_asserted_actor_account_id`，签名与文档统一。
- 函数注释与文档明确：
  - 该 UUID 是**应用层断言**，由可信 API 在完成 HTTP 身份认证后传入；
  - 数据库只验证该 UUID 属于版本 owner 或申请企业的 active writer，不能证明它是调用者本人；
  - 被攻陷的 runtime 凭证可以传任意已知 writer UUID；该检查只减少正确调用方的误用/跨租户误入，**不是**对失陷 runtime 的防护，也不是 DB 级调用者认证；
  - 若需要 DB 独立证明，需独立 enqueue 服务身份或 runtime 不可伪造的签名断言，列为 phase-2 residual，本设计不宣称已实现。
- 负向测试重新分类：
  - #24：传入无 writer membership 的 UUID → 42501（DB consistency check）；
  - #25：传入另一租户 writer 的 UUID → **函数接受**，归类为 API 授权测试，任何报告不得写成 DB 拒绝；
  - #26：重复 enqueue → 返回既有 job，`job_created=false`。
- scanner nonce 边界不变：enqueue 只产生一次扫描，不能产生 clean verdict。

### 3. 自检

| 检查项 | 结果 |
|---|---|
| 起始 HEAD 重读 | PASS（`227ed41`，无漂移） |
| 不再声称脚本创建 scanner/operator | PASS（DDL 77 行起、§11.12） |
| bootstrap 责任、凭证来源、轮换、撤销 | PASS（§11.12 表） |
| fresh-install 失败模式与 follow-up 明确 | PASS（§11.13 stage 0、§11.20） |
| enqueue 参数改名且不再宣称 DB 认证 | PASS（DDL E.5c、§11.18） |
| 测试 #25 明确分类为 API 授权测试 | PASS（§11.19） |
| 仅两份设计文档变更 | PASS |
| 未改 PR #6 脚本/未连库/未执行 SQL/未合并 | PASS |

### 4. 测试状态

| 类别 | 状态 |
|---|---|
| STATIC | PASS（`$$` 64 个平衡；18 function + 14 DO block；文本一致性检查） |
| PG16 fresh-install / 权限 / 负向 | **NOT RUN** |
| HTTP/API 授权测试 | **NOT RUN** |
| E2E/浏览器 | **NOT RUN** |

### 5. 变更规模

- 2 files changed, 108 insertions(+), 28 deletions(-)（`git show --stat 404f1c6`）。
- 未修改 `backend/scripts/postgres-init-roles.sh`，未触碰 PR #6。

### 6. 结论

REV6 的 P1（bootstrap 角色缺口）与 P2（enqueue actor 自报身份）已在设计层修复：文档不再与仓库脚本冲突，bootstrap 前置与责任明确；enqueue 身份被如实归类为应用层断言并补充 residual 与测试分类。所有 PG16/HTTP/E2E 测试仍为 NOT RUN；请在提交后基于新 HEAD 由 Workbuddy 与豆包独立复审。
