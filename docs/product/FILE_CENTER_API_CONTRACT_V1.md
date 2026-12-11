# NOMI 企业文件中心 API 契约 V1.0

- 代码：`backend/app/api/workbench_files.py`
- 数据表：file_asset、file_asset_version、file_asset_relation、supplier_application_attachment
- 状态：初版已实现；PostgreSQL 集成测试/CI 验收中

## 1. API

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/files/upload-intents` | 基于同企业供应商申请创建上传意图 |
| GET | `/workbench/files?enterprise_id=...` | 企业文件列表 |
| GET | `/workbench/files/{asset_id}?enterprise_id=...` | 文件详情、版本和业务关联 |
| POST | `/workbench/files/{asset_id}/relations` | 关联企业/工厂/产品 |
| DELETE | `/workbench/files/{asset_id}/relations/{relation_id}` | 解除业务关联 |
| PATCH | `/workbench/files/{asset_id}/visibility` | owner/admin 设置 private、restricted 或 shared |
| GET | `/workbench/files/{asset_id}/content?enterprise_id=...` | 安全读取指定或最新 clean 文件版本 |

## 2. 上传与扫描

- 上传意图必须引用同企业的可编辑 supplier_application。
- 上传复用 supplier_attachment_upload_intent、私有存储和扫描队列。
- step_code 只允许 enterprise/factory/products/equipment_capacity/quality_qualification/site_media。
- 当前文件类型允许 PDF/JPEG/PNG；大小上限 20 MiB（同时受既有上传服务配置限制）。
- 文件扫描完成前可以在文件列表查看状态，但不可绑定业务对象或下载。
- `file_asset.ownership_scope` 必须是 enterprise_owned；未绑定企业的 applicant_owned 文件不进入企业文件中心。

## 3. 业务关联

- 支持 enterprise_document、factory_document、product_document 三类关联。
- factory/product 目标必须属于当前 enterprise；factory relation 必须 active。
- 同一 asset 与同一目标不得重复关联。
- 新建关联必须存在至少一个 clean/available 版本；绑定事务内重新锁定扫描记录。
- 解除关联不删除 file_asset、file_asset_version、申请原始附件或物理文件。

## 4. 可见性与读取权限

- private：企业 active 成员可读。
- restricted：仅企业 owner/admin 可读；普通 editor/viewer 的列表不返回该文件。
- shared：显式共享给有效合作企业。读取方必须同时满足：文件 visibility 为 shared、读取方对关联工厂有 active 关系、文件所有方对同一工厂有 active 关系、双方存在 active cooperation relationship。cooperation 是企业对企业维度，不按工厂拆分；每条工厂关系分别检查双方 active factory relation。private/restricted 文件不会进入共享读取。
- 暂不允许 public；shared_with_operator 也未开放，避免在没有平台侧授权流程时产生错误承诺。
- 所有查询都验证 enterprise_id 和业务对象归属。
- 内容读取必须有 clean/available 附件记录，使用受控 API 流式返回，不暴露 storage_key 或永久 URL。
- 下载响应设置 private/no-store 和 nosniff。

## 5. 当前限制

- 上传依赖同企业 supplier_application，尚未解耦为独立通用上传意图。
- 文件版本列表可读，但尚未实现对同一 file_asset 的新版本上传/替换；每次申请附件上传目前生成新的 file_asset。
- 暂无资产物理删除、保留策略和归档恢复 API。
- 生产对象存储、可信扫描器生产凭据/回调和浏览器文件中心尚未完成。
