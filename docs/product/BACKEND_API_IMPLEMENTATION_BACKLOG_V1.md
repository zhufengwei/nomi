# NOMI 后端 API 开发任务清单 V1.0

- 基线：`API_PAGE_COVERAGE_AUDIT_V1.md` 静态源码审计
- 目标：把页面规格中的后端缺口变成可排期、可验收的开发任务
- 状态：需求/接口草案；不是已实现 API，不可直接视为 OpenAPI 合约
- 原则：复用现有企业成员校验、平台权限体系、文件资产和审计机制；禁止重复造已有产品/工厂/消息能力。

## 0. 实施前统一约束

1. 所有企业业务请求显式传入 enterprise_id 时，服务端必须校验当前账号 active membership、资源归属和操作权限；不能信任客户端传来的租户 ID。
2. 所有文件下载/公开展示必须同时满足对象授权与可信扫描状态 clean；扫描器 unavailable、pending、failed 均禁止下载。
3. 平台运营 API 使用细粒度 platform permission code，不使用硬编码 admin 角色判断。
4. 所有写操作采用事务；关键状态变化写审计事件；并发更新使用状态/版本冲突保护。
5. 响应不得返回未授权企业字段、私密联系人、精确地址或内部文件存储路径。
6. 统一分页、排序、过滤、错误结构和 request ID；写操作成功必须以数据库提交结果为准。
7. 新增端点先写 schema/权限/服务层测试，再开放前端入口；不得用 mock 数据冒充接口。

## 1. P0 — 产品媒体/图片 API

**原因**：`product_image` 表与产品详情图片读取已存在，但未发现产品图片写入路由。初始 SQL 同时已有 `file_asset`、`file_asset_version`、`file_asset_relation`；实施前先解决两套文件结构的统一关系，不新增重复图片表。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/products/{product_id}/images/upload-intents` | 创建产品图片上传意图 |
| POST | `/workbench/products/{product_id}/images` | 将 clean 文件资产版本绑定到产品/型号/variant |
| GET | `/workbench/products/{product_id}/images` | 获取图片列表 |
| PATCH | `/workbench/products/{product_id}/images/{image_id}` | 更新 caption、sort_order、is_primary |
| DELETE | `/workbench/products/{product_id}/images/{image_id}` | 解绑图片，不删除被其他对象引用的资产 |

### 前置设计与规则
- 先审查 `product_image.storage_key` 与 `file_asset/file_asset_version` 双轨问题；推荐统一以 file_asset/version 为文件真相源，product_image 保留展示属性并关联 asset/version。
- 如果需调整 schema，新增向前兼容 migration，并定义现存 product_image 的存量迁移/回填方案；不能直接删旧字段或破坏历史图片。
- 上传意图不能直接复用 `supplier_attachment_upload_intent`，因为它绑定 application_id/step_code；可复用底层上传安全服务，但必须有产品归属授权。
- 绑定时校验资产属于当前企业、扫描状态 clean、文件未归档/隔离；model/variant 必须属于当前 product。
- 每个产品最多一个主图；沿用现有 `uq_product_primary_image` 约束。
- 图片披露范围继承产品目录授权；下载使用短期授权或受控代理，不返回永久公开对象存储地址。

### 验收
跨企业产品 ID 无法绑定；pending/failed/unavailable 文件无法绑定或展示；主图唯一；解绑不破坏其他业务附件引用；旧图片数据可安全迁移并正常读取。

## 2. P0 — 企业成员管理 API

**状态（2026-12-10）**：已新增 `workbench_members.py` 并注册，覆盖成员列表、邀请、待处理邀请、接受/拒绝、角色和状态变更；PostgreSQL 集成测试验证 owner 保护与跨账号接受。复用 `enterprise_membership`，当前一期仅邀请已注册且邮箱已验证的 NOMI 账号，不新增邀请 token 表，也不发送外部邮件。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/organizations/{enterprise_id}/members` | 当前企业成员列表 |
| POST | `/workbench/organizations/{enterprise_id}/invitations` | 创建邀请 |
| GET | `/workbench/organizations/{enterprise_id}/invitations` | 邀请列表 |
| POST | `/organization-invitations/{token}/accept` | 接受邀请 |
| POST | `/workbench/organizations/{enterprise_id}/invitations/{id}/revoke` | 撤销邀请 |
| PATCH | `/workbench/organizations/{enterprise_id}/members/{account_id}` | 变更成员角色/状态 |
| DELETE | `/workbench/organizations/{enterprise_id}/members/{account_id}` | 移除成员 |

