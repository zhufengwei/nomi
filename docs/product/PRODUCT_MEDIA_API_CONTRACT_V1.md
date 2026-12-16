# NOMI 产品图片与媒体 API 契约 V1.0

- 代码：`backend/app/api/workbench_product_media.py`、`backend/app/api/upload_sessions.py`
- 复用：`file_asset`、`file_asset_version`、`file_asset_version_scan_state`、`file_asset_relation`、`supplier_application_attachment`（旧附件兼容投影）、`product_image`
- 身份约束：`backend/alembic/versions/0021_product_image_asset.py`；通用上传生命周期：`backend/alembic/versions/0031_enterprise_upload_lifecycle.py`；预检 `backend/scripts/audit_product_image_assets.sql`
- 状态：已实现通用上传（无 `application_id` 依赖）、canonical scan state、可选 scanner worker 与可选对象存储适配器（默认 local）；未在真实环境部署/真实验证，未配置真实 scanner 时 fail-closed
- 安全原则：只有同企业、已完成扫描且状态为 clean/available 的图片文件才能绑定和提供内容；不公开永久对象存储地址。完整上传会话契约见 `docs/product/ENTERPRISE_UPLOAD_LIFECYCLE_API_V1.md`。

## 1. 当前上传链路

1. 产品图片上传意图不再要求 supplier_application：`POST /workbench/products/{id}/images/upload-intents` 省略 `application_id` 时创建企业通用上传会话（`upload_session`, purpose=`product_image`），绑定 enterprise_id、active writer 创建人、product/model/variant 目标、过期时间、一次性 token 哈希；同时保留显式 `application_id` 的旧申请附件路径兼容。
2. 通用上传使用 `POST /workbench/upload-sessions/{id}/content`（`X-Upload-Token`）；旧申请附件仍走 `/supplier-applications/{id}/attachments`。
3. 上传后仅经既有扫描任务/回调系统处理，canonical 状态记录在 `file_asset_version_scan_state`；扫描完成前不可绑定为产品图片。未配置/`unavailable` scanner 时不创建任务并保持 `pending/unavailable`（fail-closed）。
4. 扫描 clean 且 canonical `available`（或旧附件投影回退 `available/clean`）后，产品 API 将 enterprise_id、file_asset_id、file_asset_version_id 及展示元数据持久化到 product_image，并新增 file_asset_relation(relation_type='product_image')。
5. 文件仍由 file_asset/file_asset_version 管理；删除产品图片只解除业务绑定，不删除文件资产或申请原始附件。

**兼容性**：显式传 `application_id` 的旧路径仍可用；新前端只发送 enterprise_id/model_id/variant_id/filename/mime_type/size_bytes。

