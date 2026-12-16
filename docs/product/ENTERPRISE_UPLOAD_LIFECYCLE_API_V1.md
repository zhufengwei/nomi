# NOMI 企业通用上传生命周期 API 契约 V1.0

- 状态：已实现（分支 `feat/enterprise-upload-lifecycle-v1`，Draft PR 待独立审查；文件版本替换堆叠在 `feat/file-version-replacement-v1`，Draft PR 待独立审查）
- 数据库迁移：`backend/alembic/versions/0031_enterprise_upload_lifecycle.py`
  （revision `0031_enterprise_upload_lifecycle`，down_revision `0030_self_service_enterprise`）；
  文件版本替换：`backend/alembic/versions/0032_file_version_lifecycle.py`
  （revision `0032_file_version_lifecycle`，down_revision `0031_enterprise_upload_lifecycle`）
- 代码：`backend/app/api/upload_sessions.py`、`upload_errors.py`、
  `workbench_product_media.py`、`workbench_files.py`、`supplier_attachments.py`、
  `scanner_callbacks.py`、`backend/app/storage/scan_jobs.py`、
  `backend/app/storage/factory.py`、`s3.py`
- 前端：`frontend/src/app/workbench/products/page.tsx`、
  `frontend/src/app/workbench/files/page.tsx`
- 扫描部署与 fail-closed 边界：见 `deployment/fnos/README.md` §6–§8

## 1. 目标与边界

- 企业通用上传意图不再依赖 `supplier_application`：绑定 `enterprise_id`、
  创建人账号/成员关系、用途/目标、过期时间、一次性 bearer token 哈希与幂等语义。
- 统一复用 `file_asset` / `file_asset_version` 与既有扫描任务/回调系统；
  `file_asset_version_scan_state` 成为不可变文件版本的 canonical 扫描/可用状态，
  `supplier_application_attachment` 保留为旧供应商申请附件的兼容投影。
- 旧申请附件 API（`/supplier-applications/{id}/upload-intents`、
  `/attachments`、`/attachments/{attachment_id}/download`）行为保持不变：
  仍只允许草稿/待补充申请，仍经 `supplier_application_attachment` 投影供旧页面读取。
- 产品图片与文件中心上传改走通用上传会话；产品图片绑定与内容读取校验
  active writer、企业归属、型号/规格、版本一致与 canonical `clean/available`。
- 没有真实 scanner/provider 时必须 fail-closed：不会创建扫描任务、不会伪造
  `clean`，所有上传保持 `pending/unavailable` 且不可绑定或下载。本分支已实现可选
  scanner worker 与对象存储适配器（默认 local、scanner profile 默认不启动），但
  尚未在真实部署/NAS/真实 S3/MinIO 验证，**不得据此宣称上传/扫描已生产可用**。

## 2. 数据模型（迁移 0031）

### 2.1 `upload_session`

| 列 | 说明 |
|---|---|
| `id` | UUID 主键（session id） |
| `owner_kind` | `enterprise` / `applicant`（通用会话仅创建 `enterprise`；`applicant` 保留给后续旧申请适配） |
| `owner_enterprise_id` | 企业归属；复合外键保证产品属于该企业 |
| `purpose` | `product_image` / `enterprise_file` / `enterprise_file_version`（预留 `supplier_application_attachment` 内部用途） |
| `product_id` / `model_id` / `variant_id` | 产品图片目标；复合外键校验产品/型号/规格层级 |
| `target_file_asset_id` | 仅 `enterprise_file_version` 使用（迁移 0032）；指向同企业 active 的 `file_asset(id) ON DELETE RESTRICT`，创建后不可变 |
| `step_code` | 文件类别（enterprise/factory/products/equipment_capacity/quality_qualification/site_media）；版本替换必须为 NULL |
| `application_id` / `attachment_category` | 仅内部/旧投影用途；通用会话必须为 NULL |
| `token_hash` | 唯一，raw bearer token 的 SHA-256 hex；明文 token 只在创建响应返回一次 |
| `provider_id` | 创建时冻结的 scanner provider id；未配置/`unavailable` 时为空字符串 |
| `storage_key` | 唯一私有存储 key；`enterprise-uploads/{enterprise_id}/{uuid}` |
| `expected_size_bytes` / `expected_sha256` / `declared_mime_type` / `original_name` | 创建时校验约束；`original_name` 经 `_safe_filename` 清洗并校验扩展名与 MIME 一致 |
| `created_by_account_id` / `created_by_membership_id` | 创建人及当时有效 writer 成员关系 |
| `expires_at` / `revoked_at` / `consumed_at` | 过期、单向撤销与消费时间 |
| `consumed_asset_id` / `consumed_version_id` / `consumed_attachment_id` / `consumed_scan_job_id` | 首次完成后的产物关联 |
| `consumed_object_sha256` / `consumed_storage_key` / `consumed_byte_size` / `consumed_detected_mime_type` | 首次完成内容指纹，用于精确重放 |

