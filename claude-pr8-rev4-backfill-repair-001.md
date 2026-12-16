## CLAUDE-PR8-REV4-BACKFILL-REPAIR-001 — 修复 Revision 4 回填值域错误报告

**Task ID:** CLAUDE-PR8-REV4-BACKFILL-REPAIR-001
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #8 `design/enterprise-upload-lifecycle-v1`（仍为 Draft）
**起始 HEAD:** `a512e28849c32a3408e20539159d5dda83b2f127`
**新 HEAD:** `52d1a2ac6276d635ba93bd8a17cedb480fa6133f`
**Base / PR #6 HEAD（提交前重读）:** `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`（未变化）
**性质:** 仅修订设计文档与 DDL 草案。**未执行任何 SQL / Alembic / migration，未连接数据库，未改应用代码，未合并、未部署，未接触密钥。**

---

### 1. 提交前重读 SHA 与真实值域（对应任务第 1、7 项）

```text
$ git fetch origin
PR #8 origin : a512e28849c32a3408e20539159d5dda83b2f127  （与起始 HEAD 一致）
PR #6 origin : 569ea27a267a26bc0af42a4d52124cdba8fc2c9a  （未变化）
PR #8 base   : 569ea27a267a26bc0af42a4d52124cdba8fc2c9a  （merge-base 核对一致）
```

真实 CHECK 值域证据（PR #6 `569ea27`，`backend/alembic/versions/0003_attachment_metadata.py:119-131`）：

| 约束 | 行号 | 真实值域 |
|---|---|---|
| `ck_supplier_attachment_status` | `119-125` | `pending_validation`, `available`, `quarantined`, `rejected`, `deleted`, `legacy_unverified` |
| `ck_supplier_attachment_scan_status` | `126-131` | `not_scanned`, `pending`, `clean`, `infected`, `error`, `unknown` |

并核对 0004–0024 迁移均未 ALTER / DROP 这两个约束，值域在 head 仍成立。`attachment_status` 与 `scan_status` 两列在 0003 中均为 `NOT NULL`（默认 `legacy_unverified` / `unknown`）。

**P1 根因确认：** 旧 D.3 用 `attachment_status = 'unavailable'` 作为 `pending` / `error` / `not_scanned` 三个分支的映射输入，该值不在真实值域内，分支永远不命中，对应版本会静默落入 `unknown`。任务描述中的 P1 属实。

### 2. D.3 重写（对应任务第 2、4 项）

D.3 现在把真实 `(scan_status, attachment_status)` 组合放入字面 `mapping` 表，并以 `unique_pairs` / `conflicting` / `live_job` 区分数据形态：

- `(clean, available)` → `clean / available`（唯一可写的 `available`，且要求 `sha256 IS NOT NULL`）；
- `(infected, *)` → `infected / quarantined`：即使 attachment 投影仍是 `available` / `pending_validation` / `rejected` / `legacy_unverified` / `deleted`，感染结论也不降级、不暴露；
- `pending` / `error` / `not_scanned` / `unknown` + `pending_validation` → 对应 scan + `unavailable`；
- `not_scanned` / `unknown` + `legacy_unverified` → 对应 scan + `unavailable`；
- `not_scanned` / `error` / `unknown` + `rejected` / `deleted` → `unknown / unavailable`；
- 其余未识别组合（含 `clean` + `rejected` / `legacy_unverified`）→ `unknown / unavailable`，绝不折叠为可用；
- 同一版本出现多个不同组合 → `unknown / unavailable`（B.3 在正常迁移中已先中止）；
- 无附件且无活跃 job → `not_scanned / unavailable`；无附件但有 `queued` / `submitted` job → `pending / unavailable`；
- `sha256 IS NULL` 永远不能成为 `clean`，且 `quarantined` 分支也要求 digest 非空，避免与 `ck_favss_state_mapping` 冲突。

`ON CONFLICT (file_asset_version_id) DO NOTHING` 保持不变，重跑幂等。

### 3. 新增可执行 precheck（对应任务第 3 项）

- **B.9**：读取 `pg_get_constraintdef`，用 `regexp_matches` 提取两个 CHECK 中的所有字面量，排序后与 0003 的六个值做**精确集合比较**；值域多一个（例如加入 `unavailable`）或删除一个值都会 `RAISE EXCEPTION` 并打印实际数组。约束缺失同样中止。
- **B.10**：任何带 `file_asset_version_id` 的投影行若 `scan_status` 或 `attachment_status` 为 NULL 即中止（列为 NOT NULL，属防御）。
- **B.11**：`attachment_status = 'deleted'` 但 `deleted_at IS NULL` 的不可一致投影即中止；`deleted_at` 非空的行不进入 D.3。

B.9 断言的是**当前 catalog 的实际定义**，不是文档假设；未来若新增状态而未同步映射，迁移会 fail-closed。

### 4. 对账与 fail-closed（对应任务第 4 项）

- `available` 只有一个来源：`(clean, available)` 且 digest 非空。
- 冲突、未知组合、未识别组合全部落为 `unknown / unavailable`，不会变成 `available`。
- PART G.1 新增一个 `HAVING` 分支：**有附件但 canonical scan 为 `unknown`** 的版本会被列出，用于在开放读取前人工复核；G.1 原有 `clean` / `infected` 与投影不一致的分支保留。G.1 只读，不自动修复。

### 5. 设计文档更新（对应任务第 5 项）

`docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md`：

