# NOMI 企业文件中心 API 契约 V1.0

- 代码：`backend/app/api/workbench_files.py`、`backend/app/api/upload_sessions.py`
- 数据表：file_asset（`owner_enterprise_id`）、file_asset_version、file_asset_version_scan_state、file_asset_relation、supplier_application_attachment（旧附件兼容投影）、upload_session
- 迁移：`0031_enterprise_upload_lifecycle`
- 状态：通用企业上传已实现（不再要求 supplier_application）；canonical scan state 与可选 scanner worker/对象存储适配器已实现；默认 local 存储、scanner profile 默认不启动，未在真实 S3/生产环境部署验证；未配置 scanner 时 fail-closed。完整上传会话契约见 `docs/product/ENTERPRISE_UPLOAD_LIFECYCLE_API_V1.md`。

## 1. API

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/upload-sessions` | 创建企业通用上传会话（purpose=`enterprise_file`，无需 application_id） |
| POST | `/workbench/upload-sessions/{session_id}/content` | 使用一次性 `X-Upload-Token` 上传内容 |
| POST | `/workbench/upload-sessions/{session_id}/revoke` | 企业 writer 单向撤销会话 |
| POST | `/workbench/files/upload-intents` | 省略 `application_id` 时创建通用上传会话；显式传入时保留旧申请附件兼容路径 |
| GET | `/workbench/files?enterprise_id=...` | 企业文件列表 |
| GET | `/workbench/files/{asset_id}?enterprise_id=...` | 文件详情、版本和业务关联 |
| POST | `/workbench/files/{asset_id}/relations` | 关联企业/工厂/产品 |
| DELETE | `/workbench/files/{asset_id}/relations/{relation_id}` | 解除业务关联 |
| PATCH | `/workbench/files/{asset_id}/visibility` | owner/admin 设置 private、restricted 或 shared |
| GET | `/workbench/files/{asset_id}/content?enterprise_id=...` | 安全读取指定或最新 clean 文件版本 |

## 2. 上传与扫描

- 通用上传意图不依赖 supplier_application：绑定 enterprise_id、active writer 创建人、step_code、过期时间、一次性 token 哈希与幂等语义；产品/文件目标校验企业归属。
- 通用上传完成后写入 `file_asset`（`owner_enterprise_id`、enterprise_owned、private）、`file_asset_version`（含 original_name/detected_mime_type）与 canonical `file_asset_version_scan_state`，不创建 `supplier_application_attachment`。
- 显式传 `application_id` 的旧路径仍复用 `supplier_attachment_upload_intent`、旧附件投影与扫描队列，行为不变。
- step_code 只允许 enterprise/factory/products/equipment_capacity/quality_qualification/site_media。
- 文件类型允许 PDF/JPEG/PNG；大小上限 ≤ 20 MiB（同时受既有上传服务配置限制）。
- 扫描完成前可在列表查看状态，但不可绑定业务对象或下载；未配置/`unavailable` scanner 时无 scan job，状态保持 pending/unavailable，不伪造 clean。
- `file_asset.ownership_scope` 必须是 enterprise_owned；未绑定企业的 applicant_owned 文件不进入企业文件中心。

## 3. 业务关联

- 支持 enterprise_document、factory_document、product_document 三类关联。
- factory/product 目标必须属于当前 enterprise；factory relation 必须 active。
- 同一 asset 与同一目标不得重复关联。
- 新建关联要求至少一个 clean/available 版本（canonical scan state；无 canonical 行时兼容旧附件投影）。
- 解除关联不删除 file_asset、file_asset_version、申请原始附件或物理文件。

## 4. 可见性与读取权限

- private：企业 active 成员可读。
- restricted：仅企业 owner/admin 可读；普通 editor/viewer 的列表不返回该文件。
- shared：显式共享给有效合作企业。读取方必须同时满足：文件 visibility 为 shared、读取方对关联工厂有 active 关系、文件所有方对同一工厂有 active 关系、双方存在 active cooperation relationship。cooperation 是企业对企业维度，不按工厂拆分；每条工厂关系分别检查双方 active factory relation。private/restricted 文件不会进入共享读取。
- 所有权优先使用 `file_asset.owner_enterprise_id`；历史资产为 NULL 时回退旧附件/关系投影。
- 暂不允许 public；shared_with_operator 也未开放，避免在没有平台侧授权流程时产生错误承诺。
- 所有查询都验证 enterprise_id 和业务对象归属。
- 内容读取要求 canonical clean/available（或旧附件投影 `available/clean`）版本，使用受控 API 流式返回，不暴露 storage_key 或永久 URL。
- 下载响应设置 private/no-store 和 nosniff。
- 存储后端通过 `get_private_storage()` 选择：默认 `local`（私有本地目录）；可选 `s3` 兼容私有桶（配置 fail-fast、条件防覆盖、SHA-256 校验和、下载仍经受控 API 代理）。切换后端不自动迁移既有对象。

## 5. 当前限制

- 版本列表/详情已读取 canonical scan state；仍未实现对同一 file_asset 的新版本上传/替换，每次上传生成新的 file_asset。
- 暂无资产物理删除、保留策略和归档恢复 API。
- 真实环境部署验证（S3 兼容对象存储 bucket、可信 scanner provider/worker/回调、浏览器文件中心 E2E）尚未完成；默认 local + 未配置 scanner 时 fail-closed，上传不可下载。