## 2. API

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/upload-sessions` | 创建企业通用上传会话（产品图片需传 `purpose=product_image` 与 `product_id`） |
| POST | `/workbench/upload-sessions/{session_id}/content` | 使用一次性 token 上传内容 |
| POST | `/workbench/upload-sessions/{session_id}/revoke` | 企业 writer 单向撤销会话 |
| POST | `/workbench/products/{id}/images/upload-intents` | 创建图片上传意图；省略 `application_id` 返回通用上传会话，显式传入时走旧兼容路径 |
| POST | `/workbench/products/{id}/images` | 将 clean file_asset/version 绑定为产品图片 |
| GET | `/workbench/products/{id}/images?enterprise_id=...` | 查询当前可用且 clean 的图片 |
| PATCH | `/workbench/products/{id}/images/{image_id}` | 修改 caption、sort_order、is_primary |
| DELETE | `/workbench/products/{id}/images/{image_id}` | 解除图片绑定 |
| GET | `/workbench/products/{id}/images/{image_id}/content` | 经权限与 clean 状态检查后读取私有图片流 |

## 3. 绑定规则

- file_asset 必须属于同一 enterprise（canonical `file_asset.owner_enterprise_id`，历史资产为 NULL 时回退旧附件/关系投影），`ownership_scope='enterprise_owned'`，且未归档。
- 版本必须存在 canonical `file_asset_version_scan_state` 且为 `scan_status='clean'`、`availability_status='available'`；仅当该版本没有 canonical 行时兼容回退旧 `supplier_application_attachment` 投影（`available/clean`、未删除）。
- 检测 MIME 仅允许 image/jpeg、image/png（canonical `detected_mime_type`，回退旧附件）；不能仅信任客户端声明 MIME。
- file_asset_version 必须与 file_asset_id 成对匹配。
- model_id/variant_id 必须属于当前 product；variant 必须属于指定 model（创建意图与绑定均校验）。
- 每个产品最多一个主图，沿用数据库唯一约束。
- 同一个 storage_key 不可重复绑定。
- 绑定事务内重新检查 clean 状态与归属，避免扫描状态在校验与写入之间发生变化；数据库触发器 `nomi_validate_product_image_asset()` 同步校验 canonical clean/available（或旧投影回退）、企业归属与 MIME。

## 4. 内容读取与删除

- 图片内容不返回永久公开 URL；通过受控 API 路由流式读取私有存储。
- 读取要求 active enterprise membership，并校验 product.enterprise_id 与请求 enterprise_id 一致。
- 每次读取都重新检查 canonical clean/available（或旧投影回退）状态、文件归属和归档状态。
- 响应设置 private/no-store 与 nosniff。
- 删除只删除 product_image 行和对应 file_asset_relation(product_id)；不删除 file_asset、file_asset_version、supplier_application_attachment 或物理文件。

## 5. 文件资产所有权范围修正

- 企业申请附件：ownership_scope='enterprise_owned'。
- 未绑定企业的个人申请附件：ownership_scope='applicant_owned'。
- 已通过 Alembic 0014 扩展 file_asset ownership_scope check；原有其他 scope 保持不变。
- 这项修正让申请附件的数据库约束与上传代码一致，产品图片只接受 enterprise_owned 资产。

## 6. 数据库身份约束（0021 + 0031）

- 0021：`product_image` 新增 `enterprise_id`、`file_asset_id`、`file_asset_version_id`，三者 NOT NULL；复合外键保证图片、版本属于同企业同产品同资产。
- 0031：`nomi_validate_product_image_asset()` 更新为接受 canonical `file_asset_version_scan_state` 的 `clean/available`（或当该版本没有 canonical 行时回退旧附件投影 `available/clean`），要求资产为 enterprise_owned/未归档、图片与资产同一企业、版本与资产成对、检测 MIME 为 JPEG/PNG。
- 历史数据由 0021 按 storage_key 回填；0031 回填 canonical 状态/归属/版本元数据，冲突时迁移失败，不静默改写。预检脚本列出 blocker。
- 重复绑定检查改为按 `file_asset_id`，不再依赖 storage_key 文本。

## 7. 已知限制

- 生产 scanner provider/dispatcher worker 与回调部署仍未在真实环境验证（fnOS compose 提供默认不启用的可选 profile）；未配置真实 scanner 时上传保持 `pending/unavailable`，不可绑定/读取，deployment 保持 fail-closed，不得声称生产可用。
- 产品图片仍是企业登录后才能读取的私有内容；本次未引入公共/未认证渲染或 CDN 派生产物，公开产品图需另设媒体发布策略。
- 不提供 GIF、SVG、WebP 或视频；只允许 JPEG/PNG。
- 对象存储适配器已实现（默认 local；可选 S3 兼容私有桶），但未在真实 S3/MinIO/NAS 部署验证，且不会自动迁移既有对象；生产部署前需完成 bucket 私有化、凭证与对象迁移/验证。
- 已实现前端图片上传（使用通用上传会话，无供应商申请选择）、型号/variant 关联、主图设置、说明/排序编辑、删除与 clean 后受控读取；浏览器 E2E（OIDC 场景）需在真实环境中运行验证。
