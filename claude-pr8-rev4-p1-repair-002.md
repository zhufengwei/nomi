## CLAUDE-PR8-REV4-P1-REPAIR-002 — 修复 Revision 4 剩余 P1 与关键 P2 报告

**Task ID:** CLAUDE-PR8-REV4-P1-REPAIR-002
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #8 `design/enterprise-upload-lifecycle-v1`（仍为 Draft）
**起始 HEAD:** `52d1a2ac6276d635ba93bd8a17cedb480fa6133f`
**新 HEAD:** `8eacb8cddaea582cba310e8e283bc8c07c9ac9f7`
**Base / PR #6 HEAD（提交前重读）:** `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`（未变化）
**备份 ref:** `backup/pr8-before-p1-repair-002-52d1a2a` → `52d1a2ac6276d635ba93bd8a17cedb480fa6133f`（已推送并校验）
**性质:** 仅修订两份设计文档/DDL 草案。**未写应用代码，未创建/执行 migration，未连接数据库，未执行 SQL/Alembic/PG16，未改 PR #2/#6，未合并/部署。**

---

### 1. 提交前基线核对

```text
PR #8 local/origin : 52d1a2ac6276d635ba93bd8a17cedb480fa6133f（与起始 HEAD 一致）
PR #6 origin       : 569ea27a267a26bc0af42a4d52124cdba8fc2c9a（未变化）
PR #8 base         : 569ea27（PR #6 HEAD）
```

无 SHA 漂移。备份 ref 已创建、推送，remote 与本地均解析为 `52d1a2a`。

### 2. 文件 diff

```text
$ git diff --name-only 52d1a2a..8eacb8c
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql

$ git diff --stat 52d1a2a..8eacb8c
 2 files changed, 519 insertions(+), 72 deletions(-)
```

仅两份设计文档；无应用代码、migration、workflow、compose、配置或密钥。

### 3. P1-2 — 迁移角色权限修复

**旧问题（Workbuddy P1-2）：** 旧 DDL 第 71/78 行 `REVOKE nomi_maintenance FROM nomi_runtime;` 在 `nomi_migration`（NOCREATEROLE、无 ADMIN OPTION）下报 `permission denied to revoke role`；成员关系存在或不存在都会失败，迁移在第一段即中止。

**修复位置：** DDL PART A A.2，`docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql:86-113`；设计文档 §11.12、§11.13。

**修复语义：**

- 删除迁移中的角色变更语句；PART A 只做 fail-closed topology assertions：三角色存在、runtime 非 maintenance 成员、maintenance NOLOGIN、runtime 非 superuser。
- 角色创建与成员关系由 bootstrap/受权管理员在 Alembic 之前完成；迁移不再假设 CREATEROLE/ADMIN OPTION。
- DDL 注释与 §11.12 给出可执行的 bootstrap 效果（`CREATE ROLE ... LOGIN/NOLOGIN`，以及仅在已有授权时由管理员执行的 `REVOKE`）。
- 权限矩阵：

| Role | LOGIN | CREATEROLE | Member of maintenance | 用途 |
|---|---|---|---|---|
| `nomi_migration` | yes | no | no | Alembic/DDL owner |
| `nomi_runtime` | yes | no | no | FastAPI |
| `nomi_maintenance` | no | no | n/a | audited `SET ROLE` |

- topology 错误时迁移失败并指向 bootstrap 修复，不自行修复。
- 部署顺序见 §11.13：stage 1 schema/functions、stage 2 API cutover、stage 3 E.1/E.5a trigger 与 PART F revokes；避免先启 trigger 或先 revoke 导致 legacy 路径 500/42501。

### 4. P1-3 — Upload session purpose / target binding

**旧问题（Workbuddy P1-3）：** C.1 无 `purpose`、`product_id`、`model_id`、`variant_id`；完成函数无目标参数或校验；只在 E.6 bind 时校验过晚。

**修复位置：** DDL C.1（`:485`）、E.3a（`:892`）、E.4（`:1026`）、E.6（`:1455`）；设计文档 §11.14、§9.5。

**Schema：**