### 规则
- 复用现有 enterprise_membership，不新建重复成员主表；角色沿用 owner/admin/editor/viewer。
- 复用 membership_status='invited' 作为待处理邀请；邀请对象必须先有 NOMI 账号，且 `user_account.email` 仅存放身份提供方验证过的邮箱。接受/拒绝要求当前登录 account_id 与邀请行 user_account_id 完全匹配。\n- 当前不发送外部邮件，也不生成可转发的 bearer invitation token；邀请在被邀请人登录后出现在站内待处理列表。若未来支持未注册邮箱邀请或邮件发送，再评估独立 invitation 表、token hash 和 expiry。
- 只有 owner/admin 可管理成员；操作者不得授予高于自身可授予范围的角色。
- 最后一个 active owner 不得被移除或降级。
- 邀请令牌一次性、限时、不可明文写日志；重复邀请有幂等处理。
- 邀请接受后需确认目标账号身份；邀请不能让用户自动加入未授权企业。
- 角色/状态变更写平台/企业审计事件，记录操作者、目标、前后值和原因。
- 平台人员的 platform role assignment 与企业成员关系严格分离。

### 验收
viewer 无写权限；跨企业成员不可见；邀请过期/撤销不可接受；最后 Owner 保护；重复提交不产生重复成员；并发角色变更返回 conflict。

## 3. P1 — 通用企业文件中心 API

**原因**：已有 file_asset、file_asset_version、file_asset_relation 通用资产底表；申请附件 API 和上传意图只覆盖申请场景。缺的是通用业务 API、授权与安全下载，不是文件资产底表。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/files` | 按企业、对象类型、分类、扫描状态分页 |
| POST | `/workbench/files/upload-intents` | 创建企业文件上传意图 |
| POST | `/workbench/files/{file_id}/bindings` | 关联工厂/产品/业务对象 |
| GET | `/workbench/files/{file_id}` | 文件元数据、授权与版本 |
| GET | `/workbench/files/{file_id}/versions` | 版本历史 |
| POST | `/workbench/files/{file_id}/versions` | 上传新版本 |
| PATCH | `/workbench/files/{file_id}/disclosure` | 调整披露范围 |
| GET | `/workbench/files/{file_id}/download` | 安全下载 |

### 规则
- 复用 file_asset/file_asset_version/file_asset_relation，不重复创建文件资产主表。
- 现有 relation 只支持 enterprise/factory/product 三类对象；新增对象类型前先评估 schema 与约束。
- 文件资产与业务对象绑定分离；一个文件可按产品规则允许多对象引用，但不得跨租户引用。
- 分类、来源、上传人、更新时间、版本、扫描状态、披露范围均可追踪。
- 默认 private；公开/平台/指定合作伙伴范围必须由企业有权限成员明确授权。
- 替换版本不覆盖历史版本；下载只允许当前有效且 clean 的版本。
- 不提供客户端任意路径或任意 URL 作为文件来源。

### 验收
租户隔离、授权隔离、版本不可篡改、扫描失败阻断、撤销披露后旧下载链接失效。

## 4. P1 — 生产拼单 API

**状态（2026-12-10）**：已新增 FastAPI 路由模块 `workbench_group_productions.py` 并注册，覆盖列表/创建/详情/草稿编辑/发布/取消/状态迁移/参与意向/订单/进度。当前进入 CI 与集成测试阶段；不得将其标记为生产可用。0013 四张表复用，不新增重复表。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/group-productions` | 按企业/可见范围查询拼单 |
| POST | `/workbench/group-productions` | 创建草稿 |
| GET | `/workbench/group-productions/{id}` | 详情 |
| PATCH | `/workbench/group-productions/{id}` | 编辑草稿 |
| POST | `/workbench/group-productions/{id}/publish` | draft 转 open |
| POST | `/workbench/group-productions/{id}/cancel` | 仅无订单记录时取消 |
| POST | `/workbench/group-productions/{id}/participants` | 买方提交参与意向 |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/confirm` | 发起方确认 pending 意向 |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/reject` | 发起方拒绝 pending 意向 |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/withdraw` | 买方撤回 pending 意向 |
| GET | `/workbench/group-productions/{id}/participants` | 发起方查看参与企业 |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/orders` | 显式创建独立订单记录 |
| GET | `/workbench/group-productions/{id}/orders` | 按企业范围读取订单 |
| POST | `/workbench/group-productions/{id}/confirm` | target_reached → confirmed |
| POST | `/workbench/group-productions/{id}/start-production` | confirmed → in_production |
| POST | `/workbench/group-productions/{id}/complete` | in_production → completed |
| POST | `/workbench/group-productions/{id}/progress` | 记录生产进度 |
| GET | `/workbench/group-productions/{id}/progress` | 读取生产进度 |

