## CLAUDE-PR8-DESIGN-REBASE-003 — 基于 PR #6 最新主线重整文件生命周期设计报告

**Task ID:** CLAUDE-PR8-DESIGN-REBASE-003
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #8 `design/enterprise-upload-lifecycle-v1`
**新 HEAD:** `fd8cc13db80e932a7f470f71effca86de886222c`
**Base branch:** `fix/nomi-core-acceptance-v1`（PR #6）
**Base SHA:** `8fcb02e9f3d392f3f47344421dda32b779ca540e`
**PR #2 HEAD（PR #6 base）:** `2e40d6261fa408ab2f6070c1145cb94410404a4b`
**备份 ref:** `backup/pr8-before-design-rebase-cc69336` → `cc69336002283d1c1485b298a8ed7da22f61a463`（已推送）

**性质：** 仅设计修订；未写应用代码、未新增/执行 migration、未连接数据库、未合并、未部署。所有 PG16/HTTP 测试均为 **NOT RUN**。

---

### 1. 更新方式与分支状态

| 项目 | 结果 |
|---|---|
| 备份 ref | `backup/pr8-before-design-rebase-cc69336`，远程已确认 |
| rebase | 6/6 提交干净应用到 `8fcb02e`，无冲突 |
| PR #8 base | 从 `design/page-inventory-v1` 改为 `fix/nomi-core-acceptance-v1`，使 PR #8 diff 只包含设计文档 |
| diff vs PR #6 | 仅两个设计文件：`ENTERPRISE_UPLOAD_LIFECYCLE_V1.md`、`..._DDL_DRAFT.sql` |
| PR 描述 | 已更新 base/head、备份 ref、迁移链与 Revision 3 摘要 |

当前迁移链（固定基线）：`0021_product_image_asset → 0022_group_order_integrity → 0023_product_config_version → 0024_file_visibility_shared`，单 head。设计中的未来迁移从 `0024` 之后开始，不改写既有迁移。

---

### 2. 固定 SHA 证据矩阵

| 证据 | 位置（`8fcb02e`） | 设计结论 |
|---|---|---|
| product-image trigger 依赖 attachment | `backend/alembic/versions/0021_product_image_asset.py:195-238` | session-only asset 不能绑定，必须 additive 替换 trigger |
| product media bind 依赖 attachment | `backend/app/api/workbench_product_media.py:130-166` | 无 attachment 返回 409 |
| product media list/content 依赖 attachment | `workbench_product_media.py:383-401`, `:508-541` | 只改 trigger 不够，list/content 也要切换 canonical state |
| file upload intent 要求 application | `backend/app/api/workbench_files.py:23-32`, `:272-288` | 通用企业文件无法独立上传 |
| owner 解析依赖 attachment | `workbench_files.py:68-84` | 必须改为 `file_asset.owner_enterprise_id` |
| shared reader 依赖 attachment | `workbench_files.py:91-122` | 共享读取的 owner 来源必须切换 |
| clean/latest clean 依赖 attachment | `workbench_files.py:201-233`, `:238-268` | 必须读 canonical scan state |
| 文件详情返回全部版本 | `workbench_files.py:349-440` | 合作方会取得历史 version id |
| 下载接受任意 version_id | `workbench_files.py:649-697` | 合作方可下载历史版本；需 latest-only 策略 |
| legacy upload 只允许 draft/supplement | `backend/app/api/supplier_attachments.py:173-193` | 保留为兼容调用方 |
| callback 要求 attachment_id | `backend/app/api/scanner_callbacks.py:24-27`, `:95-197` | 需允许 session-only job |
| queue/lease/retry 已有 | `backend/app/storage/scan_jobs.py:30-206` | 复用现有幂等/lease 语义 |
| 默认 scanner 不可用 | `backend/app/storage/scanning.py:31-39` | `UnavailableMalwareScanner` 只返回 UNAVAILABLE |
| Compose 无 worker | `docker-compose.yml:4-62` | 无真实扫描执行服务 |

---

### 3. Revision 3 关键设计

完整正文见 `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` 第 10 节（约 290 行），DDL 草案见同名 `_DDL_DRAFT.sql` 第 5–11 节。摘要：

#### 3.1 Canonical owner 与权限
- `file_asset.owner_enterprise_id` 是唯一企业 owner；`enterprise_owned` 必须非空。
- runtime 无直接 `INSERT` 权限；上传完成通过 `SECURITY DEFINER` 函数（migration role 所有、固定 `search_path`）写入。
- `nomi_maintenance` 为 NOLOGIN，未授予 runtime，runtime 无法 `SET ROLE`。
- owner trigger 只接受 `current_user = 'nomi_maintenance'`，**不接受** `current_setting('is_superuser')`；既有 `0018`–`0020` trigger 的 superuser 分支需后续 forward migration 清理。
- 先部署完成函数与 API 切换，再撤销 runtime 直接权限；禁止先 revoke 导致当前上传链路中断。

