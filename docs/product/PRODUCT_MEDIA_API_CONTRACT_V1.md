# NOMI 产品图片与媒体 API 契约 V1.0

- 代码：`backend/app/api/workbench_product_media.py`
- 复用：`file_asset`、`file_asset_version`、`file_asset_relation`、`supplier_application_attachment`、`product_image`
- 身份约束：`backend/alembic/versions/0021_product_image_asset.py`；预检 `backend/scripts/audit_product_image_assets.sql`
- 状态：初版实现；PostgreSQL 16 CI 与媒体集成测试待验收
- 安全原则：只有同企业、已完成扫描且状态为 clean/available 的图片文件才能绑定和提供内容；不公开永久对象存储地址。

## 1. 当前上传链路

一期暂不创建第二套独立文件上传与扫描系统：
1. 产品图片上传意图必须引用同一企业的 supplier_application。
2. 产品 API 复用供应商申请附件上传意图和私有存储上传接口，固定 step_code=products，并限制 image/jpeg、image/png。
3. 上传后由既有附件扫描链路处理；扫描完成前不可绑定为产品图片。
4. 扫描 clean 且 attachment_status=available 后，产品 API 将 enterprise_id、file_asset_id、file_asset_version_id 及展示元数据持久化到 product_image，并新增 file_asset_relation(relation_type='product_image')。
5. 文件仍由 file_asset/file_asset_version 管理；删除产品图片只解除业务绑定，不删除文件资产或申请原始附件。

**限制**：产品必须关联一个企业自己的可编辑供应商申请，才能通过此上传流程取得图片文件。未来统一文件中心上线后，应将上传意图从申请上下文解耦。

## 2. API

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/products/{id}/images/upload-intents` | 创建图片上传意图，返回既有申请附件上传路径与一次性 token |
| POST | `/workbench/products/{id}/images` | 将 clean file_asset/version 绑定为产品图片 |
| GET | `/workbench/products/{id}/images?enterprise_id=...` | 查询当前可用且 clean 的图片 |
| PATCH | `/workbench/products/{id}/images/{image_id}` | 修改 caption、sort_order、is_primary |
| DELETE | `/workbench/products/{id}/images/{image_id}` | 解除图片绑定 |
| GET | `/workbench/products/{id}/images/{image_id}/content` | 经权限与 clean 状态检查后读取私有图片流 |

## 3. 绑定规则

- file_asset 必须属于同一 enterprise 的供应商申请附件，ownership_scope='enterprise_owned'，且未归档。
- supplier_application_attachment 必须满足 attachment_status='available'、scan_status='clean'、deleted_at IS NULL。
- 检测 MIME 仅允许 image/jpeg、image/png；不能仅信任客户端声明 MIME。
- file_asset_version 必须与 file_asset_id 成对匹配。
- model_id/variant_id 必须属于当前 product；variant 必须属于指定 model。
- 每个产品最多一个主图，沿用数据库唯一约束。
- 同一个 storage_key 不可重复绑定。
- 绑定事务内重新锁定并检查 clean 附件，避免扫描状态在校验与写入之间发生变化。

## 4. 内容读取与删除

- 图片内容不返回永久公开 URL；通过受控 API 路由流式读取私有存储。
- 读取要求 active enterprise membership，并校验 product.enterprise_id 与请求 enterprise_id 一致。
- 每次读取都重新检查附件 clean/available 状态、文件归属和归档状态。
- 响应设置 private/no-store 与 nosniff。
- 删除只删除 product_image 行和对应 file_asset_relation(product_id)；不删除 file_asset、file_asset_version、supplier_application_attachment 或物理文件。

## 5. 文件资产所有权范围修正

- 企业申请附件：ownership_scope='enterprise_owned'。
- 未绑定企业的个人申请附件：ownership_scope='applicant_owned'。
- 已通过 Alembic 0014 扩展 file_asset ownership_scope check；原有其他 scope 保持不变。
- 这项修正让申请附件的数据库约束与上传代码一致，产品图片只接受 enterprise_owned 资产。

## 6. 数据库身份约束（0021）

- `product_image` 新增 `enterprise_id`、`file_asset_id`、`file_asset_version_id`，三者 NOT NULL。
- 复合外键 `(product_id, enterprise_id)` → `product(id, enterprise_id)`：图片不能挂到其他企业的产品。
- 复合外键 `(file_asset_version_id, file_asset_id)` → `file_asset_version(id, file_asset_id)`：版本必须属于同一文件资产。
- 触发器 `nomi_validate_product_image_asset()` 在 INSERT/UPDATE 时要求：资产为 enterprise_owned 且未归档、附件与图片同一企业、`attachment_status='available'`、`scan_status='clean'`、未删除、检测 MIME 为 JPEG/PNG。
- 历史数据由 0021 按 storage_key 回填；无法唯一匹配或不属于 clean 企业附件时迁移失败，不静默改写。预检脚本列出 blocker。
- 重复绑定检查改为按 `file_asset_id`，不再依赖 storage_key 文本。

## 7. 已知限制

- 当前产品图片上传依赖企业供应商申请；尚未实现脱离申请的通用企业上传意图。
- 产品图片仍是企业登录后才能读取的私有内容；本次未引入公共/未认证渲染或 CDN 派生产物，公开产品图需另设媒体发布策略。
- 不提供 GIF、SVG、WebP 或视频；一期只允许 JPEG/PNG。
- 生产对象存储仍未配置；当前使用私有本地存储抽象，生产部署前需配置受控对象存储。
- scanner provider 的生产凭据与回调部署仍需单独完成；未扫描文件不可绑定。
- 已实现前端图片上传、型号/variant 关联、主图设置、说明/排序编辑、删除与 clean 后受控读取；浏览器 E2E 尚未完成。