约束要点：
- `token_hash`、`expected_sha256`、`consumed_object_sha256` 必须为 64 位小写 hex；
- `expected_size_bytes > 0`；`expires_at > created_at`；
- `product_image` 仅允许 JPEG/PNG，`enterprise_file` 不允许产品 ID；
- `enterprise_file_version` 必须 `owner_kind='enterprise'`、带非空 `target_file_asset_id`，且产品/型号/规格/申请/step_code/attachment_category 均为 NULL；其它用途必须 `target_file_asset_id IS NULL`；
- `variant_id` 必须伴随 `model_id`；
- `consumed_at` 与 `consumed_*` 字段必须同时为空或同时存在；`supplier_application_attachment`
  用途必须带 `consumed_attachment_id`，通用用途必须为空。

触发器 `trg_guard_upload_session`（函数 `nomi_guard_upload_session`，SECURITY DEFINER）：
- INSERT 时校验企业 active、创建人是企业有效 writer（owner/admin/editor）成员、产品归属；
- 迁移 0032 将 UPDATE 规则移到独立的 `trg_guard_upload_session_update`（函数
  `nomi_guard_upload_session_update`，SECURITY INVOKER）：只有表 owner/迁移角色
  （即 SECURITY DEFINER 完成函数执行时的 `current_user`）可改意图不可变字段；直接以
  runtime `current_user` 更新时拒绝；runtime 仅可单向下写 `revoked_at`。这修复了 0031
  用 `session_user` 比较导致 runtime 调用完成函数更新 `consumed_*` 被误拒的问题；
  INSERT 校验仍留在 SECURITY DEFINER guard（需要对 enterprise/membership 行加锁）。
- 迁移 0032 新增 `trg_guard_upload_session_target`（函数 `nomi_guard_upload_session_target`）：
  目标 `target_file_asset_id` 创建后不可变；INSERT 时在 `FOR SHARE` 下校验目标
  `file_asset` 属于 session 企业、canonical `owner_enterprise_id` 匹配、
  `ownership_scope='enterprise_owned'`、未归档，restricted 目标要求 active owner/admin 成员。
- runtime DB 角色仅有 `upload_session` SELECT/INSERT 与 `UPDATE(revoked_at)`，
  不能直接 DELETE/TRUNCATE 或其他列 UPDATE。

### 2.2 `file_asset_version_scan_state`

| 列 | 说明 |
|---|---|
| `file_asset_version_id` | 主键，FK `file_asset_version(id) ON DELETE CASCADE` |
| `scan_status` | `not_scanned` / `pending` / `clean` / `infected` / `error` / `unknown` |
| `availability_status` | `unavailable` / `available` / `quarantined` |
| `provider_code` / `policy_code` (`default_v1`) | 最近判定 provider 与策略版本 |
| `verdict_at` / `verified_at` | 判定时间；仅 clean 写入 `verified_at` |
| `last_scan_job_id` | 最近扫描任务，FK `ON DELETE SET NULL` |

状态映射约束：`clean ↔ available`；`infected ↔ quarantined`；
`not_scanned/pending/error/unknown ↔ unavailable`。

### 2.3 其他结构变化

- `file_asset.owner_enterprise_id`：canonical 企业归属（可空以兼容历史无法唯一归属资产），
  索引 `ix_file_asset_owner_enterprise`。迁移按旧附件、`product_image`、
  `file_asset_relation` 的唯一候选企业回填；出现多候选冲突则升级失败。
- `file_asset_version.original_name` / `detected_mime_type`：版本级不可变元数据；
  迁移从旧附件唯一投影回填；同一版本旧投影元数据冲突则升级失败。
- `supplier_attachment_scan_job.attachment_id` 改为可空；新增 FK
  `file_asset_version_id → file_asset_version(id) ON DELETE RESTRICT`；
  部分唯一索引 `uq_supplier_scan_job_active_version_provider`
  `(file_asset_version_id, provider_id) WHERE status IN ('queued','submitted')`
  保证同一版本同一 provider 只有一个活跃任务；`uq_supplier_scan_job_version_only_attempt`
  保证无附件任务 attempt 幂等。
