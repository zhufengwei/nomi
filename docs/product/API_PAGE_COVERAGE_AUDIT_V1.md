# NOMI 页面—后端 API 代码对账审计 V1.0

- 审计对象：`zhufengwei/nomi` 的 `main` 分支后端源码
- 审计日期：2026-12-10
- 审计方式：逐文件检查 FastAPI 路由注册、router decorator、Pydantic 请求模型和关键 SQL 操作
- 范围：企业工作台、产品、工厂、消息、合作伙伴、入库申请、平台审核、附件
- 结论只描述源码中可见能力；未进行生产环境接口调用，不代表真实部署环境已可用。

## 1. 注册路由清单（源码确认）

`backend/app/main.py` 实际注册以下业务路由：
- `/workbench`
- `/workbench/messages`
- `/workbench/products`
- `/workbench/factories`
- `/supplier-applications`
- `/supplier-applications` 的附件路由
- `/platform/supplier-applications`
- `/platform/supplier-applications` 的附件路由
- `/platform` 的角色授权路由
- 扫描器回调路由
- health 与 auth/me

注意：以上为 router prefix，最终完整路径还要加配置项 `api_v1_prefix`。

## 2. 已有能力（路由与模型代码确认）

### 2.1 企业工作台与企业搜索
文件：`backend/app/api/workbench.py`

| 路由 | 方法 | 代码确认的能力 |
|---|---|---|
| `/workbench/summary` | GET | 企业工作台统计：产品、工厂、收藏伙伴、收件/发件请求、未读会话 |
| `/workbench/organizations` | GET | 当前账号有效企业成员关系列表 |
| `/workbench/directory-profile` | GET/PUT | 企业目录可见范围与可搜索字段 |
| `/workbench/search` | GET | 按企业/工厂/产品搜索；支持分页与 entity_type |
| `/workbench/partners` | GET/POST/DELETE | 收藏伙伴列表、合作关系列表、创建/删除收藏 |

搜索可见性按企业目录设置控制；合作伙伴收藏是企业维度，不是单纯个人收藏。
现有伙伴 GET 返回 bookmarks 与 active cooperation relationships，但没有单独的伙伴详情聚合路由，也没有从该文件确认内部备注更新 API（创建收藏时可写 note）。

### 2.2 产品
文件：`backend/app/api/workbench_products.py`

| 路由 | 方法 | 代码确认的能力 |
|---|---|---|
| `/workbench/products` | GET/POST | 产品列表与创建 |
| `/workbench/products/{product_id}` | GET/PUT | 产品详情与更新 |

请求模型明确包含：
- 产品名称、分类、描述、材质、品牌。
- 一个或多个实际生产工厂关联及生产关系类型。
- 多型号（model_code/model_name）。
- 每个型号下多个 variant。
- 每个 variant 下灵活规格属性（attribute_name/value/unit_code）。
- MOQ 可关联 model_index 与 variant_index，含数量、单位、备注。
- 产品中心采用 MOQ-only 契约：请求模型不接受任何价格/币种/价格档位字段。

重要差异：产品请求模型支持型号、规格、MOQ（MOQ-only，不含价格/价格档位字段）；现已新增产品图片媒体 API，但图片上传暂时复用同企业 supplier_application 的附件上传和 clean 扫描流程。当前产品主 router 仍未发现产品删除路由。

### 2.3 工厂、设备与产能
文件：`backend/app/api/workbench_factories.py`

| 路由 | 方法 | 代码确认的能力 |
|---|---|---|
| `/workbench/factories` | GET/POST | 工厂列表与创建 |
| `/workbench/factories/{factory_id}` | GET | 工厂详情 |
| `/workbench/factories/{factory_id}/equipment` | GET/POST | 设备登记列表与新增 |
| `/workbench/factories/{factory_id}/capacity` | GET/POST | 企业申报产能列表与新增 |

设备模型字段包含类别、名称、品牌、型号、数量、来源、使用状态、可选 facility_id 和备注；没有购买年份字段。产能模型支持产品关联、类型、数量/单位、周期、起止日期和统计日期。源码未显示根据设备自动推算产能。

### 2.4 合作消息
文件：`backend/app/api/workbench_messages.py`