#### 3.2 Version metadata 与不可变内容
- `file_asset_version` 增加不可变 `original_name`、`detected_mime_type`（或等价 metadata 表）；`storage_key`、`sha256`、`byte_size`、`version_no` 不可变。
- 新内容只能 append 新 version；旧 version 不覆写、不删除（维护角色除外）。
- attachment 的 filename/MIME/sha256 变为 legacy projection。

#### 3.3 Canonical scan state 与确定性回填
- `file_asset_version_scan_state` 每 version 一行；`clean→available`、`infected→quarantined`、其他→`unavailable`。
- 回填禁止 `min()`/`max()`/任意聚合挑选 clean：
  - 同版本多附件出现多个不同 `scan_status` 或 `attachment_status` → 迁移 fail closed 并列出冲突；
  - 唯一状态对按固定映射表转换；
  - 未识别状态对 → `unknown/unavailable`（永不 clean）；
  - 无附件 → `not_scanned/unavailable`；有 live job → `pending`；
  - `sha256 IS NULL` 永不 clean；
  - 重跑使用 `ON CONFLICT DO NOTHING`，前后计数稳定。

#### 3.4 Job / callback / lease / 幂等
- job 以 `file_asset_version_id` 为主 subject；`attachment_id` 可空；新增单列 version FK、`CHECK` 与 `(version, attempt) WHERE attachment_id IS NULL` 部分唯一索引。
- 复用现有 idempotency key、lease（15–900s）、attempt/retry；双 worker claim 只有一个成功。
- callback 必须校验 live lease、event id、body hash、version、object 与四方 digest 相等：
  `job.object_sha256 = attachment.sha256 = file_asset_version.sha256 = callback.object_sha256`（session-only 时省略 attachment leg）。
- 重复 event 幂等；同 event 不同 payload → 409；stale lease 拒绝。

#### 3.5 Canonical reader contract
- 统一使用 `v_file_asset_version_access`（设计名）：asset owner/visibility/archive + version metadata + canonical scan state。
- file center 的 owner、shared、clean、latest、detail、download 全部改用该 contract；shared reader 的 owner 来自 `fa.owner_enterprise_id`，不再来自 attachment。
- product media 的 bind/list/content 使用同一 contract；`0021` trigger 通过 additive `CREATE OR REPLACE FUNCTION` 改为校验 canonical owner/state，不要求 attachment。
- legacy supplier attachment 仍保留业务关联，但不再决定 clean/owner。

#### 3.6 共享历史版本策略（Addendum-01）
- owner / 同企业成员：可见全部版本元数据，可下载任意 clean/available 历史版本。
- 合作方 / shared reader：只返回 latest 版本元数据；只能下载 latest clean/available 版本；显式 `version_id` 不等于 latest clean → 404（避免存在性泄露）。
- latest 为 pending/error/infected 时，**不向合作方回退旧 clean 版本**；owner 仍可访问历史。权衡：合作方短暂不可下载，避免用旧版本掩盖新版本风险。
- 撤销共享对下一次请求立即生效；已开始的流可能完成；设计不声称中途取消。
- 授权 + 版本解析在一个事务/快照内完成；并发新版本不改变当前请求解析结果；扫描状态变化后下一次请求拒绝。
- 前端隐藏链接不是安全控制，服务端必须执行。

#### 3.7 Scanner worker 边界
- 当前事实：`UnavailableMalwareScanner` 仅返回 UNAVAILABLE；Compose 无 worker；队列/claim/callback 只是契约。
- 设计要求：独立部署身份（mTLS/HMAC）、最小权限对象读取、sha256 校验、签名 callback、超时/重试/lease/secret/审计；未配置时 fail closed。
- E2E 门槛：known-clean + known-infected（如 EICAR）+ provider verdict + callback + 状态迁移 + 重放/重试 + 撤销。
- 当前状态：**WORKER NOT IMPLEMENTED / SCAN E2E NOT RUN**。

---

### 4. Caller matrix（完整表见文档 §10.10）

| 调用方 | 旧路径 | 新路径 | Owner 决策 | 状态源 | 兼容窗口 |
|---|---|---|---|---|---|
| 供应商申请附件上传 | `/supplier-applications/{id}/attachments` | 同路由 + 共用 version 完成服务 | application enterprise | canonical + legacy projection | 保留至旧界面退役 |
| 企业通用文件上传 | `/workbench/files/upload-intents` | enterprise upload session | membership writer + session enterprise | pending | 旧 shape 仅兼容适配器 |
| 产品图片上传 intent | `/workbench/products/{id}/images/upload-intents` | session path | product enterprise | pending | 兼容适配器可选 |
| 产品图片 bind/list/content | 同路由 | canonical contract | product/asset owner 相等 | canonical clean/available | 永久 |
| 文件中心 list/detail/download | `/workbench/files...` | canonical contract | owner 或 shared reader | canonical + 历史策略 | 永久 |
| relations / visibility | 同路由 | 同路由 | owner/writer + target auth | clean 仅在暴露内容时要求 | 永久 |
| platform review attachment | platform 审核接口 | 保留 attachment 业务范围 | platform scope | canonical join | 保留 |
| scan enqueue/claim/callback/retry | `scan_jobs.py` / `scanner_callbacks.py` | version subject；attachment 可选 | n/a | canonical + projection | 双兼容 |