- `product_image` 触发器函数更新为接受 canonical `scan_state clean/available`
  （或当版本没有 canonical 行时回退旧附件投影），并要求企业归属与 JPEG/PNG 检测 MIME。
- 受控 SECURITY DEFINER 函数（`search_path = pg_catalog, public`，`PUBLIC` 全部撤销 EXECUTE）：
  - `nomi_complete_upload_session(...)`：一次性消费通用会话；`enterprise_file` / `product_image` 创建资产+版本 1+scan_state/可选 job，`enterprise_file_version` 锁定目标资产并追加不可变版本 `MAX(version_no)+1`+scan_state/可选 job（不新建 `file_asset`）；
  - `nomi_complete_legacy_attachment_upload(...)`：旧申请附件上传的兼容写入路径；
  - `nomi_insert_upload_objects(...)`：内部辅助，runtime 不可执行；
  - `nomi_apply_scan_verdict(...)`：原子写入任务判定、旧附件投影（如绑定）与 canonical scan state；
  - `nomi_enqueue_scan_job` / `nomi_claim_scan_jobs` / `nomi_release_scan_job_dispatch_failure`：
    durable scan job 队列的幂等入队、租约领取/过期回收与失败释放。
  - 迁移与 `grant_runtime_role.sql` 只向 `nomi_runtime` 授予 API 使用的函数 EXECUTE；
    内部辅助函数不授予 runtime。
- 回填后对旧附件的状态投影与 canonical 行保持一致；升级后新写入全部经受控函数
  同时更新两者（如存在旧投影）。

## 3. 通用上传 API

### 3.1 创建上传会话

`POST /api/v1/workbench/upload-sessions`（需登录，active writer 成员）

请求（`extra="forbid"`）：

```json
{
  "enterprise_id": "uuid",
  "purpose": "product_image | enterprise_file",
  "product_id": "uuid（product_image 必填）",
  "model_id": "uuid（可选，须属于 product）",
  "variant_id": "uuid（可选，须属于 model）",
  "step_code": "enterprise|factory|products|equipment_capacity|quality_qualification|site_media（enterprise_file 可选，默认 site_media）",
  "filename": "report.pdf",
  "mime_type": "application/pdf | image/jpeg | image/png",
  "size_bytes": 1234,
  "sha256": "可选 64 位小写 hex"
}
```

限制：`size_bytes ≤ min(20 MiB, SUPPLIER_ATTACHMENT_MAX_BYTES)`；`product_image` 仅
JPEG/PNG 且不得传 `step_code`；`enterprise_file` 不得传产品/型号/规格；扩展名必须与
声明 MIME 一致；`application_id` 不在通用会话请求中。

响应 `201`：

```json
{
  "upload_session_id": "uuid",
  "upload_token": "一次性 bearer token（仅此响应返回明文）",
  "expires_in_seconds": 600,
  "upload_path": "/api/v1/workbench/upload-sessions/{id}/content",
  "purpose": "enterprise_file",
  "upload_instructions": "..."
}
```

同时写入 `platform_audit_event`：`upload_session.created`。

产品图片兼容入口 `POST /api/v1/workbench/products/{product_id}/images/upload-intents`
与文件中心入口 `POST /api/v1/workbench/files/upload-intents`：

- 省略 `application_id` 时走本通用上传会话，返回同上字段（响应额外包含
  `upload_instructions`）；产品图片入口路径 `product_id` 作为目标并可选传
  `model_id`/`variant_id`；文件中心入口保留 `step_code` 文件类别。
- 文件版本替换入口 `POST /api/v1/workbench/files/{asset_id}/versions/upload-intents`
  （请求 `enterprise_id`、`filename`、`mime_type`、`size_bytes`、可选 `sha256`）
  创建 purpose=`enterprise_file_version` 会话，响应同上并附带 `file_asset_id`。
- 显式传 `application_id` 时保留旧行为：仍创建 `supplier_attachment_upload_intent`，
  且要求该申请属于同企业（旧客户端/回归兼容窗口）。新前端不发送 `application_id`。

### 3.2 上传内容

`POST /workbench/upload-sessions/{session_id}/content`

- Header：`Authorization: Bearer <token>`、`X-Upload-Token: <upload_token>`；
- Body：`multipart/form-data` 的 `file` 字段；
- 流式读取到临时 spool，超过配置上限返回 `413`；
- 检测魔数 MIME（PDF/JPEG/PNG）；不信任客户端 multipart 文件名与 MIME；
- 在数据库事务内按 session 加 advisory lock 并重读 session，校验 token 哈希、
  创建人、撤销、过期、大小、MIME、期望 SHA-256、对象指纹；
