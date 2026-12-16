# NOMI 数据库迁移与页面需求对账 V1.0

- 审计基线：`main` 分支 Alembic 0001–0013 及初始 SQL；开发分支新增 0014 ownership scope migration
- 审计日期：2026-12-10
- 方法：读取迁移脚本与 SQL DDL，逐项匹配页面/路由需求
- 本文不表示在实际 PostgreSQL 实例上执行过迁移或查询。

## 1. 关键结论

本次对账修正了部分 API backlog 的“缺口”描述：

1. **生产拼单数据模型已存在**：0013 migration 创建 4 张表；开发分支已新增业务路由、权限和状态迁移初版，并复用原表；并发/租户测试与浏览器 E2E 仍待验收。
2. **通用文件资产基础表已存在**：file_asset、file_asset_version、file_asset_relation 已在初始 SQL 中创建；产品媒体初版复用申请附件上传与扫描，但通用文件中心的上传/对象授权/版本/安全下载 API 仍缺。
3. **产品图片表已存在**：product_image 有产品/型号/variant 关联、storage_key、caption、sort_order、is_primary。已新增产品媒体 API，以 file_asset_version.storage_key 作为产品图片 storage_key，并通过 file_asset_relation 建立 product 关系；仍需旧图片存量迁移与统一文件中心设计。
4. **企业成员关系表已存在**：enterprise_membership 已由成员管理 API 复用；一期邀请限已注册且邮箱已验证的账号，通过 membership_status='invited' 站内接受/拒绝，不新增 token 表。
5. **产品编辑 API 已补初版**：新增 structure 与 commercial-terms 两个版本保护接口，支持稳定子对象 ID 和引用保护；commercial-terms 仅维护 MOQ（产品中心 MOQ-only，不暴露价格/价格档位）；产品图片另有媒体 API。

## 2. 生产拼单现有表（0013_group_production）

| 表 | 职责 | 已有关键字段/约束 |
|---|---|---|
| group_production | 拼单主档 | enterprise、factory、product、model、variant、目标/最低数量、单位、可见范围、截止时间、交期、状态、备注 |
| group_production_participant | 企业参与意向 | buyer_enterprise、requested_quantity、unit、status、note；每个拼单每家企业唯一 |
| group_production_order | 独立订单记录 | participant 唯一关联、buyer、order_quantity、order_status、terms_snapshot |
| group_production_progress | 生产进度记录 | progress_code、完成数量、单位、备注、记录人 |

数据库状态约束（API 必须遵守）：
- 拼单：draft、open、target_reached、confirmed、in_production、completed、cancelled、expired。
- 参与意向：pending、confirmed、rejected、withdrawn。
- 订单：pending_confirmation、confirmed、cancelled、completed。
- 进度：planning、material_preparation、production、quality_check、ready_to_ship、shipped、completed。

数据库已定义目标数量、最低数量、参与数量大于零等约束；model/product、variant/model 采用复合外键保证归属关系。拼单可见范围为 private/platform。

**API 开发边界：**
- 新增路由、schema、服务层和测试；不要再新增同义拼单主表/参与表/订单表。
- 不得将 participant 意向自动解释为订单；只有显式创建 group_production_order 后才是订单记录。
- 不能把“达到目标数量”自动解释为已签约或已付款。
- 现有 progress 表允许记录进度，但平台不能宣称第三方质量检验或平台担保。
- API 状态迁移需严格遵守 DB enum/check constraint；不得使用 backlog 早期草案中的 published/closed 等不在 DB 约束内的状态值。

## 3. 文件资产与产品图片现有表

### 3.1 通用文件资产底座
初始 SQL 已有：
- file_asset：storage_key、原始名称、MIME、大小、SHA-256、上传账号、ownership_scope、visibility、归档时间。开发分支 Alembic 0014 将 applicant_owned 加入 ownership_scope check；企业申请附件写 enterprise_owned，未绑定企业的申请附件写 applicant_owned。ownership_scope 由开发分支 0014 扩展 applicant_owned。
- file_asset_version：file_asset_id、version_no、storage_key、SHA-256、大小。
- file_asset_relation：file_asset_id、relation_type，且 enterprise_id/factory_profile_id/product_id 三者恰好一项非空。

