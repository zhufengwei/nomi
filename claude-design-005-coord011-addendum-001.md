## CLAUDE-DESIGN-005 — COORD-010/011 补充落实报告（PR #8 `72bcfc2` / PR #10 Revision 8 `4fe4eac`）

**说明:** COORD-010 与 COORD-011 在完成报告之后到达。本补充按 COORD-011 的 7 项提交前要求逐条落实，并补上 COORD-010 要求的“不 rebase 时的显式部署前置条件”。未改设计语义，未执行 SQL/DDL/数据库。

**当前基线（落实前重读）:** PR #2 `4610327`；PR #6 `71a1342`；PR #8 `2ac0611`；PR #10 `2cf916e`。
**新 SHA:** PR #8 **`72bcfc2fdf3d0f8088e3b1894e93b129855e5414`**；PR #10 **`4fe4eac`**（base `72bcfc2`），两者均保持 Draft；`72bcfc2` 与 `4fe4eac` 均 **0 workflow runs**。

### 1. 逐条对照 COORD-011

| # | 要求 | 落实 |
|---|---|---|
| 1 | Preview 必须是纯 SELECT/CTE；不得建临时表、写临时/持久表、调用有副作用函数、获取改变业务状态的锁；`READ ONLY` 是额外保护；退出用 `ROLLBACK`；明确 psql 命令与非零退出 | 脚本头部与 §11.28 明确该约束；脚本只有 CTE + SELECT；`ON_ERROR_STOP=1` 任一错误非零退出，成功在 `ROLLBACK` 后 exit 0 |
| 2 | 三阶段候选谓词/分类与正式 backfill 逐项对照；分类互斥且总数可核对 | `version_metadata.conflict` 收窄为 **both-NULL 且 >1 pair**，四个类互斥；§11.28 写明每阶段分区：owner `scope_null_owner = updatable+conflict+no_candidate`；metadata `scope_missing_metadata = updatable+conflict+no_candidate+partial_metadata`；scan `would_insert+would_skip = total_versions` 且 `classification` 求和 = total |
| 3 | 输出字段稳定可机器断言；覆盖 stage/metric/class/value 与各阶段适用范围；D.3 需 source-status × attachment-status 映射分类 | 保持 `(stage, metric, class, value)`；§11.28 指标表逐项列出适用性；`source_mapping` 给出 `source_scan/source_attachment -> canonical_scan/canonical_availability` |
| 4 | #99 证明不改业务表、不改 Alembic version，给出命令与断言；#102 仅在静默库比较，明确非并发强一致，数据变化需重新 preview | #99 增加静态 SELECT-only 检查、三张业务表 + `alembic_version` 计数不变、只读写入失败 25006；#102 明确 quiescent DB、数据变化重新 preview、非并发保证 |
| 5 | #115 按完整 D.3 映射断言，不得把 legacy 源状态等同 canonical | 已按 `pending+pending_validation → pending/unavailable`、`error+pending_validation → error/unavailable`、`error+rejected/deleted → unknown/unavailable` 分别断言 |
| 6 | F.5b 统一引用：注释 L4473、IF L4487、FOREACH L4488，注明锚点类型 | §3/AC-11/风险表/§10 全部写清，不再混用 |
| 7 | PR #8 base 仍落后 OWN-044；先不 rebase，列为待冻结事项；fixture SOURCE_SHA 保持 | §7.1 明确边界与未来 rebase 计划；fixture 保持 `d945733`（C.1 三方一致） |

**COORD-010 补充:** §7.1 新增 **不 rebase 的显式部署前置条件**——部署必须先在目标库运行 PR #6 `71a1342` 的 bootstrap（含 `REVOKE CREATE ON SCHEMA public`）与 grant precheck，再执行 migration/F.4/F.5；跳过则数据库不在有效基线内，即使 F.4/F.5 仍会 fail closed。

### 2. 变更与核对

**PR #8 `72bcfc2`**（2 files, +26/−16）：
- `ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`：纯 SELECT 声明、psql 退出语义、`version_metadata.conflict` 互斥收窄；
- 设计文档 §11.28：分区定义、#99 静态/`alembic_version` 断言、#102 重新 preview；
- DDL 与 `2ac0611` **逐字相同**（锚点不变）。

**PR #10 `4fe4eac`**（1 file, +78/−38；spec 894 行）：
- Revision 8 header/基线：PR #8 `72bcfc2`，设计文档 203,913 B、DDL 222,883 B、preview 12,506 B；
- AC-13.3/13.4、只读段落、#99/#102 按上述收紧；§7.1 部署前置条件；§6.1 新 SHA 证据；§7 delta log 新增 `72bcfc2` 行；§10 新增 Revision 8 条目。

### 3. 静态自检

| 项 | 结果 |
|---|---|
| 四 SHA 重读 | 已执行（`4610327` / `71a1342` / `2ac0611` / `2cf916e`） |
| PR #8 新锚点 | 已逐行打印：L3847/L3854/L3859/L4137/L4382/L4389/L4394/L4487/L4488；§11.28 L1502 |
| Preview 纯 SELECT | 已静态审阅：无 CREATE TEMP/DML/DDL/副作用调用 |
| 分区互斥 | 已核对：owner/metadata/scan 三个分区等式成立 |
| 依赖边界 | merge-base `9de9b20`；缺失 `71a1342`（5 文件 +108/−4）；未 rebase |
| fixture C.1 | `d945733` 与当前 tip 一致（4,771 B），保持原值 |
| CI | `72bcfc2`、`4fe4eac` 均 0 workflow runs（API 核对） |
| SQL / DDL / PG16 / API / E2E | **NOT RUN** |

### 4. PASS / NOT RUN

| 项 | 结果 |
|---|---|
| COORD-011 第 1–7 项 | PASS（文档/脚本定义，静态） |
| COORD-010 部署前置条件 | PASS（文档定义） |
| 任何 preview/迁移/AC 执行 | NOT RUN（0 个 VERIFIED） |
| 合并 / 部署 / 真实数据库 | 未做 |

**结论:** 补充落实完成；PR #8 `72bcfc2`、PR #10 `4fe4eac`（base `72bcfc2`）均保持 Draft。preview 仍是设计产物，尚未执行；Issue #7 继续 **BLOCKED**。