---

### 5. 旧发现关闭表

| 发现 | Revision 3 状态 |
|---|---|
| DB-ARCH-001 owner | **DESIGN ADDRESSED**（§10.3）；未实现 |
| DB-ARCH-001 scan state | **DESIGN ADDRESSED**（§10.5）；未实现 |
| DB-ARCH-001 job/callback/lease | **DESIGN ADDRESSED**（§10.6）；复用现有原语 |
| DB-ARCH-001 relation uniqueness | **DESIGN ADDRESSED**（§9.4/§10.11）；未实现 |
| DB-ARCH-001 migration/backfill/rollback | **DESIGN ADDRESSED**（§10.5/§10.11）；未执行 |
| DB-REVIEW-001 owner privilege | **DESIGN ADDRESSED**（§10.3）；DDL 评审待完成 |
| DB-REVIEW-001 superuser exemption | **DESIGN ADDRESSED**（§10.3）；需 forward migration `0033` |
| DB-REVIEW-001 scan-state conflicts | **DESIGN ADDRESSED**（§10.5）；fail closed，无 min() |
| DB-REVIEW-001 tenant isolation | **DESIGN ADDRESSED**（§10.7/§10.8）；测试 NOT RUN |
| INT-1 session-only product image | **DESIGN ADDRESSED**（§10.7）；trigger 替换未实现 |
| INT-2 scanner worker | **DESIGN ADDRESSED AS BOUNDARY**（§10.9）；worker NOT IMPLEMENTED |
| P1 file center application coupling | **DESIGN ADDRESSED**（§10.2/§10.7）；未实现 |
| Addendum-01 shared historical versions | **DESIGN ADDRESSED**（§10.8）；未实现 |

---

### 6. PostgreSQL 16 / HTTP 测试矩阵（全部 NOT RUN）

设计文档 §10.13 列出 30+ 项，以下为分组汇总；**本任务未执行任何一项**：

- Owner：runtime 直接 INSERT/UPDATE 拒绝；owner 不可变；maintenance 正向；无 superuser GUC 绕过；SECURITY DEFINER token 校验。
- Scan state：冲突状态 fail closed；映射表；NULL sha256；幂等重跑。
- Job/callback：session-only job；重复 attempt；双 worker claim；lease 过期重领；event 幂等/变更冲突；stale lease；四方 digest 不匹配。
- Content：immutable version UPDATE/DELETE 拒绝。
- Product image：session-only clean 可绑定/列表/下载；pending/infected/error 拒绝；asset/version/enterprise/storage_key 错配拒绝。
- Historical：partner v1/v2 只见 latest；latest pending/infected 不回退；owner 历史下载；撤销共享立即拒绝。
- Tenant：跨企业 asset/relation/version ID 404/403。
- Legacy：申请附件全链路仍可用。
- Migration：空库升级、带 legacy 数据升级、冲突预检、前后计数。
- CI：待实现阶段定义；本任务无 CI 变更需求（仅文档）。

---

### 7. 未执行项（NOT RUN）

- 所有 PG16、Alembic、HTTP/API、浏览器 E2E 测试；
- 任何 DDL、migration 或真实/NAS/生产数据库操作；
- 应用代码修改、PR #6 / PR #2 修改、合并、部署；
- scanner worker/provider 部署与端到端扫描。

---

### 8. 自检清单

| 检查项 | 结果 |
|---|---|
| PR #8 新 HEAD / base / backup ref 记录 | **PASS**（`fd8cc13` / `8fcb02e` / `backup/pr8-before-design-rebase-cc69336`） |
| rebase 到 PR #6 基线且仅文档 diff | **PASS**（6/6 clean；diff 仅 2 个 docs 文件） |
| 未修改 PR #6 / PR #2 / main | **PASS** |
| 未执行 DDL / migration / DB | **PASS** |
| owner 首次赋值由权限/受控入口强制 | **PASS（设计）** |
| 不使用 superuser GUC 绕过 owner trigger | **PASS（设计）** |
| scan-state 回填 fail closed、无 min() 挑选 | **PASS（设计）** |
| content identity 不可变 | **PASS（设计）** |
| 历史版本策略明确 | **PASS（设计）** |
| worker 边界如实标注 | **PASS（设计）**；NOT IMPLEMENTED |
| caller matrix / closure table / test matrix | **PASS（设计）** |
| PG16 / HTTP 测试 | **NOT RUN** |
| PR #8 合并 / 部署 | **NOT RUN**（禁止） |

---

### 9. 结论

Revision 3 已把设计基线更新到 PR #6 `8fcb02e`，并把文件中心 application 耦合、共享历史版本、canonical owner/scan state、内容不可变、worker 边界与旧发现关闭表写入可评审文档。设计文档本身达到可独立评审状态；但实现、DDL 评审、真实 worker/provider 和 PG16/E2E 均未完成，因此整体结论仍为 **BLOCKED / DESIGN ONLY**，不构成实现或验收。