这些表是通用文件管理的底层基础，但不等于已经有通用文件中心 API。file_asset_relation 当前支持的对象类型有限，不能直接绑定任意业务实体。

### 3.2 申请附件与上传意图
- supplier_application_attachment 增加 file_asset/file_asset_version 引用、类别、状态、MIME、哈希、扫描状态、验证/过期/删除时间。
- supplier_attachment_upload_intent 绑定 application_id 和 step_code，是短期、单次使用的申请附件上传意图。
- 上传 token 只保存 SHA-256，不保存明文。上传时按 supplier_application.enterprise_id 设置 file_asset.ownership_scope，避免附件上传代码与数据库 scope check 不一致。
- 申请附件状态/扫描状态有 DB check constraints。

因此不能直接把 supplier_attachment_upload_intent 当作企业通用上传意图复用；可抽取通用安全上传服务，但业务授权和对象绑定需分别实现。

### 3.3 产品图片
product_image 已有 product_id、model_id、variant_id、storage_key、filename、mime、size、checksum、caption、sort_order、is_primary；数据库约束保证 variant 必须关联 model，并且每个产品最多一张主图。
产品媒体 API 已以 file_asset_version.storage_key 作为 product_image.storage_key，并通过 file_asset_relation 建立 product 关系；目前未增加 product_image 到 asset/version 的直接 FK，旧图片仍需存量迁移。

**后续仍需决策：**
- 推荐将 file_asset/file_asset_version 作为统一文件真相源，产品图片表保留产品展示属性，并通过 asset/version ID 关联；如需改表，先设计向前兼容 migration 和旧 storage_key 迁移策略。
- 当前上传复用 supplier_application_attachment 的扫描状态；产品图片只绑定同企业 enterprise_owned 且 clean/available 的 file_asset_version，不自行维护第二套扫描状态。
- clean 扫描状态必须是产品图片绑定和展示前提；不得把静态 URL 当成永久公开链接。

## 4. 企业成员管理现有表

enterprise_membership 已存在：
- user_account_id、enterprise_id、membership_role、membership_status。
- role：owner/admin/editor/viewer。
- status：invited/active/suspended/revoked。
- invited_by、joined_at、ended_at。
- active membership 有唯一索引，企业维度有状态/角色索引。

成员管理 API 已复用现有 membership 行保存待接受邀请；当前仅支持站内邀请已注册且验证邮箱的 NOMI 账号，不发送外部邮件、不支持未注册邮箱。若未来支持邮件/未注册邀请，再增加一次性 token hash 和 expiry。最后一个 active owner 不可被移除/降级。

## 5. 产品目录编辑能力差异

- ProductCreate 接受 models/variants/specifications/moqs（MOQ-only；不包含价格/价格档位字段）。
- ProductUpdate 当前只接收 enterprise_id、product_name、category_name、description、material、brand_name。
- 当前 PUT 更新 product 基础字段并替换分类关联；未见更新型号、规格、MOQ 的事务逻辑。
- 产品 GET 返回图片元数据；图片写接口未发现。

因此产品编辑页应拆分“已支持基础字段更新”和“子对象/图片编辑待 API”两类，不应呈现会静默丢失或无法保存的假编辑控件。

产品中心契约现为 MOQ-only：0011 迁移遗留的 `product_price_tier` 表保留弃用，不通过产品 API 读写，不新增迁移或 DROP；历史价格档位引用仍会阻止删除对应 model/variant（受控 409）。

## 6. 下一步代码开发前置检查

1. 产品图片：初版媒体 API 已建立 storage_key/version 关系；后续需统一文件中心、旧图片迁移和生产对象存储。
2. 拼单：基于四张现有表实现 API 和状态机；先写状态迁移/租户归属/参与方隔离测试。
3. 文件中心：基于现有 file_asset 表实现通用上传意图与授权绑定；确认对象存储 provider 与扫描器生产配置。
4. 成员管理：基于 enterprise_membership 实现成员查询和角色管理；补邀请 token 生命周期。
5. 产品编辑：设计模型/variant/spec/MOQ 的完整替换或差异更新策略，需明确 ID 稳定性、删除限制和并发版本保护。

**结论：本轮应优先补 API 与服务逻辑，而不是先新增数据库实体。任何需要改表的工作必须先证明现有结构无法满足，再提出独立、向前兼容的 Alembic migration。**