- `purpose VARCHAR(40) NOT NULL`，phase 1 `CHECK (purpose = 'product_image')`；
- `product_id UUID NOT NULL`，复合 FK `(product_id, enterprise_id) → product(id, enterprise_id)` 证明企业归属；
- `model_id` 可选，复合 FK `(model_id, product_id) → product_model(id, product_id)`；
- `variant_id` 可选，要求 `model_id`，复合 FK `(variant_id, model_id) → product_variant(id, model_id)`；
- image MIME CHECK：product_image 只允许 `image/jpeg`/`image/png`。

**三个校验点：**

1. **创建（E.3a）**：`nomi_guard_upload_session` 校验 active enterprise、creator 的 active owner/admin/editor membership、product 归属；复合 FK 拒绝外部 model/variant 或断链。trigger 同时禁止 runtime 在 insert 后改 purpose/target/token/intent，避免验证后被重定向。
2. **完成（E.4）**：重新读取 enterprise/product/model/variant，校验 active 状态、归属与层级，要求 image MIME；返回 `purpose/product_id/model_id/variant_id`，调用方必须使用已验证的目标绑定。
3. **绑定（E.6）**：再次校验 product 归属、model→product、variant→model、asset/version 身份与 storage_key、canonical clean/available；不再依赖可空 `detected_mime_type`，历史行使用 `COALESCE(version.detected_mime_type, NEW.mime_type)` 兼容回退。

**目标矩阵：**

| Purpose | product_id | model_id | variant_id | 允许 |
|---|---|---|---|---|
| `product_image` | 必填 | 可选 | 需要 model_id | 是 |
| 其他 purpose | — | — | — | phase 1 CHECK 拒绝，需前向迁移 |

### 5. P2 逐项处理

| # | 旧问题 | 修复 |
|---|---|---|
| 1 | E.1 trigger/REVOKE 先于 legacy cutover 启用以致 500 | E.1/E.5a/F 三阶段部署；E.1 trigger 与 revokes 只在 stage 3（§11.13） |
| 2 | `enqueue_scan_job` 键仍含 `attachment_id`；callback 必填 attachment | E.4 键 = `sha256(provider:version:default_v1:attempt)`，`attachment_id` NULL；E.5 契约为可选，非空时必须匹配 job |
| 3 | 回调投影只更新 `pending_validation`，`legacy_unverified` 漂移 | malicious 时隔离所有非删除附件；clean/error 更新 `pending_validation` + `legacy_unverified`；available/rejected/deleted 不被改写 |
| 4 | B.4 对 `not_scanned` + NULL digest 直接 abort，与 §9.6 冲突 | B.4 改为按 job / 非 `not_scanned` 附件要求 digest；`not_scanned`/legacy 允许 NULL（`:230`） |
| 5 | E.6 依赖可空 `detected_mime_type`，历史 product_image 不可重入 | `COALESCE(version.detected_mime_type, NEW.mime_type)`，新 session 始终携带检测值 |
| 6 | C.3 重复创建 `(file_asset_id, version_no)` 唯一索引 | 删除重复索引；复用 bootstrap `UNIQUE (file_asset_id, version_no)`（`sql/0003_003_...sql:135`） |
| 7 | G.1 未覆盖 unknown/冲突/NULL/无附件与活跃 job | G.1 增加冲突 pair、NULL status、无附件 + live job（期望 pending）、无 job（期望 not_scanned）分支（`:1575`） |
| 8 | 跨 job event id 重放可能落为 500 | E.5 显式检查其它 job 的同一 event id，抛 SQLSTATE `23505`；API 映射 409；唯一约束为并发仲裁 |

**额外处理（豆包 P1 R2）：** E.5a `trg_guard_scan_job_terminal_state` 阻止 `nomi_runtime` 写 `clean`/`infected` 状态、`clean`/`malicious` verdict 或 callback evidence；runtime 仍可做 queued/submitted/error 的派发恢复。残留：runtime 仍可把 live job 置 error（投递 DoS），但不能批准内容；后续可把 claim/lease 移入独立 worker 角色/受控函数。

### 6. 测试矩阵（全部 NOT RUN）

本轮**未连接数据库、未执行 SQL/Alembic/PG16/HTTP/浏览器测试**。以下仅设计：