| 路由 | 方法 | 代码确认的能力 |
|---|---|---|
| `/workbench/messages` | GET/POST | 会话列表与创建 |
| `/workbench/messages/{conversation_id}` | GET | 会话详情 |
| `/workbench/messages/{conversation_id}/read` | POST | 标记已读 |
| `/workbench/messages/{conversation_id}/decision` | POST | 接受/拒绝会话 |
| `/workbench/messages/{conversation_id}/replies` | POST | 回复 |

会话类型枚举含 cooperation_request、purchase_inquiry、sourcing_request、group_production_invitation。
注意：`group_production_invitation` 是消息类型，不是拼单业务对象管理 API。

### 2.5 入库申请与平台审核
文件：`backend/app/api/supplier_applications.py`、`platform_supplier_applications.py`

- 企业侧：创建申请、申请列表/详情、保存分步骤草稿、提交、查看修订历史。
- 步骤代码：enterprise、factory、products、equipment_capacity、quality_qualification、site_media、submit。
- 提交时创建不可变 revision 快照并计算 SHA-256。
- 平台侧：申请队列/详情、开始审核、要求补充、通过、拒绝。
- 审核动作按当前状态进行状态迁移，写 review event 与 platform audit event。

### 2.6 附件
文件：`backend/app/api/supplier_attachments.py`、`platform_supplier_attachments.py`

- 已有能力是供应商申请上下文中的附件上传意图、上传、列表、下载，以及平台审核端附件查看/下载。
- 不能据此推断存在通用企业文件中心或企业任意文件版本管理；产品图片已有专用绑定/读取 API，但上传入口依赖 supplier_application。

### 2.7 平台角色授权
文件：`backend/app/api/platform_access.py`
- 已有平台角色 assignment 列表、授权、撤销。
- 这不是企业组织成员邀请/成员角色管理 API。

## 3. 页面/API 缺口（按源码未发现对应业务路由）

| 页面/功能 | 现状 | 开发判断 |
|---|---|---|
| 生产拼单列表/详情/创建/编辑/取消/参与意向/订单/进度 | 已新增 `workbench_group_productions.py` 并注册；复用 0013 四张表 | 初版 API 已实现；CI、PostgreSQL 端到端、并发和租户隔离测试待验收 |
| 企业成员列表/邀请/接受/拒绝/角色状态管理 | `workbench_members.py` 已注册；复用 enterprise_membership；邀请仅限已注册且邮箱验证的账号 | 初版 API 与 PostgreSQL 集成测试已实现；外部邮件、未注册邮箱邀请和独立成员审计仍未实现 |
| 通用企业文件中心 | 新增 `workbench_files.py`：列表/详情/版本状态、上传意图、企业/工厂/产品关联、private/restricted、clean 下载 | 初版 API 已实现；同企业申请上传依赖、版本上传替换和生产存储配置仍待完成 |
| 产品图片绑定/产品媒体管理 | 新增 `workbench_product_media.py`：upload-intent、clean asset 绑定、列表、主图/排序、解绑、私有内容读取 | 初版已实现；上传仍依赖同企业 supplier_application；对象存储/scanner 生产配置和浏览器 E2E 待完成 |
| 伙伴详情聚合 | 搜索结果与伙伴列表可用；未发现伙伴详情独立路由 | 可先由搜索/伙伴数据组合页面，但正式详情需字段授权方案 |
| 平台核心供应商总览 | 目前平台侧列表主要是申请队列，不等于已入库供应商目录 | 需要核心供应商只读查询 API |
| 平台工厂/产品管理查询 | 未发现独立平台运营检索路由 | 需按平台权限设计只读查询 |
| 平台运营统计首页 | 企业工作台有 summary；未发现平台运营汇总 API | 需要独立聚合统计 API |
| 平台审计事件查询 | 审核动作会写 platform_audit_event；未发现审计查询 router | 需要只读审计检索 API |
| 持久化企业/工厂上下文切换 | organizations 可查询企业列表；未确认专用上下文切换接口 | 先确认前端请求级 enterprise_id 模式，再决定是否需要 API |

## 4. 字段目录与代码的关键对齐结果