- 新增 §11.2.1「P1-B repair — real 0003 value domains」，含证据行号、真实值域、完整映射表、fail-closed 规则与 PG16 验收设计；
- §11.2 precheck 列表加入 B.9–B.11，并修正「冲突版本」描述；
- §11.7 说明 G.1 会列出 fail-closed 的 `unknown` 版本；
- §11.9 闭合矩阵新增一行：`P1-B repair: D.3 mapped a non-existent attachment_status='unavailable'`，状态 **DESIGN CLOSED（static + evidence）；NOT RUN**；
- §11.10 新增 B.9/B.10/B.11 与 Backfill repair 测试行；
- §11.11 状态说明记录本次修复，测试仍全部 **NOT RUN**。

`docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql`：

- 头部增加 Revision 4 repair 说明；
- 新增 B.9–B.11；
- 重写 D.3；
- G.1 增加 unknown 对账分支。

### 6. PG16 测试脚本/用例设计（对应任务第 6 项，全部 NOT RUN）

本次只给出用例设计，**没有编写或执行 PG16 测试脚本，没有连接任何数据库**。计划在一次性 PG16 实例上、应用 DDL 草案前执行：

| 用例 | 期望 |
|---|---|
| `(clean, available)` + digest | `clean / available` |
| `(infected, quarantined)` | `infected / quarantined` |
| `(infected, pending_validation / available / rejected / legacy_unverified)` | `infected / quarantined`，不暴露 |
| `(pending / error / not_scanned / unknown, pending_validation)` | 对应 scan / `unavailable` |
| `(not_scanned / unknown, legacy_unverified)` | 对应 scan / `unavailable` |
| `(clean, rejected)`、`(clean, legacy_unverified)`、未识别组合 | `unknown / unavailable` |
| `(clean, available)` 但 `sha256 IS NULL` | `not_scanned / unavailable` |
| 无附件无 job / 无附件有 live job | `not_scanned / unavailable` / `pending / unavailable` |
| 同一版本多个不同组合 | B.3 `RAISE`，迁移中止 |
| B.9 对真实值域 / 加入 `unavailable` / 删除一个值 | 通过 / `RAISE` / `RAISE`，消息含实际数组 |
| B.10 NULL 状态、B.11 `deleted` 无 `deleted_at` | `RAISE` |
| D.3 连续执行两次 | 第二次无新行，计数稳定 |

**状态：PG16 TESTS NOT RUN。** 通过静态审阅不代表迁移可执行或已被验收。

### 7. 静态检查与 CI

```text
$ git diff --name-only 569ea27..HEAD
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql
```

- 仅两份设计文档；无应用代码、测试、migration、workflow、compose、配置改动。
- D.3 语句用 `sqlglot`（PostgreSQL 方言）做语法解析：**1 条语句，解析通过**（仅为静态语法检查，不连接数据库）。
- 全文 `$$` 配对与 `$re$` 配对检查通过（38 / 4）。
- 推送：`a512e28..52d1a2a`，fast-forward，无 force。
- Workflow：docs-only 未命中 paths，**NOT RUN**（非失败）。PR #8 checks 无新增运行。

### 8. 自检清单

| 检查项 | 结果 |
|---|---|
| 提交前重读 PR #8 / PR #6 实际 SHA | **PASS**（a512e28 / 569ea27，均未变化） |
| 真实 CHECK 值域与证据行号 | **PASS**（`0003_attachment_metadata.py:119-131`） |
| D.3 不再引用 `attachment_status='unavailable'` | **PASS**（全文仅注释与 availability 合法值出现） |
| 六个真实 attachment_status 值逐一处理 | **PASS** |
| scan_status NULL / unknown / 重复组合 / 无附件有活跃 job | **PASS**（B.10 / mapping / B.3 / live_job） |
| 可执行 precheck 断言值域，不匹配 RAISE | **PASS**（B.9，精确集合比较） |
| 冲突/未知不折叠为可用 | **PASS**（仅 clean+available+digest 可得 available） |
| 对账策略 | **PASS**（G.1 unknown 分支，只读） |
| 设计文档闭合矩阵更新 | **PASS**（§11.2.1、§11.9、§11.10、§11.11） |
| PG16 用例设计且明确 NOT RUN | **PASS** |
| 未执行 SQL / Alembic / migration，未连库 | **PASS** |
| 未改应用代码、未合并、未部署、未接触密钥 | **PASS** |
| PR #8 仍 Draft | **PASS** |

### 9. 未解决风险

- 全部 PG16 测试仍为 **NOT RUN**；B.9 依赖 `pg_get_constraintdef` 的实际文本，若未来 PostgreSQL 版本改变 deparse 形式，需要重新验证正则提取。
- `infected` 与非 `quarantined` 投影组合会得到 canonical `infected/quarantined`，G.1 会将其列为投影不一致，需在开放读取前确认这是预期。
- scanner worker/provider 仍不存在，`WORKER NOT IMPLEMENTED / SCAN E2E NOT RUN` 不变。
- Workbuddy 与豆包对 Revision 4 的独立复审尚未返回；本报告不构成跨工具验收。

### 10. 结论

P1 值域错误已修复：D.3 按真实 0003 值域重写，新增 B.9–B.11 可执行断言，冲突与未知映射保持 fail-closed 并由 G.1 对账。改动仅两份设计文档，未执行任何 SQL 或数据库操作，测试全部 NOT RUN。PR #8 仍为 Draft，等待 Workbuddy 与豆包独立复审。