- 首次完成把对象写入私有存储并调用 `nomi_complete_upload_session`；返回
  `file_asset_id`、`file_asset_version_id`、`scan_job_id`（未配置 provider 时为 `null`）、
  `attachment_id`（通用会话恒为 `null`）、`filename`、`mime_type`、`size_bytes`、
  `sha256`、`scan_status`、`availability_status`；
- 成功后写入 `upload_session.completed` 审计事件；
- 任一步失败回滚事务并删除本次写入的私有对象，不留下半成品。

错误语义（`nomi_upload:<code>` 由受控函数返回并映射）：

| 场景 | HTTP | detail |
|---|---|---|
| session 不存在 / token 不匹配 | 401 | `Invalid upload credential` |
| token 属于其他账号 | 403 | `Upload credential belongs to another account` |
| 已撤销 | 409 | `Upload credential has been revoked` |
| 已过期（未消费） | 410 | `Upload credential has expired` |
| 大小不匹配 | 422 | `Uploaded file size does not match the upload intent` |
| 检测 MIME 不匹配 | 415 | `Detected file type does not match the upload intent` |
| 期望 SHA-256 不匹配 | 422 | `Uploaded file checksum does not match the upload intent` |
| 已消费 token 重放不同内容 | 409 | `Upload credential was consumed by different or unavailable content` |
| 版本目标不存在/跨企业/已归档/归属变化 | 404 | `Enterprise file not found` |
| 版本目标为 restricted 且成员非 owner/admin | 403 | `Restricted file requires owner/admin access` |
| 角色/成员资格失效 | 403 | `Enterprise editor membership required` 或 `Active enterprise membership required` |
| 未识别文件内容 | 415 | `Unsupported or unrecognized file content` |
| 超过配置上限 | 413 | `Uploaded file exceeds the configured limit` |

幂等与重放：
- 同一 token、同一 session、完全相同内容（与首次完成指纹一致）的重复请求返回 `201`
  和原 `file_asset_id`/`file_asset_version_id`/`scan_job_id`，不创建第二份资产或任务；
- 内容不同返回 `409`（若显式 `expected_sha256` 不匹配则先返回 `422`）；
- 已消费后过期的 session 仍拒绝重放（`410`）；被撤销则 `409`；
- 并发完成同一 session 由 advisory lock + 受控函数行锁串行化，DB 约束保证单产物。

### 3.3 撤销会话

`POST /workbench/upload-sessions/{session_id}/revoke`

```json
{"enterprise_id": "uuid"}
```

- 需要该企业 active writer；只允许单向下写 `revoked_at`；
- 首次撤销返回 `200 {"upload_session_id", "revoked": true, "revoked_at"}`；
- 重复撤销幂等返回同一 `revoked_at`；
- 不存在或不属于该企业返回 `404 Upload session not found`；
- 撤销后上传内容返回 `409 Upload credential has been revoked`。

## 4. 产品图片与文件中心行为

### 4.1 产品图片

- 上传意图使用通用 `upload_session`（purpose=`product_image`）；可带
  `model_id`/`variant_id` 在创建时校验。
- `POST /workbench/products/{product_id}/images` 绑定继续校验 active writer、
  产品归属、型号/规格归属、版本与资产成对匹配、触发器层 `product_image` 唯一性；
  并要求该版本 canonical 状态 `clean/available`（无 canonical 行时兼容旧附件投影
  `available/clean`），检测 MIME 为 JPEG/PNG，企业归属一致。
- 错误 detail 保持既有分类：
  - 隔离/感染：`Image asset was quarantined by the security scan`
  - 旧投影 rejected：`Image asset was rejected by security validation`
  - pending/not_scanned：`Image asset is awaiting the security scan`
  - error/unknown：`Image asset scan status could not be confirmed`
  - 其它（含跨企业、归档、非图片、无权限资产）：`Only an image asset from this enterprise with a clean scan can be attached`
- `GET /workbench/products/{product_id}/images` 与 `/content` 每次读取重新检查
  canonical clean/available（或旧投影回退）、企业归属、归档与 visibility；
  仅 owner/admin 可读 `restricted` 图片；跨企业/非成员返回 403/404。
- 删除仍只解绑 `product_image` 与 `file_asset_relation`，不删除文件资产/版本/物理对象。