| 产品字段目录 | 后端模型对账 |
|---|---|
| 产品名称、分类、描述、材质、品牌 | 已见 |
| 实际生产工厂关系 | 已见，且至少一个 factory_relations |
| 型号 | 已见 |
| 规格参数名称/值/单位 | 已见 |
| MOQ 数量/单位/型号/规格关联 | 已见，使用 model_index/variant_index |
| 价格/价格档位 | 不在产品 API 契约内（产品中心 MOQ-only；遗留表 `product_price_tier` 保留弃用） |
| 产品图片 | `workbench_product_media.py` 已实现 clean asset 绑定、排序/主图、解绑和私有内容读取；上传复用申请附件链路 |
| 设备名称/品牌/型号/数量/状态 | 已见 |
| 设备购买年份 | 未见，符合不采集原则 |
| 产能数量/单位/周期/统计日期 | 已见 |
| 联系人/联系人邮箱/官网等企业主档字段 | 不能从当前产品/工厂 router 推断；需检查入库步骤 schema 与迁移字段 |

## 5. 开发优先级建议

### P0：支撑当前页面可真实使用
1. 产品图片/媒体初版 API 已实现；后续统一文件中心需解耦 supplier_application 上传依赖。
2. 企业组织成员管理：成员列表、邀请、接受、撤销、角色变更、最后 Owner 保护。
3. 产品/工厂/设备/产能页面与现有 API 的端到端联调和权限测试。
4. 企业搜索、伙伴收藏、合作消息的真实前端流程。

### P1：核心业务闭环
1. 生产拼单领域模型、状态机、参与意向和通知；与“消息邀请”分开。
2. 通用企业文件中心（租户隔离、关联对象、披露范围、版本、扫描状态）。
3. 平台核心供应商目录与企业/工厂/产品只读管理视图。
4. 企业/工厂上下文切换的服务端授权和客户端缓存隔离。

### P2：平台运营与治理
1. 平台运营统计 API。
2. platform_audit_event 检索 API（只读、脱敏、分页、筛选）。
3. 伙伴详情聚合 API（仅在前端组合现有数据不足时建设）。

## 6. 不应误判的边界

- 平台审核申请通过，不等于平台验证工厂真实生产能力。
- 企业自述产能不是平台校准产能。
- 消息中的拼单邀请不是拼单订单。
- 产品型号/规格/MOQ 的后端能力已存在；新增 structure 与 commercial-terms 写 API，待 CI/集成验收，不应重复造字段模型。
- 申请附件是当前通用文件中心与产品媒体复用的底层上传/扫描链路；文件中心仍缺独立上传意图和同一资产新版本替换。
- 平台角色 assignment 不是企业成员角色。
- 有 audit event 写入，不等于有审计查询页面/API。
- 本文只基于源码审计，仍需 CI、数据库迁移与浏览器 E2E 验证。


## 7. 入库步骤字段校验强度补充

文件：`backend/app/schemas/application_steps.py`

- 步骤保存使用通用 `payload: dict[str, Any]`，不是每一步一套完整 Pydantic 字段模型。
- 标记 complete 时，当前 validator 主要检查步骤 payload 非空及至少出现一个可识别字段/列表。
- 企业步骤进一步检查企业名称别名之一和两位 country_code。
- 产品步骤检查至少一条产品记录且每条记录有 product_name/name/title 之一。
- 设备产能步骤主要检查所选列表元素是对象；并未在该 validator 中强制完整的设备/产能字段组合。
- 工厂、质量资质、现场媒体步骤的字段检查仍属于“最低限度存在性校验”，不是结构完整性或真实性核验。
- 模块注释明确：这些校验只验证最低限度的申报，不验证提交信息真实性。

**设计影响：** `FORM_FIELD_CATALOG_V1.md` 中列出的完整字段目前是产品设计目录，不应误称为后端已强制校验的 schema。正式前端需要按现有 validator 的真实要求处理提交，同时后端下一阶段应逐步骤建立结构化 Pydantic schema、枚举、长度/格式、关联对象租户归属校验和自动化测试。不得把“资料齐全”文案写成“资料真实已核验”。

## 8. 产品图片字段补充

产品详情 SQL 读取 `product_image` 元数据；独立 `workbench_product_media.py` 已支持：
- upload-intent：复用同企业 supplier_application 附件上传链路，step_code 固定 products。
- 绑定：只允许 enterprise_owned 且 attachment_status=available、scan_status=clean、未删除的 file_asset_version。
- 列表、caption/sort_order/is_primary 更新、解绑。
- 受控私有内容读取：每次检查企业 membership、产品归属和 clean 状态，不暴露 storage_key 或永久公开 URL。
- 通过 file_asset_relation 建立 product_image 业务关联；删除图片只解除关系，不删除文件资产。

