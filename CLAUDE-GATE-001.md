## CLAUDE-GATE-001 — 设计实现准入审查（只读）

**任务来源:** Issue #7 #7608639929（总协调派单）。
**审查性质:** 只读静态审查。未写业务代码、未执行 DDL/SQL/PG16/API/E2E、未改任何分支、未合并/部署、未访问真实数据库。

### 0. 固定基线（开始与结束各重读一次）

| 对象 | SHA |
|---|---|
| PR #8 head | `381d3dadf1f41b72b8570a3ae5a3bada9c60e275` |
| PR #8 base（分支 `fix/nomi-core-acceptance-v1` 当前 tip） | `71a1342ac4e037726832fcb3749ec7626006d340`（PR 元数据记录的 base SHA 仍是 `9de9b20`） |
| PR #10 head | `1ceae75e3754fd6cfa6e256288310bd4b70b8901` |
| PR #10 base | `dfcb8e283d9f646da44be1b684c45aacd691ba53`（落后 PR #8 当前 head 一个 docs-only 提交） |
| PR #6 head | `71a1342ac4e037726832fcb3749ec7626006d340` |
| PR #2 head | `4610327fa8f9c47b57696e0370f18be96603bfa2` |

读取方式：`git show <sha>:<path>` / 工作区文件逐行读取 + `grep -n`；未采信任何报告中的行号。

### 1. 设计与 PR #6 代码基线的一致性

| 设计依赖 | PR #6 现状（`71a1342`） | 结论 |
|---|---|---|
| E.11 四函数完整集合切换 | `backend/scripts/grant_runtime_role.sql:152` 定义 `nomi_membership_writers_complete()`，`:220-221` 仅在完整集合存在时撤销 runtime 直写 | 与 AC-11.6 一致；四函数本身仍**不存在**（设计-only） |
| OWN-033 catalog precheck | 同文件 `:55` 起；角色属性、membership、ownership 检查 | 已实现，AC-06/AC-07.3 的前提成立 |
| OWN-044 schema CREATE | `backend/scripts/postgres-init-roles.sh:112-113` 撤销 `public` 上 `PUBLIC`/runtime 的 `CREATE`；`grant_runtime_role.sql:128-136` 对非系统 schema 做有效 CREATE fail-closed | **PR #10 尚未覆盖**（见 §3 G1） |
| upload_session ACL fixture | `backend/scripts/upload_session_acl_fixture.sql` 7,038 B，`consumed_scan_job_id` 3 处 | 与 C.1 一致；fixture 门禁在两条 CI 实际运行 |
| 受控写表保护 | `grant_runtime_role.sql:194` 保护名单、`:220-221`/`:273` 切换判据 | 与 AC-10 设计一致；API 仍直写（见 §2） |

PR #6 CI 在 `71a1342` 的 7 个 run 全部 success（database-schema `48705483691`/`48705476917`、Compose `48705483622`/`48705476523`、Backend `48705483758`/`48705476539`、Frontend `48705483636`），但这些 run 不执行 PR #8 设计 DDL（与 PR #10 §6.1 的 Rule 4 一致）。

### 2. 设计与 PR #2 代码基线的一致性

| 设计假设 | PR #2 `4610327` 实际代码 | 结论 |
|---|---|---|
| `product_image` relation type | `backend/app/api/workbench_product_media.py:343,353,495` 使用 `relation_type='product_image'`，并插入 `file_asset_relation` | 设计 Revision 5 的 C.6 允许集合已包含该值，**一致** |
| 通用申请附件直写 | `backend/app/api/supplier_attachments.py:405,429,445` 直接 `INSERT file_asset` / `file_asset_version` / `supplier_application_attachment` | 设计要替换为受控完成函数；**仍在直写**，Stage 3 未实现 |
| membership 直写 | `backend/app/api/workbench_members.py:261,328,387,428,531` 直接 `INSERT/UPDATE enterprise_membership` | 设计 E.11 尚未实现；当前 runtime 仍需直写，**不能提前收紧 grant**（AC-11 的前提） |
| `file_asset.owner_enterprise_id` | PR #2 中不存在（`grep` 仅命中其他表）；`backend/alembic` 无该列 | 设计-only，需迁移（AC-04） |
| `file_asset_version_scan_state` | PR #2 中不存在 | 设计-only（AC-05） |
| `upload_session` | PR #2 中不存在 | 设计-only（C.1） |

