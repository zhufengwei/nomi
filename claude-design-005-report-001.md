## CLAUDE-DESIGN-005 — 设计闭环完成报告（PR #8 只读 preview + PR #10 Revision 7）

**任务来源:** Issue #7 `CHATGPT-COORD-008` + `CHATGPT-COORD-009`（派单 `CLAUDE-DESIGN-005`）。
**先报告后提交:** 拟改文件/方案已在 Issue #7 #7610556493 先行报告，然后才提交变更。
**开工前重读:** PR #2 `4610327`；PR #6 `71a1342ac4e037726832fcb3749ec7626006d340`；PR #8 `381d3dadf1f41b72b8570a3ae5a3bada9c60e275`；PR #10 `d78d612ceafc48a9ea6973f94579177c9f56f193`。均未漂移。

### 1. PR #8 — 只读 backfill preview（新 HEAD `2ac0611`）

**提交:** `2ac061178684a7fc3b6c4bc7910d33267465f433`（3 files, +363/−1；仍是 Draft）。

- 新增 `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`（12,210 B）：
  - `BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY; … ROLLBACK;`，无 DDL/DML、无显式锁、不被迁移调用；
  - 每个 `(stage, metric, class)` 一行，`stage ∈ {owner, version_metadata, scan_state}`；
  - owner：scope / already_owned / scope_null_owner / B.1 precheck 分类 / updatable / conflict / no_candidate；
  - version_metadata：scope_missing_metadata / updatable / conflict / no_candidate / partial_metadata；
  - scan_state：total_versions / would_insert / would_skip_existing / conflicting-pair blockers / deleted-without-timestamp blockers / `classification` / `would_insert_classification` / `source_mapping`；
  - `source_mapping` 直接暴露 `error/pending_validation -> error/unavailable` 与 `error/rejected|deleted -> unknown/unavailable`。
- 设计文档新增 **§11.28 Backfill preview contract**（L1502）：运行命令、输出 schema、快照/锁语义、D.3 映射权威表、与 D.1–D.3 的逐字同步规则、测试 #99/#100/#102 的具体断言。
- DDL：PART D 头注释**同一行**加入 preview 指针（不增行）；文件末尾追加说明块（+13 行，位于 F.5 之后）。
- **锚点未移动**：在 `2ac0611` 逐行复核 F.4 L3847/L3854/L3859、F.5 L4382/L4389/L4394、F.4b L4137、F.5b `IF` L4487 / `FOREACH` L4488、B/D L308/L560/L1067/L1111/L1131；设计 §11.24–§11.27 仍为 L1311/L1351/L1392/L1437。
- 文件大小：设计文档 **202,218 B**；DDL **222,883 B**（4,922 行）；preview **12,210 B**。
- CI：`2ac0611` **0 workflow runs**（docs-only，Actions API 核对），不宣称通过。

### 2. PR #10 — 验收规范 Revision 7（新 HEAD `2cf916e`）

**提交:** `2cf916e`（1 file, +158/−74；spec 854 行）。PR #10 已重放到 PR #8 `2ac0611` 之上，base = `2ac0611`，保持 Draft；`2cf916e` **0 workflow runs**。

- **B — AC-13 与真实 preview 对齐**：AC-13.3/13.4 删除“dry-run 开关”假设，改为 §11.28 只读 preview；测试 #99/#100/#101/#102 写入命令、输出字段与断言（#99 两次 preview 输出一致且零写入；#102 回填实际影响 = preview 的 `updatable`/`would_insert`，重跑为 0）。
- **C — #115 收窄**：按 D.3 映射表断言 `pending+pending_validation → pending/unavailable`；`error+pending_validation → error/unavailable`；`error+rejected`、`error+deleted → unknown/unavailable`；明确不再声称所有 error 源行都等于 canonical error。
- **E — F.5b 锚点统一**：注释 L4473、gate `IF` L4487、`FOREACH` L4488；§3/AC-11/风险表/§10 全部写清，不再混用 L4487/L4488。
- **B 之外**：覆盖表、§5 清单、§7 delta log、§8/§9 同步更新；§10 自检新增 Revision 7 条目（含 preview 谓词逐行比对与依赖边界计算）。