### 必须沿用现有数据库状态
- 拼单：draft、open、target_reached、confirmed、in_production、completed、cancelled、expired。
- 参与意向：pending、confirmed、rejected、withdrawn。
- 订单：pending_confirmation、confirmed、cancelled、completed。
- 进度：planning、material_preparation、production、quality_check、ready_to_ship、shipped、completed。

### 规则
- `group_production_order` 已有独立表，订单只能显式创建；参与意向不是订单。
- 数量和单位必须匹配；参与方只能查看自己的意向，发起企业可查看该拼单参与列表。
- 所有 product/model/variant/factory 必须属于发起企业授权范围；买方企业必须有 active membership。
- 不允许客户端自行传入发起方 enterprise_id 后跳过成员校验。
- 目标数量达到后状态变化需事务锁/并发控制；不得重复生成订单。
- 不处理支付、资金托管、合同、质量保证和平台履约担保；进度记录是企业自述。

## 5. P1 — 平台供应商目录只读 API

**原因**：平台审核队列仅代表申请处理，不等于核心供应商管理目录。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/platform/suppliers` | 已入库核心供应商列表 |
| GET | `/platform/suppliers/{enterprise_id}` | 企业入库档案 |
| GET | `/platform/suppliers/{enterprise_id}/factories` | 关联工厂摘要 |
| GET | `/platform/suppliers/{enterprise_id}/products` | 产品目录摘要 |
| GET | `/platform/suppliers/{enterprise_id}/history` | 申请、审核、企业更新历史 |

### 规则
- 默认只读；不得允许运营人员直接代企业改写申报事实。
- 展示来源、申报时间、最近更新时间和授权披露摘要。
- 企业纠错应走有原因、有操作者、有前后值的专门流程。
- 平台审核通过状态不显示为工厂质量认证或实地核验。

## 6. P2 — 平台运营统计与审计查询

### 建议接口
| 方法 | 路径 | 权限 |
|---|---|---|
| GET | `/platform/dashboard/summary` | `platform.dashboard.read` |
| GET | `/platform/audit-events` | `platform.audit.read` |

统计 API 返回明确统计口径、时间范围和 generated_at；不以空值伪造 0。
审计 API 支持 actor/action/resource/outcome/time/request_id 分页筛选，敏感 metadata 脱敏，只读，不提供删除/编辑。

## 7. 与现有 API 的复用清单

不应重写：
- 产品基础 CRUD、型号/variant/规格/MOQ/价格阶梯数据模型。
- 工厂、设备、产能列表/新增。
- 企业目录可见性与企业/工厂/产品搜索。
- 合作消息收件箱、详情、回复、接受/拒绝。
- 入库申请分步骤草稿、提交修订快照、平台审核状态迁移。
- 平台角色授权与申请附件扫描链。

新 API 应在这些既有能力上补足缺口，并通过回归测试保护已有行为。

## 8. 实施顺序与交付门槛

1. P0 产品媒体 API：解决 file_asset/product_image 双轨关系后开发；企业成员 API 初版已实现并进入 CI/集成验证。
2. P1 文件中心与拼单：拼单 API 已有初版实现并进入验证；下一步先补 PostgreSQL 集成/租户隔离测试，再转入文件中心 API。
3. P1 平台供应商目录：明确“入库供应商”查询口径和授权披露。
4. P2 dashboard 与审计检索。
5. 每个阶段要求：Alembic upgrade head、pytest、Ruff、PostgreSQL 16 schema CI、权限/租户隔离测试全部通过；前端联调后再标记可用。


## 9. 数据库迁移对账补充

详见 `DATABASE_SCHEMA_PAGE_AUDIT_V1.md`。本轮确认：
- 生产拼单 4 张业务表已在 0013 migration 中存在；API 任务是实现，不是新增表。
- 通用文件资产 file_asset、file_asset_version、file_asset_relation 已在初始 SQL 存在；当前申请上传意图是 application 专用。
- product_image 已存在且 GET 可读；缺写接口，且需解决 product_image.storage_key 与 file_asset/version 双轨关系。
- enterprise_membership 已存在；成员管理 API 初版已实现。当前只支持已注册且邮箱已验证账号的站内邀请，未支持外部邮件投递和未注册邮箱邀请。
- ProductCreate 有嵌套型号/规格/MOQ/价格阶梯，ProductUpdate 只有基础字段更新，编辑 API 需补齐。

