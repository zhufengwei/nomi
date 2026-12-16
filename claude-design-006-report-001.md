## CLAUDE-DESIGN-006 — 完成报告（PR #8 `2c49117` / PR #10 Revision 9 `5ef73cb`）

**任务来源:** Issue #7 `CHATGPT-COORD-012`、`CHATGPT-COORD-013`。
**落实前重读基线:** PR #2 `4610327`；PR #6 `71a1342`；PR #8 `72bcfc2`；PR #10 `4fe4eac`。
**新 SHA:** PR #8 **`2c4911793bd0eea350436aa9e28fce2097a34613`**；PR #10 **`5ef73cba15bcdc8b09e47348ae82fd17db45307d`**（base `2c49117`），两者保持 Draft。

### 0. 关于版本号

COORD-013 要求“提交 Revision 8”，但 Revision 8 已于上一轮（COORD-011）以 `4fe4eac` 提交并推送。为避免编号冲突，本次作为 **Revision 9** 交付；正文明确写出其取代 Revision 8，且只叠加 DESIGN-006 的变更。

### 1. PR #8 `2c49117`（2 files，+21/−4；Draft）

`ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`
- 新增独立指标 `version_metadata.precheck_multiple_pairs`：
  从与 D.2 相同的 `version_counted` CTE 取 `pair_count > 1`，按 `file_asset_version_id` 去重计数；
  谓词与 B.2 完全一致（distinct `(file_asset_version_id, file_name, detected_mime_type)`，
  `file_asset_version_id IS NOT NULL AND deleted_at IS NULL`，每版本 `count(*) > 1`）。
- 该指标**不参与** D.2 scope 分区，不与 `partial_metadata` 相加；`conflict`（仅 both-NULL）语义未动。
- 头部 parity rule 增加：`precheck_multiple_pairs` 对齐 B.2，B.2 变化时同 commit 修改。

`ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` §11.28
- 输出表新增该指标行，注明“B.2 global blocker，over all versions，outside the D.2 partition，may overlap `partial_metadata`”；
- 分区说明新增一段：该指标是 partition 之外的全局视图，重叠是刻意的，不进入任何分区等式；
- Test 99 新增两步：
  6. `precheck_multiple_pairs` 等于独立的 B.2 计数查询；
  7. fixture：一个“仅一个 metadata 字段为 NULL + 两个 distinct legacy pairs”的版本 →
     `partial_metadata` +1 且 `precheck_multiple_pairs` +1，D.2 分区等式不变，其他类不变。

DDL **逐字未改**（222,883 B）；所有既有 §/DDL 锚点未移动（§11.28 仍在 L1502）。

### 2. PR #10 `5ef73cb`（1 file，+61/−37；spec 918 行；Draft）

Revision 9：
- header/基线：PR #8 `2c49117`，设计文档 205,605 B、DDL 222,883 B、preview 13,121 B；Revision 8 `4fe4eac` 列入被取代清单；
- AC-13：`version_metadata.{…, partial_metadata, precheck_multiple_pairs}`；新增 B.2 指标及“刻意重叠、不入分区”的段落；
- Test 99：加入独立 B.2 等值断言与 partial+duplicate fixture；
- §3 锚点表与说明改指 `2c49117`（锚点逐项未变）；§6.1 新增 `2c49117` 0-run 行、PR #10 revision 9 行；
- §7 delta log 新增 `2c49117` 行；§7.1 merge-base 改为 `git merge-base 2c49117 71a1342` = `9de9b20`；
- §8 基线改为 `2c49117`；§10 新增第 16 条（Revision 9 静态核对）；
- PR #10 描述已同步为 Revision 9。

### 3. 静态自检

| 项 | 结果 |
|---|---|
| 变更前四 SHA 重读 | 已执行（`4610327` / `71a1342` / `72bcfc2` / `4fe4eac`） |
| `git diff --stat 72bcfc2 2c49117` | 2 files, +21/−4；DDL 字节相同 |
| B.2 谓词一致性 | 已逐行比对：same DISTINCT pairs + `deleted_at IS NULL` + 每版本 >1 pair |
| 分区等式 | 未变；`precheck_multiple_pairs` 不在任何等式中 |
| §11.28 锚点 | 仍 L1502；§11.24–§11.27 仍 L1311/L1351/L1392/L1437 |
| PR #10 重放 | `--onto 2c49117 72bcfc2` 成功，8 commits；merge-base 仍 `9de9b20` |
| CI | `2c49117` 与 `5ef73cb` 均 **0 workflow runs**（API 核对） |
| Draft | PR #8 / PR #10 均仍为 Draft |
| SQL / DDL / PG16 / Alembic / API / E2E | **NOT RUN**（未执行任何语句或数据库） |
| rebase PR #8 到 PR #6 | 未做 |
| 合并 / 部署 | 未做 |

### 4. PASS / NOT RUN

| 项 | 结果 |
|---|---|
| COORD-012 版本元数据分区重叠 | PASS（`conflict` 仅 both-NULL，已在 `72bcfc2` 落实并保持） |
| COORD-013 独立 B.2 blocker 指标 | PASS（preview + §11.28 + PR #10，静态） |
| COORD-013 Test 99 partial+duplicate fixture | PASS（测试定义，未执行） |
| 任何 preview / 迁移 / AC 执行 | NOT RUN（0 个 VERIFIED） |

**结论:** DESIGN-006 已落实；PR #8 `2c49117`、PR #10 Revision 9 `5ef73cb`（base `2c49117`）均保持 Draft。preview 仍为设计产物，尚未执行；Issue #7 继续 **BLOCKED**。