**组件缺口结论：** PR #6 只实现了“ACL 门禁 + 角色自检 + fixture”这一层；PR #2 仍是旧的直写路径；PR #8 是设计。三者之间的切换（E.11 函数、完成函数、canonical owner/scan state）没有任何实现。

### 3. PR #10 AC-01…AC-11 覆盖审查

**已覆盖的维度：**

| 维度 | AC | 证据 |
|---|---|---|
| 并发完成/撤销/暂停 | AC-02.2–02.4、AC-03.4、AC-07.2/07.4 | 要求两会话 + `lock_timeout` |
| 锁顺序（enterprise 先于 membership） | AC-02.5/02.6、AC-10.8 | 与 DDL L1316/L1318 一致 |
| 权限撤销/回归 | AC-06、AC-10、AC-11、AC-07.3/07.6 | 含旧 grant 重跑失败 |
| 扫描状态/回调 | AC-05.1–05.3、AC-07.2 | lease/checksum/状态机 |
| 跨租户隔离 | AC-04.5、AC-05.4、AC-10.5 | 含 #76 |
| 历史附件兼容 | AC-05.5、退出标准 5 | 但测试未编号（G3） |
| 幂等/重放 | AC-03、AC-09、AC-11.1 | 含 #81–#84 |
| 恢复 | AC-07.6、退出标准 2/4 | 只有 grant 回归；迁移失败/回填重跑未定义（G2） |

**缺口（按严重度）：**

- **G1（P0，阻断）— schema CREATE 门禁缺失。** PR #10 全文没有 `has_schema_privilege` / `CREATE ON SCHEMA`；AC-06/AC-07 只覆盖表/列/函数。PR #6 `71a1342` 已实现 OWN-044，PR #8 `381d3da` 已在 F.4/F.5 增加该门禁；PR #10 的 AC 集必须新增一项（建议 AC-12）并更新 §6。否则验收可能通过一个“表 ACL 全绿、但 runtime 可在 public 建对象”的部署。
- **G2（P1，阻断迁移验收）— 迁移/回填的“恢复与幂等重跑”没有 AC。** 设计 PART H 要求 backfill 确定性、可重跑，D.1–D.3 有 precheck，但 PR #10 只在 AC-04 提到 backfill 是 blocker，没有测试编号、命令或期望行数；迁移失败后的 forward-only 修复也没有验收项。
- **G3（P1）— 历史附件兼容测试没有编号。** AC-05.5 / 退出标准 5 只写 “legacy regression”，测试清单 AC-05 行也没有具体测试号；需要明确“旧 supplier_application_attachment 读取/下载/clean 状态”的命令与期望。
- **G4（P1）— 跨租户/owner 变更负向测试未编号。** AC-04 的测试列是描述性的（“owner / cross-tenant / backfill”），没有 # 编号或 SQL 期望；AC-10.5 有 #76，但文件/资产侧的跨租户读取矩阵没有对应编号。
- **G5（P2）— 锚点过期。** PR #10 §3 引用 DDL L4110（F.4b）与 L4435（F.5b）；在 `381d3da` 上分别是 **L4138**（FOREACH 数组）与 **L4487–4489**（F.5b）。原因是 OWN-045 在 F.4/F.5 前插入了 schema 门禁。其余锚点（L701、L835、L1611、L1655、L1688、L1717、L3293、L3315、L3384、L3454、L3513、L3683）在 `381d3da` 仍未移动；但整个 spec 的“verified at dfcb8e2”声明已不适用于当前 head。
- **G6（P2）— §6 PR #6 事实过期。** PR #10 记录 grant script 27,343 B、谓词 L136、REVOKE L155、protected L178–179、switch L205（均为 `9de9b201`）。在 `71a1342` 上实际为 **28,106 B**、**L152**、**L171**、**L194**、**L220–221**；新增的 schema 门禁在 L128–136。另 PR #10 base `dfcb8e2` 落后 PR #8 `381d3da`。
- **G7（P2）— 旧 grant 回归只测 DML，不测 schema CREATE。** #80 只验证旧脚本重新打开表 DML；没有验证“旧脚本/手工 GRANT 重新打开 schema CREATE”时 F.4/F.5 失败。
- **G8（P2）— 退出标准未包含 OWN-044。** 退出标准 1–6 没有要求 PR #6 schema CREATE 收敛与其 CI 证据。