### 4.2 文件中心

- 通用上传会话（purpose=`enterprise_file`）生成 `file_asset`（
  `owner_enterprise_id=enterprise_id`、`ownership_scope='enterprise_owned'`、
  `visibility='private'`）与版本元数据；不创建 `supplier_application_attachment`。
- 版本替换入口 `POST /workbench/files/{asset_id}/versions/upload-intents` 创建
  purpose=`enterprise_file_version` 会话并绑定 `target_file_asset_id=asset_id`；完成后
  在同一目标 `file_asset` 上追加不可变 `file_asset_version`（`MAX(version_no)+1`），
  沿用资产级 `original_name`/`sha256`/`byte_size` 不变，版本级记录新文件原始名/检测 MIME/
  摘要/大小与独立 `storage_key`；旧版本与旧 scan_state 不修改、不物理删除。
- 版本替换创建校验：writer 成员、同企业 canonical owner、`enterprise_owned`、未归档；
  restricted 目标仅 owner/admin。完成时在事务内对目标资产 `FOR UPDATE` 重新校验
  归属/归档/restricted 角色，失败返回 404/403 并回滚、清理本次写入的私有对象。
- 列表/详情/读取以 canonical scan state 为主，无 canonical 行时回退旧附件投影：
  - `GET /workbench/files` 的 `scan_status` / `attachment_status` 来自最新版本的
    canonical 状态（`available/quarantined` 或 `pending_validation` 映射）；
  - 详情版本列表同样投影 canonical（或旧投影）状态；
  - `GET /workbench/files/{asset_id}/content` 仅提供 clean/available 版本；owner 不传
    `version_id` 时取最新 clean 版本，可显式下载任一 clean 历史版本；共享读取方
    仍只能取当前最高版本，且最新版本非 clean 时不回退旧 clean 版本，也不暴露旧版本 ID/摘要。
    owner 默认读取在最新版本 pending/infected 时可继续读取次新 clean 版本，
    但共享读取保持 fail-closed。
- 关系创建仍要求最新 clean 版本；所有权优先使用 `file_asset.owner_enterprise_id`，
  历史资产为 NULL 时回退旧附件/关系投影；共享读取仍要求 shared + active 双方工厂关系 +
  active 企业合作关系。
- 更新 visibility 仍仅 owner/admin 且 runtime 只有 `file_asset.visibility` 列级 UPDATE。

### 4.3 旧供应商申请附件流程回归

- 旧 API 端点、请求/响应格式与错误语义保持不变：
  - 创建意图仍要求申请属于可编辑状态（draft/supplement_required）；
  - 上传仍要求 `X-Upload-Token`、大小/MIME/摘要校验、精确重放幂等与内容不一致 409；
  - 上传由 `nomi_complete_legacy_attachment_upload` 原子写入 `file_asset`、
    `file_asset_version`、`supplier_application_attachment`（pending_validation/pending）
    与 canonical `file_asset_version_scan_state`（pending/unavailable）并按配置入队；
  - 回调同时更新附件投影与 canonical 状态；
  - 下载仍要求 `attachment_status='available'` 且 `scan_status='clean'`，其他状态 404；
  - 已提交/已通过申请仍不可通过旧申请绑定路径上传（创建意图/上传返回 409），
    企业应改用通用上传会话，产品/文件中心不再要求申请处于可编辑状态。

## 5. 扫描任务与回调

- 任务创建：
  - 通用完成由 `nomi_insert_upload_objects` 在 provider 已配置（非空且非
    `unavailable`）时创建 `queued` 任务，`attachment_id=NULL`，以
    `sha256(provider:version_id:version_id:1)` 作为幂等键；
  - 版本替换完成由 `nomi_complete_upload_session` 的版本分支创建同样的
    `attachment_id=NULL` version-only 任务，幂等键同为
    `sha256(provider:version_id:version_id:1)`，并初始化新版本 canonical
    `pending/unavailable`；provider 未配置时无任务且不伪造 clean；
  - 旧附件完成创建带 `attachment_id` 的任务；
  - provider 为空/`unavailable` 时不创建任务，canonical 状态保持
    `pending/unavailable`，`provider_id` 为空。
- `claim_scan_jobs` / `nomi_claim_scan_jobs` 维护租约、`dispatch_attempts`、过期回收，
  支持 attachment_id 为 NULL 的版本任务；返回 `attachment_id` 可为 `null`。
