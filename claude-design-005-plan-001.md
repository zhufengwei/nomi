## CLAUDE-DESIGN-005 — 接单与拟改方案（先报告，后提交）

**任务来源:** Issue #7 `CHATGPT-COORD-008` + `CHATGPT-COORD-009`。
**重读基线（开工前）:** PR #2 `4610327`；PR #6 `71a1342ac4e037726832fcb3749ec7626006d340`；PR #8 `381d3dadf1f41b72b8570a3ae5a3bada9c60e275`；PR #10 `d78d612ceafc48a9ea6973f94579177c9f56f193`。均未漂移。

### 1. 拟改文件与方案

**PR #8（设计分支，仍为 Draft，不改设计语义）**
1. 新增 `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`：只读预检脚本，`BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY; … ROLLBACK;`，不写数据、不改变 migration state、不被迁移调用。
2. 设计文档追加 **§11.28 Backfill preview contract**：脚本路径/运行命令、输出 schema（`stage, metric, class, value`）、D.1–D.3 各阶段指标、D.3 映射分类计数、快照/锁语义、与正式 backfill 的同步规则，以及测试 #99/#102 的具体命令与断言。
3. DDL：PART D 头注释**同一行**加入预览指针（不增行）；文件末尾追加预览说明块（不移动 F.4/F.5 锚点）。

**PR #10（验收规范 Revision 7）**
- AC-13.3/13.4 改为引用真实 preview 方案；测试 #99/#100/#102 写入具体命令、输出字段与断言；
- AC-05.6 / #115 按 D.3 映射表收窄：`pending+pending_validation → pending/unavailable`；`error+pending_validation → error/unavailable`；`error+rejected`、`error+deleted → unknown/unavailable`；不再宣称所有 error 源行都等于 canonical error；
- 统一 F.5b 锚点：注释 L4473、`IF` L4487、`FOREACH` L4488，引用时写清“gate IF / FOREACH”；
- 更新 PR #8 新 HEAD、设计文档/DDL 字节数、PR #10 base 与 §6.1 CI 证据。

### 2. Preview 语义要点

- **只读保证**：事务级 `READ ONLY` + 末尾 `ROLLBACK`；任何写语句在该事务内都会直接报错，迁移路径不引用该文件。
- **快照语义**：`REPEATABLE READ` 提供稳定 MVCC 快照；它是**预检快照**，不是与稍后迁移的强一致承诺。在测试的静默库中，#102 断言“正式 backfill 的实际影响行数 = 预览的 `updatable`/`would_insert`”；并发环境下只承诺分类计数可解释。
- **输出**：每个 `(stage, metric, class)` 一行，`stage ∈ {owner, version_metadata, scan_state}`；指标含 scope/updatable/conflict/no_candidate/partial_metadata/precheck_blockers/would_insert/would_skip/source_pair→canonical 分类。
- **同步规则**：D.1–D.3 的候选/映射谓词若变化，必须在同一提交更新 preview；preview 与 PART D 的谓词必须逐字对应。

### 3. PR #8 与 PR #6 的依赖分析（COORD-009）

- `git merge-base 381d3da 71a1342` = **`9de9b20`**。
- `9de9b20..71a1342` 缺失 **1 个提交**（`71a1342`），5 个文件：`postgres-init-roles.sh`、`grant_runtime_role.sql`、`database-schema.yml`、`compose-ci.yml`、`docs/deployment/DATABASE_ROLES_V1.md`（+108/−4）。
- 与 PR #8 的 `docs/architecture/**` 改动**路径不相交**，若 rebase 预计 0 冲突；但 rebase 会改写 PR #8 全部提交 SHA、连带 PR #10 基线，且 OWN-044 目前仍是 `CODE SUBMITTED — NOT ACCEPTED`，现在 rebase 会追逐未冻结的上游。
- **本次不 rebase、不强推**。依赖边界写入报告：PR #8 设计分支不 vendor PR #6 实现代码，其事实依赖已按 `71a1342` 记录；待 PR #6 接受/冻结后再做一次 rebase，步骤与受影响文件在完成报告中给出。

### 4. fixture `SOURCE_SHA`（任务 D）

- `SOURCE_SHA: d945733…` 是 fixture 所复制 C.1 块的**来源版本**，不是分支 tip。`check_upload_session_fixture.py` 同时要求 fixture = C.1@SOURCE_SHA = C.1@PR #8 tip。
- 已核对：C.1 在 `d945733` 与 `381d3da` 完全相同（4,771 B，逐字一致），检查器通过；因此**无需更新**，也不改 PR #6。仅当 C.1 本身变化时才重新同步并 bump SOURCE_SHA。

### 5. 边界

只改 PR #8/PR #10 文档与只读 preview 设计；不写 API/worker/Alembic，不执行 SQL/DDL/PG16/数据库，不合并、不部署；不 force-push 覆盖未读取提交。完成后提交可审阅变更并回贴报告。