限制：产品图片上传仍依赖同企业 supplier_application；统一文件中心后续需解耦上传入口。生产对象存储、scanner provider 生产凭据/回调和浏览器 E2E 未完成。

## 9. 数据库迁移复核修正

详见 `DATABASE_SCHEMA_PAGE_AUDIT_V1.md`：
- 0013 migration 已建立拼单四表；开发分支已实现拼单 API 初版。
- file_asset/file_asset_version/file_asset_relation 已存在；文件中心 API 初版已实现，上传仍复用 supplier_application，版本替换和生产存储待完成。
- product_image 已有媒体写 API，storage_key 对接 file_asset_version，并通过 file_asset_relation 建立产品关系；尚未增加直接 FK，旧图片迁移待完成。
- enterprise_membership 已有成员管理 API 初版，站内邀请仅限已注册且邮箱已验证账号。
- ProductCreate 与 ProductUpdate 的子对象能力差异已通过 structure/commercial-terms 两个 API 初版补齐；浏览器 E2E 待完成。
- file_asset ownership_scope 由 Alembic 0014 增加 applicant_owned；企业申请附件使用 enterprise_owned。



## 伙伴目录披露撤回补充审计（2026-12-10）

- 收藏列表此前直接返回目标企业 legal_name/country_code/registered_city，即使目标企业后来将目录可见性切换为 private，仍可能从既有收藏记录看到已撤回的公开字段。
- 已调整 `GET /workbench/partners` 收藏列表：legal_name 仅在 visibility_scope=platform 且 searchable_fields 包含 name 时返回；地区字段仅在 location 被授权时返回。内部 note 仍归收藏企业所有，可见且可编辑。
- 已调整 `POST /workbench/partners`：新建收藏仍要求目标企业 platform 可见；对既有收藏，仅允许更新内部 note，不因目标企业退出公开目录而锁死内部备注维护。
- 新增集成测试覆盖目标企业撤回公开目录后字段隐藏、既有 note 保留与继续更新。
- 前端伙伴列表对已撤回公开范围的企业显示中性提示，不猜测或复述被隐藏字段。


## 伙伴详情 API 补充（2026-12-10）

- 新增 `GET /workbench/partners/{target_enterprise_id}?enterprise_id=...`，要求当前企业有效成员。
- 详情只返回目标企业目录授权字段：name、location、business_types、products 分别受 searchable_fields 控制；工厂名称/位置也按对应授权字段返回。
- 目标企业撤回平台目录可见性后，只有既有收藏或有效合作关系的企业仍可打开内部记录，但公开名称、地区、业务类型、产品和工厂字段均隐藏。
- 详情只返回产品名称与工厂名称/位置，不返回联系方式、联系人、商业条款、文件或未授权字段。
- 前端企业搜索、伙伴收藏和合作关系均可打开统一详情抽屉；内部收藏备注可编辑。
- 已增加集成测试覆盖公开详情、撤回披露、内部收藏记录保留与取消收藏后访问拒绝。


## 入库步骤结构化校验补充（2026-12-10）

- `products` 完成时逐项要求产品名称与实际生产工厂名称。
- `factory` 完成时要求工厂名称、两位国家代码、城市和详细地址。
- `equipment_capacity` 完成时检查设备类别/名称/正数量、设备状态与来源枚举；产能记录检查非负数量、单位、周期枚举、统计日期和周期日期顺序。
- 前端六步向导已将产品、设备、产能、资质名称和现场图片说明改为结构化列表，并缓存步骤切换中的未保存内容。
- 后端目前仍以通用 JSON payload 接收，但完成态增加了逐步字段校验；后续仍需逐步骤 Pydantic schema、数据库约束映射和更完整集成测试。


## 工厂设备/产能编辑 API 补充（2026-12-10）

- `PUT /workbench/factories/{factory_id}/equipment/{equipment_id}`：更新设备类别、名称、品牌、型号、数量、来源、状态、所属生产地点和备注。
- `PUT /workbench/factories/{factory_id}/capacity/{capacity_record_id}`：更新产品关联、产能类型、数量/单位、周期和统计日期。
- 两个接口在写入前校验当前企业 writer 权限及工厂归属；设备地点必须属于工厂，产能产品必须属于当前企业且已关联当前工厂。
- 产能周期结束日期不得早于开始日期；不存在或跨工厂记录返回 404。
- 前端设备/产能列表已接入编辑弹窗；删除接口和删除 UI 仍未实现。