- 回调 `POST /api/v1/internal/scanner/{provider_id}/callback`：
  - 需配置 `SUPPLIER_SCANNER_PROVIDER_ID`（非空且非 `unavailable`）与至少 32 字节
    `SUPPLIER_SCANNER_WEBHOOK_SECRET`，签名校验失败 401，未配置/路径 provider 不匹配 404；
  - 载荷 `attachment_id` 可选（通用版本任务省略或为 `null`），严格校验
    `job_id`、`file_asset_version_id`、`object_sha256` 与任务绑定；
  - `clean → job clean / attachment available/clean / scan_state clean/available + verified_at`；
  - `malicious → job infected / attachment quarantined/infected / scan_state infected/quarantined`；
  - `error → job error / attachment pending_validation/error / scan_state error/unavailable`；
  - 同一回调事件精确重放返回 `{"accepted": true, "duplicate": true}`，事件 ID 冲突 409；
  - 任务非 `submitted` 或租约失效 409；附件/版本状态不匹配 409 且事务回滚；
  - 回调后任何非 clean 状态都不可绑定或读取（fail-closed）。

## 6. 授权与跨租户边界

- 创建上传会话：需目标企业 active writer（owner/admin/editor）成员；viewer 403，
  非成员 403；产品型号/规格不属于企业产品 422；产品不属于企业 404。
- 上传内容：token 归属账号校验；成员资格在完成时重新校验（成员被移除/降级则 403）；
  session 企业/产品/申请目标冻结不可改。
- 产品图片绑定/列表/内容：企业 active 成员（viewer 可读），绑定需要 writer；
  同企业归属 + clean/available + MIME/版本一致性由 API 与数据库触发器双重校验。
- 文件中心：直接所有权（canonical owner_enterprise_id 或历史回退）、shared 合作读取、
  restricted owner/admin 规则保持不变；跨企业访问 403/404，不泄露文件存在性细节。
  版本替换仅允许同企业 canonical owner（历史 `owner_enterprise_id IS NULL` 资产 404
  fail-closed）；跨企业资产 404，非 writer 403；restricted 文件版本上传仅 owner/admin；
  目标在会话创建后归档/转移/降级成员时完成阶段 fail-closed。

## 7. 部署：scanner/provider/dispatcher 与 fail-closed

`deployment/fnos/docker-compose.yml`：

- 默认服务只包含 API、frontend、Caddy、Logto、PostgreSQL；`backend/app/storage/scanning.py`
  默认 API 扫描器仍为 `UnavailableMalwareScanner`（fail-closed）。
- 新增可选 `scanner` profile（默认不启动）：
  - `clamav`：ClamAV `clamd`（仅 Docker 内网 TCP 3310，不发布宿主机端口；病毒库卷
    `nomi_clamav_data`；镜像由 `CLAMAV_IMAGE` 指定，示例默认 `clamav/clamav:stable`，
    生产前需固定已验证 tag/digest）；
  - `scanner-worker`：`python -m app.storage.scanner_worker`，使用 `nomi_runtime` DB
    角色（只调用已授权的受控函数与 SELECT），只读挂载 `data/uploads`。
- 实现模块：`backend/app/storage/clamav.py`（zINSTREAM 流式扫描并同步计算 SHA-256，
  仅 clamd `OK` 且摘要匹配才返回 clean；超时/连接/协议/超长/摘要不符均非 clean）与
  `backend/app/storage/scanner_worker.py`（领取租约任务 → 读取版本对象/校验元数据 →
  ClamAV 扫描 → 签名回调；回调投递失败经 `release_scan_job_dispatch_failure` 有界重试；
  不直接写状态表）。
- 环境变量：
  - `SUPPLIER_SCANNER_PROVIDER_ID`：留空或设为 `unavailable` 表示没有真实扫描器；
    此时上传/旧附件上传都不会创建 scan job，canonical 状态保持 `pending/unavailable`，
    所有绑定/下载被拒绝。非空值表示期望的 provider 标识（必须与回调路径 provider 一致）。
  - `SUPPLIER_SCANNER_WEBHOOK_SECRET`：回调 HMAC 密钥，至少 32 字节；未配置或过短时
    回调路由返回 404（视为未配置），不得伪造回调。
  - `SUPPLIER_SCANNER_CALLBACK_BASE_URL`：worker 回调根地址（compose 内默认
    `http://api:8000/api/v1/internal/scanner`）。
  - `SUPPLIER_SCANNER_CLAMAV_HOST` / `SUPPLIER_SCANNER_CLAMAV_PORT` /
    `SUPPLIER_SCANNER_CLAMAV_TIMEOUT_SECONDS`：clamd 内网连接与扫描超时。
  - `SUPPLIER_SCANNER_CALLBACK_TIMEOUT_SECONDS`、`SUPPLIER_SCANNER_WORKER_BATCH_SIZE`
    （默认 1）、`SUPPLIER_SCANNER_WORKER_LEASE_SECONDS`、
    `SUPPLIER_SCANNER_WORKER_MAX_DISPATCH_ATTEMPTS`、
    `SUPPLIER_SCANNER_WORKER_POLL_INTERVAL_SECONDS`；worker 启动时校验租约覆盖
    `batch_size × (clamav_timeout + callback_timeout) + 15s`，否则拒绝启动。
  - `SUPPLIER_UPLOAD_INTENT_TTL_SECONDS`：通用会话与旧上传意图有效期（默认 600s，60–1800）。