### 4. 阻断项分级

**P0 — 进入实现前必须解决：**

1. E.11 四函数 + 完成函数 + canonical owner/scan-state 没有任何 Alembic/DDL 实现；grant 脚本一旦在函数缺失时切换，API 将失去写路径。
2. PR #10 未覆盖 schema CREATE（G1）；验收门禁不完整。
3. 设计 DDL 从未执行；所有 PG16/API/E2E 均为 `NOT RUN` 或 `SUBMITTER REPORTED`（R-10 仍未关闭）。
4. Scanner worker/provider 仍不可运行；AC-05 的端到端 clean/available 无法产出。

**P1 — 实现顺序/验收阻断（可与 P0 并行设计，但不能跳过）：**

5. 迁移/回填的恢复与幂等测试缺失（G2）。
6. 历史附件兼容与跨租户负向测试未编号（G3/G4）。
7. PR #10 锚点/PR #6 事实过期（G5/G6）；PR #10 base 落后（需 rebase/re-anchor）。
8. 三个门禁（PR #6 predicate、F.4b、F.5b）未在同一 PG16 实例上联合验证（#85–#91 NOT RUN）。

**P2 — 文档治理（不改变设计语义）：**

9. G7/G8 的验收项补充。

### 5. 建议的分阶段实现顺序

| 阶段 | 内容 | 退出条件 |
|---|---|---|
| **P0 — 设计准入** | 修 PR #10：新增 schema CREATE AC（G1），补迁移/回填恢复、legacy/cross-tenant 测试编号（G2–G4），重锚到 PR #8 `381d3da` + PR #6 `71a1342`，更新 §6；PR #10 rebase 到 PR #8（固定 SHA 后） | PR #10 由独立复审接受；PR #8 设计仍 DESIGN ONLY |
| **P1 — 数据库前置** | 在独立分支实现 E.11 四函数迁移、完成函数、`owner_enterprise_id`、`file_asset_version_scan_state`、C.1 `upload_session`、C.6 约束；同步 fixture；跑 #71–#91（两会话、lock_timeout） | PG16 全矩阵有 run id；PR #6 predicate/F.4b/F.5b 联合通过；旧 grant 重跑失败 |
| **P2 — 迁移与回填** | 把 DDL 转成 Alembic（0024 之后），执行 B/D 段 precheck 与 D.1–D.3 回填；覆盖失败回滚/重跑幂等 | 迁移在 0024 基线 `ON_ERROR_STOP=1` 通过；回填 dry-run + 重跑无新增行 |
| **P3 — API 切换** | 上传完成改走 `nomi_complete_upload_session`；membership 改走四函数；撤销 runtime 直写；保留 legacy 附件读路径 | 受控写生效、直写路径被拒（42501）；产品图片回放控制用例通过 |
| **P4 — 扫描与兼容** | 真实 scanner worker/provider；canonical scan state 写入；历史附件/共享读取回归 | AC-05/AC-07 实际执行；legacy 回归通过 |
| **P5 — 验收与退出** | 跑 AC-01…AC-12 全部矩阵并落 run artifact；post-deploy 复检；独立复核 | PR #10 退出标准 1–6 全部满足后，才允许解除 Issue #7 BLOCKED |

### 6. 本次实际验证 / 未验证

| 项 | 状态 |
|---|---|
| 逐行读取 PR #8/#10/#6/#2 文件并 `grep -n` 核对 | 已执行（静态） |
| PR #6 `71a1342` CI run 列表 | 已读取（7 个 run 全 success） |
| PR #10 锚点在 `381d3da` 的重定位 | 已执行（F.4b/F.5b 漂移） |
| PG16 / SQL / Alembic / API / E2E | **NOT RUN**（本任务只读） |
| 设计 DDL 执行 | **未执行**；任何 workflow 也未执行 |
| 修改代码/分支/PR | 未做 |

**结论:** 设计与 PR #6/#2 的代码事实基本一致，但当前处于“ACL 门禁已实现、受控写入与迁移尚未实现”的阶段。进入实现的 P0 阻断是：E.11/完成函数/canonical 状态无实现、PR #10 缺 schema CREATE 验收、全部测试未运行、scanner 不可运行。建议先完成 PR #10 的 G1–G4 与重锚，再按 P1→P5 顺序推进；在 PR #10 退出标准满足前，Issue #7 实现保持 BLOCKED。
