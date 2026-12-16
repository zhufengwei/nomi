## CLAUDE-PR8-REV4-REBASE-005 — Revision 4 对齐 PR #6 最新基线报告

**Task ID:** CLAUDE-PR8-REV4-REBASE-005
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #8 `design/enterprise-upload-lifecycle-v1`
**起始 HEAD:** `23d32a12bc4cb7434020db4bbfe4183c81034753`
**新 HEAD:** `a512e28849c32a3408e20539159d5dda83b2f127`
**旧 base SHA:** `8fcb02e9f3d392f3f47344421dda32b779ca540e`
**新 base SHA:** `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`（PR #6 当前 HEAD）
**备份 ref:** `backup/pr8-before-rev4-rebase-23d32a1` → `23d32a12bc4cb7434020db4bbfe4183c81034753`（已推送并校验）

**性质：** 仅设计文档 rebase 与行号对齐；未执行 DDL/SQL/Alembic，未连接数据库，未合并、未部署，未修改 PR #6。

---

### 1. 执行命令与结果

```text
$ git fetch origin
$ git rev-parse HEAD
23d32a12bc4cb7434020db4bbfe4183c81034753
$ git rev-parse origin/fix/nomi-core-acceptance-v1
569ea27a267a26bc0af42a4d52124cdba8fc2c9a

$ git branch backup/pr8-before-rev4-rebase-23d32a1 23d32a1
$ git push origin backup/pr8-before-rev4-rebase-23d32a1
* [new branch] backup/pr8-before-rev4-rebase-23d32a1

$ git rebase origin/fix/nomi-core-acceptance-v1
Successfully rebased and updated refs/heads/design/enterprise-upload-lifecycle-v1.
```

- 8/8 提交干净应用，**无冲突**；未出现需要人工解决的文件。
- rebase 后新增一个提交 `a512e28 docs: align revision 4 evidence with PR #6 569ea27`，用于把设计中的证据行号更新到新基线。
- 推送：`git push --force-with-lease=design/enterprise-upload-lifecycle-v1:23d32a1` → `23d32a1...a512e28 (forced update)`。

rebase 后 commit 图（节选）：

```text
* a512e28 docs: align revision 4 evidence with PR #6 569ea27
* 3a8e4a4 docs: close upload lifecycle revision 3 design blockers
* 1b8d34a docs: rebase upload lifecycle design on PR #6 integration baseline
* d3a198a docs: make version sha256 the canonical scan identity
* 293af23 docs: gate owner changes by role and rebase on PR #2 head
* a7e73f1 docs: define canonical owner and version scan state
* bbf11de docs: capture upload orphan and relation idempotency risks
* 6ef3ab9 docs: record upload and scanner schema audit findings
* e6cab79 docs: propose enterprise upload lifecycle architecture
* 569ea27 fix: restrict shared file history and surface product version conflicts
```

### 2. 文档-only 校验

```text
$ git diff --name-only 569ea27..HEAD
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql
```

只有两份设计文档；无应用代码、测试、migration、workflow、compose 或配置改动。PR #8 base 现解析为 `569ea27`。

### 3. Revision 4 与 PR #6 新 HEAD 的兼容性核对

PR #6 `569ea27` 新增：共享读取者 latest-only / 不回退 / 旧 version_id 404、单事件循环并发测试、产品配置 409 前端处理。逐项核对：