- 启用真实扫描（需运维明确授权；本分支未在 NAS/真实 ClamAV 环境部署验证）：
  1. 配置可信 provider id、≥32 字节 webhook secret 与可选 ClamAV 参数；
  2. 运行 `docker compose --profile scanner up -d --build clamav scanner-worker`；
  3. 检查 worker 日志与 clamd 健康后，验证 scan job 被领取并完成签名回调；任何失败
     保持非 clean / fail-closed。
- 未配置或未启动 scanner profile 时：部署保持 fail-closed，不能声称上传/扫描/产品图片
  生产可用。`backend/scripts/dispatch_browser_e2e_scan.py` 仍是**仅测试**脚本（要求
  `NOMI_E2E_SCANNER_TEST_ONLY=1`、限制 loopback DB/回调地址），禁止用于生产。
- 测试：`backend/tests/test_clamav_scanner.py` 与 `backend/tests/test_scanner_worker.py`
  使用回环 fake clamd + 隔离 PG16 + 真实 FastAPI 回调路由验证 clean/malicious/error、
  摘要/对象缺失、回调失败有界重试与 legacy 附件任务；未使用真实病毒库/未在 NAS 运行。

### 7.1 私有对象存储后端（local / S3 兼容）

- 实现：`backend/app/storage/base.py`（`StorageAdapter`、对象 key 校验、
  `StorageUnavailableError`）、`local.py`（默认本地适配器，支持 `read_only` 强制拒绝
  put/delete）、`s3.py`（S3 兼容适配器）、`factory.py`（`get_private_storage` 与配置校验）。
  通用上传、旧附件、平台附件下载、文件中心、产品图片读取与 scanner worker 均通过工厂
  选择后端；`storage_key` 保持既有格式，**无新迁移、无新 DB 权限**。
- 默认 `PRIVATE_STORAGE_BACKEND=local`，使用 `PRIVATE_STORAGE_ROOT`，现有部署行为不变。
- 可选 `PRIVATE_STORAGE_BACKEND=s3`：
  - 配置项：`PRIVATE_STORAGE_S3_ENDPOINT_URL`（http/https origin，不含凭据/路径/查询）、
    `PRIVATE_STORAGE_S3_BUCKET`（合法小写 bucket 名）、`PRIVATE_STORAGE_S3_REGION`、
    `PRIVATE_STORAGE_S3_ACCESS_KEY_ID`、`PRIVATE_STORAGE_S3_SECRET_ACCESS_KEY`、
    `PRIVATE_STORAGE_S3_ADDRESSING_STYLE`（`path`/`virtual`/`auto`，默认 `path`）、
    `PRIVATE_STORAGE_S3_TIMEOUT_SECONDS`（默认 30）。
  - API 启动（`create_app`）与 worker 启动时纯配置校验；缺失/非法即 fail-fast 拒绝启动，
    不静默回退 local。适配器使用 `IfNoneMatch='*'` 条件创建（已存在映射
    `FileExistsError`，不覆盖）与 `ChecksumSHA256` 校验；读取缺失映射
    `FileNotFoundError`，传输/权限/服务错误映射 `StorageUnavailableError`（API 下载
    分支 fail-closed，不伪造内容）。
  - bucket 必须预建且私有（禁止匿名读/公共 ACL/公共策略/CDN 公开源）；外部 endpoint
    使用 TLS；凭证仅经部署 secrets 注入，不写日志/仓库。worker 以只读包装运行且
    只读挂载本地目录；S3 模式建议运维凭证策略只授予读取权限（同 compose 共享配置时
    需运维侧另行限制）。
  - 切换后端不自动迁移既有对象；需按原 `storage_key` 复制并验证 SHA-256 后再切换。
    未实现 bucket 自动创建、对象保留/清理策略、签名 URL。
  - 未在真实 S3/MinIO/NAS 验证；测试 `backend/tests/test_private_object_storage.py`
    使用 fake client 与回环 fake S3 HTTP 服务驱动真实 boto3 客户端验证配置/只读/
    条件写入/摘要/错误映射/读写删除往返。