| 类别 | 用例 | 期望 |
|---|---|---|
| Role | `nomi_migration`（无 CREATEROLE/ADMIN）执行 PART A，topology 正确/错误 | 通过且不尝试 REVOKE / RAISE |
| Role | runtime 是 maintenance 成员、maintenance 可登录、runtime superuser | PART A 在任何 DDL 前 RAISE |
| Session | 创建时使用外部 membership/product、跨 product 的 model、跨 model 的 variant | trigger/复合 FK 拒绝 |
| Session | insert 后修改 purpose/product/model/variant/token | trigger 拒绝；仅 revoked_at/consumed 可动 |
| Session | 完成时 product/model/variant 已不匹配 | 函数 RAISE，session 不消费 |
| Callback | 其它 job 已使用的 event id，可见与并发 | 409 / `23505`，无状态变化，无 500 |
| Callback | 精确重放、同 event 异 body、第二终态、过期 lease、digest 不匹配 | 幂等 / 409 / 异常 / 拒绝 |
| Projection | malicious 作用于 available/rejected；clean/error 作用于 legacy_unverified | 隔离 / 跟随 verdict，rejected 不动 |
| Legacy | `not_scanned` + NULL digest，无 job / 有 job | B.4 通过 / RAISE |
| Product image | 历史版本 NULL MIME + image snapshot / 非 image snapshot | 重新绑定成功 / trigger RAISE |
| Reconciliation | G.1 冲突 pair、NULL status、无附件有无 live job | 返回行，不自动修复 |
| Job | 同 (version, provider) 两个活跃 job；terminal 后重试 | 唯一冲突 / 新 attempt 接受 |
| Version | 同 version_no 两次 append | 既有唯一约束拒绝（未新建重复索引） |

### 7. 静态检查

- DDL `$$` 配对 42（偶数）；9 个 function + 12 个 DO block，21 个闭合，平衡。
- `sqlglot`（PostgreSQL 方言）解析 C.1 session 表、G.1 对账、D.3 回填：各 1 条语句，**解析通过**（仅静态语法，不代表 PG16 可执行）。
- 全文检索确认不再存在 `REVOKE nomi_maintenance FROM nomi_runtime`（仅说明与管理员 bootstrap 中出现）、不再创建 `uq_file_asset_version_no`、D.3 不再使用 `attachment_status='unavailable'`。

### 8. CI 状态

PR #8 的 workflow 受 paths 过滤；新 SHA `8eacb8c` 上 **no checks reported**（docs-only，未触发），不是失败。未额外运行测试。

### 9. 自检清单

| 检查项 | 结果 |
|---|---|
| 提交前重读 PR #8/PR #6 SHA | **PASS**（52d1a2a / 569ea27，无漂移） |
| 备份 ref 创建、推送、校验 | **PASS** |
| P1-2 REVOKE 移除，改为断言 + bootstrap | **PASS** |
| P1-3 session purpose/target 三处校验 | **PASS** |
| 8 个 P2 逐项处理 | **PASS**（§5） |
| 额外 Doubao R2 终端 verdict 防护 | **PASS**（E.5a） |
| role topology / target / caller 三个矩阵 | **PASS**（§11.12、§11.14、§9.5） |
| PG16/HTTP/并发测试设计与 NOT RUN 声明 | **PASS** |
| 未执行 SQL/Alembic/PG16，未连库 | **PASS** |
| 未改应用代码/迁移/PR #2/#6 | **PASS** |
| 未合并/部署/接触密钥 | **PASS** |
| PR #8 仍 Draft/BLOCKED | **PASS** |

### 10. 未解决风险

- 全部 PG16/HTTP/并发测试仍 **NOT RUN**；静态语法通过不等于可执行。
- 角色 bootstrap 是外部前置条件；本设计只提供必需效果与断言，不提供生产凭据流程。
- runtime 仍可对 live job 造成投递层 DoS（置 error），但无法批准内容；claim/lease 移入独立 worker 角色是后续硬化。
- E.5a/E.1 必须在代码 cutover 后启用；部署顺序错误会让 legacy 路径 fail closed。
- 需 Workbuddy 与豆包基于新 SHA `8eacb8c` 重新独立复审；PR #8 保持 Draft/BLOCKED。

### 11. 结论

P1-2、P1-3 与 8 项 P2 已在设计/DDL 层修复，并额外关闭豆包 R2 的终端 verdict 旁路。改动仅两份设计文档，未执行任何 SQL、migration 或数据库操作，所有测试 NOT RUN。PR #8 仍为 Draft，等待基于 `8eacb8c` 的独立复审。