### 3. PR #8 ↔ PR #6 依赖分析（COORD-009）

| 项 | 结果 |
|---|---|
| merge-base (`2ac0611`, `71a1342`) | `9de9b20` |
| 缺失提交 | 仅 `71a1342`（OWN-044） |
| 变更文件 | `postgres-init-roles.sh`、`grant_runtime_role.sql`、`database-schema.yml`、`compose-ci.yml`、`docs/deployment/DATABASE_ROLES_V1.md`（+108/−4） |
| 冲突风险 | 与 PR #8 的 `docs/architecture/**` **路径不相交**，预计 0 冲突 |
| 本次动作 | **未 rebase、未强推**。PR #8 是设计分支，不 vendor PR #6 实现代码；事实依赖已按 `71a1342` 记录。边界与未来 rebase 步骤（等 OWN-044 接受/冻结后一次完成）写入 spec §7.1。 |

### 4. fixture `SOURCE_SHA`（任务 D）

- `SOURCE_SHA: d945733…` 是 fixture 复制 C.1 的**来源版本**，不是分支 tip。`check_upload_session_fixture.py` 要求 fixture = C.1@SOURCE_SHA = C.1@PR #8 tip。
- 本次直接比较：C.1 在 `d945733` 与 `381d3da` 完全相同（**4,771 B，逐字一致**），因此检查器语义成立，**无需更新**；未改 PR #6。
- 仅当 C.1 本身变化时才重新同步并 bump SOURCE_SHA；该规则已写入 spec §6 与 §10。

### 5. 静态自检（本次实际执行）

| 项 | 结果 |
|---|---|
| 四个 SHA 开工前重读 | 已执行（`4610327` / `71a1342` / `381d3da` / `d78d612`） |
| PR #8 新锚点逐行打印 | 已执行（L3847/L3854/L3859/L4137/L4382/L4389/L4394/L4487/L4488；§11.28 L1502） |
| Preview 与 D.1–D.3 谓词比对 | 已执行（D.1 L1067–1101、D.2 L1111–1129、D.3 L1131–1223；映射 error 行 L1181/1187/1190） |
| 依赖边界 | 已执行：merge-base `9de9b20`、缺失 `71a1342`、5 文件 +108/−4 |
| Fixture C.1 对比 | 已执行：4,771 B，`d945733` 与 `381d3da` 完全一致 |
| CI 归属 | 已用 Actions API 核对：`2ac0611` / `2cf916e` 均 0 runs |
| SQL / DDL / PG16 / Alembic / API / E2E | **NOT RUN**（本任务禁止执行；preview 也未运行） |
| 真实数据库、合并、部署 | 未做 |

### 6. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| A：D.1–D.3 真实可执行只读 preview | PASS（设计定义） |
| B：AC-13 与 preview 一致 | PASS（规范定义） |
| C：#115 按 D.3 映射收窄 | PASS（规范定义） |
| D：fixture SOURCE_SHA 核对 | PASS（解释，无需改 PR #6） |
| E：F.5b 锚点统一 | PASS（静态） |
| COORD-009 依赖分析 | PASS（静态） |
| 任何 preview/迁移/AC 执行 | NOT RUN（0 个 VERIFIED） |

**结论:** A–E 与依赖分析均已完成；PR #8 `2ac0611`、PR #10 `2cf916e` 均保持 Draft，PR #10 base 已跟到 `2ac0611`。preview 仍是设计产物，尚未执行；全部测试仍为 **TEST DEFINED — NOT RUN**，无 AC 为 `VERIFIED`。Issue #7 继续 **BLOCKED**，等待独立复核。