| Revision 4 设计依赖 | PR #6 `569ea27` 现状 | 结论 |
|---|---|---|
| 文件上传 intent 仍要求 application | `workbench_files.py:23-32`, `:320-337` | 与设计“legacy adapter”前提一致 |
| owner 解析来自 attachment→application | `:70-84` | 设计将替换为 `owner_enterprise_id`，前提仍成立 |
| 共享读取 owner 来源 | `:91-122` | 未变；设计仍按 canonical owner 替换 |
| clean/latest-clean 校验 | `:249-281`, `:286-316` | 仍依赖 attachment；设计替换点不变 |
| 详情返回版本 | `:398-516`；新增 `SHARED_READER_LATEST_VERSION_SQL` `:206-247` | 合作方已只返回最新版本；设计 §10.8 策略已在前置层实现 |
| 下载 version_id | `:721-772` | 合作方旧 version_id 已 404；owner 历史语义未变 |
| callback attachment-first | `scanner_callbacks.py:21-33`, `:34-199` | 设计仍要求 attachment 可选，前提成立 |
| job 幂等键含 attachment_id | `scan_jobs.py:16-206` | 设计 §11.3 改为 version-based，属设计变更 |
| scanner 不可用 / 无 worker | `scanning.py:31-39`、compose 无 worker | 设计边界不变 |

设计文档更新：

- §10.1 基线与证据表行号全部改为 `569ea27` 的实际位置；
- §10.1 明确 `569ea27` 已在 attachment 层实现 partner latest-only / no-fallback / old-version-404，Revision 4 只替换状态来源，不改变调用方策略；
- §10.8 增加实现状态说明：调用方行为已实现，但 canonical scan state 仍未实现，不能把设计写成已落地；
- DDL 头注释基线与备份 ref 更新。

**设计语义无冲突**：PR #6 的历史版本策略与 Revision 4 §10.8 完全一致；PR #6 未改动 owner/scan-state 的 schema 前提，迁移链仍为 `0021 → 0022 → 0023 → 0024`（单 head）。

### 4. PR 描述与迁移链

PR #8 描述已更新：

- PR #6 HEAD/base：`569ea27`；
- Design HEAD：`a512e28`；
- 旧 HEAD 记录：Revision 4 `23d32a1`、Revision 3 `fd8cc13`；
- 备份 ref 两个；
- 迁移链不变，并注明本次 rebase 与证据行号对齐。

### 5. Workflow 状态（新 SHA `a512e28`）

| Workflow | 事件 | 结果 | Run |
|---|---|---|---|
| Backend CI | push | **success** | `48603776972` |
| Frontend CI | push | **success** | `48603776868` |
| database-schema | — | **NOT RUN** | 仅文档改动，未命中 paths |
| Compose Configuration CI | — | **NOT RUN** | 未命中 paths |

PR checks：`backend pass 1m4s`、`frontend pass 38s`。

### 6. 自检清单

| 检查项 | 结果 |
|---|---|
| 开工前重新读取 PR #6 / PR #8 实际 HEAD | **PASS**（569ea27 / 23d32a1） |
| 备份 ref 创建、推送、校验 | **PASS** |
| rebase 无冲突、8/8 提交应用 | **PASS** |
| PR #8 仅含两份设计文档 | **PASS** |
| 设计不再引用旧 SHA 行号 | **PASS**（§10.1 全部更新） |
| 未修改 PR #6 / PR #2 / main | **PASS** |
| 未执行 DDL / migration / DB | **PASS** |
| 未合并 / 未部署 | **PASS** |
| PR 描述与 SHA 一致 | **PASS** |
| 工作区干净、HEAD 稳定 | **PASS**（`origin/design/enterprise-upload-lifecycle-v1` = a512e28） |

### 7. 未解决风险

- Revision 4 的全部 PG16/HTTP 测试仍为 **NOT RUN**；本次仅静态对齐行号。
- PR #6 的共享版本策略目前基于 attachment 投影，canonical scan-state 仍是设计目标；实现仍需独立派单。
- scanner worker/provider 仍不存在，`WORKER NOT IMPLEMENTED / SCAN E2E NOT RUN` 不变。
- 若工作流未在新 SHA 上运行，属于路径过滤结果，不代表设计已验证。

### 8. 结论

PR #8 Revision 4 已安全 rebase 到 PR #6 `569ea27`，新 HEAD `a512e28`，备份 ref 完整保留，diff 仍仅两份设计文档，设计语义与最新 PR #6 行为兼容。测试未运行，实现仍 **BLOCKED**。
