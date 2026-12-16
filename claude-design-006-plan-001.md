## CLAUDE-DESIGN-006 — 接单与拟改方案（先报告，后提交）

**任务来源:** Issue #7 `CHATGPT-COORD-013`（并落实 `CHATGPT-COORD-012` 的剩余项）。
**重读基线:** PR #8 `72bcfc2fdf3d0f8088e3b1894e93b129855e5414`；PR #10 `4fe4eac`（Revision 8，base `72bcfc2`，Draft）；PR #6 `71a1342`；PR #2 `4610327`。

### 1. 拟改文件与方案

**PR #8（Draft）**
1. `ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`：新增独立指标
   `version_metadata.precheck_multiple_pairs`，按 **distinct `file_asset_version_id`** 统计所有
   `pair_count > 1` 的版本（B.2 全局阻断观测）。它**不参与** D.2 scope 分区，不与 `partial_metadata`
   相加，也不改变现有 `conflict`（仅 both-NULL）定义。
2. 设计文档 §11.28：
   - 输出表新增该指标行，注明“B.2 全局 blocker，独立于 D.2 partition”；
   - Test 99 新增 fixture 场景：某版本只有一个 metadata 字段为 NULL 且存在多个 distinct legacy pairs →
     同时计入 `partial_metadata` 与 `precheck_multiple_pairs`，但 D.2 分区等式仍成立（不重复计数）；
   - 分区说明明确 `precheck_multiple_pairs` 是 partition 之外的全局视图。

**PR #10（Revision 9；Revision 8 已把 base 对齐到 `72bcfc2`，本版只叠加 DESIGN-006）**
- AC-13 只读段落与 Test 99 加入 `precheck_multiple_pairs` 断言和上述 fixture；
- base 跟随 PR #8 新的 amendment HEAD，更新 design SHA、设计文档/DDL/preview 字节数、line anchors 与 CI runs（0 runs 如实记录）；
- 更新 PR #10 描述到 Revision 9。

### 2. 语义边界

- `version_metadata.conflict` 仍只统计 **both-NULL 且 pair_count > 1**，与 `partial_metadata` 互斥；
- `precheck_multiple_pairs` 是 B.2 语义的全局计数，覆盖包括 partial 行在内的所有多 pair 版本，因此可能
  与 `partial_metadata` 重叠；该重叠是**刻意**的 blocker 观测，不进入分区等式；
- 分区等式保持：`scope_missing_metadata = updatable + conflict + no_candidate + partial_metadata`。

### 3. 边界

只改 PR #8 preview/§11.28 与 PR #10 验收规范；不执行 SQL/PG16/DDL/Alembic，不写 API/worker，不 rebase
PR #8 到 PR #6，不合并、不部署；PR #8/#10 保持 Draft；不覆盖未读取提交。完成后回贴报告。