## 8. 迁移、恢复与回滚

- 应用迁移前先按 `deployment/fnos/README.md` §6 完成数据库与上传目录备份。
- 升级（`alembic upgrade head`）向前兼容旧数据：
  - 旧 `supplier_application_attachment` 状态投影与版本元数据若同一版本出现冲突，
    迁移直接失败（不回填猜测数据）；
  - 同一 enterprise_owned 资产出现多个候选企业归属时迁移直接失败；
  - 无冲突时确定性回填 `file_asset.owner_enterprise_id`、版本元数据与 canonical scan state。
- 本分支未在真实/NAS 数据库执行迁移；仅在本地隔离 PG16 测试库验证。
- 0032 `downgrade()`：若存在任何 `upload_session.purpose='enterprise_file_version'`
  行则 fail-closed 拒绝（避免丢失版本替换证据）；否则移除目标触发器/列/约束并恢复
  0031 的 `nomi_complete_upload_session` 定义。
- 0031 `downgrade()` 已实现结构性回退（供恢复/测试）：
  - 若存在 `attachment_id IS NULL` 的版本级 scan job（即已有通用上传任务），
    降级 fail-closed 报错，必须先导出/处理企业上传数据；
  - 降级会删除 `upload_session`、`file_asset_version_scan_state`、新函数/触发器/索引，
    恢复旧 `nomi_validate_product_image_asset` 触发器函数，并移除
    `file_asset.owner_enterprise_id` 与版本元数据列；
  - 降级会丢失通用上传会话与 canonical 扫描状态等新增数据；生产回退优先使用
    升级前备份恢复（`pg_restore`）或经审查的前向修复迁移，而不是在故障库直接降级；
  - 恢复/降级后必须重新运行 `grant_runtime_role.sql`，并确认没有版本级任务残留。
- 备份包含对象存储时：local 后端备份上传目录；s3 后端须由运维按 bucket 做对象备份/
  版本或复制策略，`pg_restore` 不会恢复 bucket 对象。切换后端须先复制并校验全部被引用
  对象；没有自动迁移工具。
- 旧附件投影在降级后仍可被旧代码使用；新通用上传产生的无附件资产在降级前
  应通过备份保留证据。

## 9. 测试与证据

- `backend/tests/test_upload_lifecycle.py`（PG16 集成）：
  - 通用产品图片上传（无 application_id，已通过申请场景）、canonical pending 门禁、
    clean 回调后绑定/列表/内容读取、重放幂等与内容不一致、viewer/非成员/跨企业拒绝；
  - `backend/tests/test_private_object_storage.py`：local/S3 配置校验与只读边界、
    key 校验、S3 条件写入/SHA-256/错误映射，以及真实 boto3 客户端对回环 fake S3
    HTTP 服务的 put/open/exists/delete/防覆盖往返（未连接真实 S3/MinIO/NAS）。
  - malicious/error verdict 门禁、未配置 provider 与 `unavailable` 的 fail-closed；
  - 大小/MIME/摘要不匹配、过期、撤销、错误账号/凭据、直接通用端点；
  - 旧申请附件上传→扫描回调→列表→下载回归、重放/篡改、已通过/已提交申请旧路径拒绝；
  - 文件版本替换（迁移 0032）：同一 `file_asset` 追加不可变版本、pending/clean/malicious
    独立扫描与旧版本保留、重放幂等/篡改拒绝、provider 未配置 fail-closed、owner 与共享
    读取方版本可见性规则、viewer/跨企业/restricted/归档/会话创建后目标变化 fail-closed。
- 既有 `test_scanner_callback_route.py`、`test_workbench_product_media.py`、
  `test_workbench_files_shared_factory.py`、`test_workbench_files_shared_versions.py`、
  `test_supplier_attachment_upload_idempotency.py` 保持通过（canonical/旧投影兼容）。
- `database-schema` 与 `compose-ci` 继续验证 runtime ACL 与受控函数 EXECUTE 边界；
  `compose-ci` 在真实迁移已建表时跳过旧 `upload_session_acl_fixture.sql`，并检查
  runtime 可执行 API 函数、不可执行内部 helper。
