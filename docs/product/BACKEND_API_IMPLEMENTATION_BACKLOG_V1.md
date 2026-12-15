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

**状态（2026-12-10）**：已新增 `workbench_product_media.py` 初版，覆盖 upload-intent、clean asset 绑定、列表、caption/sort/main image 更新、解绑和受控内容读取；复用 file_asset/file_asset_version/file_asset_relation 与供应商申请附件扫描链路，不新建图片文件主表。

### 当前接口
| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/products/{id}/images/upload-intents` | 通过同企业供应商申请创建图片上传意图 |
| POST | `/workbench/products/{id}/images` | 绑定 clean file_asset/version |
| GET | `/workbench/products/{id}/images` | 查询 clean 图片 |
| PATCH | `/workbench/products/{id}/images/{image_id}` | 修改 caption、sort_order、is_primary |
| DELETE | `/workbench/products/{id}/images/{image_id}` | 解绑 |
| GET | `/workbench/products/{id}/images/{image_id}/content` | 私有图片内容读取 |

### 关键规则
- 当前 upload-intent 必须关联同一企业的可编辑 supplier_application；上传复用申请附件上传路由和扫描队列。
- 只接受 JPEG/PNG；绑定前必须 attachment_status=available、scan_status=clean、deleted_at IS NULL。
- file_asset 必须 enterprise_owned 且未归档；version 必须属于该 asset。
- 绑定事务内再次锁定并检查 clean 附件；不返回永久公开存储 URL。
- 内容读取每次重新校验 active membership、product.enterprise_id、附件 clean/available 和资产归属。
- 删除只解除 product_image 与 file_asset_relation 的业务绑定，不删除文件资产或原始申请附件。
- 产品图片仍依赖企业供应商申请作为上传入口；后续统一文件中心完成后再解耦。
- 生产对象存储与 scanner provider 的生产配置尚未完成，未扫描文件不可绑定。

### 验收
新增 schema/路由和 PostgreSQL 集成测试；CI 通过后再标记后端初版通过。浏览器图片管理器、对象存储部署、扫描器生产回调仍待验收。

## 2. P0 — 企业成员管理 API

**状态（2026-12-10）**：已新增 `workbench_members.py` 并注册，覆盖成员列表、邀请、待处理邀请、接受/拒绝、角色和状态变更；PostgreSQL 集成测试验证 owner 保护与跨账号接受。复用 `enterprise_membership`，当前一期仅邀请已注册且邮箱已验证的 NOMI 账号，不新增邀请 token 表，也不发送外部邮件。

### 当前接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/members?enterprise_id=...` | 当前企业成员列表 |
| POST | `/workbench/members/invitations` | 通过已验证邮箱邀请现有 NOMI 账号 |
| GET | `/workbench/member-invitations` | 当前账号待处理邀请 |
| POST | `/workbench/member-invitations/{membership_id}/accept` | 接受邀请 |
| POST | `/workbench/member-invitations/{membership_id}/decline` | 拒绝邀请 |
| POST | `/workbench/members/invitations/{membership_id}/revoke?enterprise_id=...` | 撤销待处理邀请 |
| PATCH | `/workbench/members/{membership_id}?enterprise_id=...` | 调整角色/状态 |

### 规则
- 复用现有 enterprise_membership，不新建重复成员主表；角色沿用 owner/admin/editor/viewer。
- 复用 membership_status='invited' 作为待处理邀请；邀请对象必须先有 NOMI 账号，且 user_account.email 仅存放身份提供方验证过的邮箱。
- 接受/拒绝要求当前登录 account_id 与邀请行 user_account_id 完全匹配；其他账号不能接受或拒绝。
- 当前不发送外部邮件，也不生成可转发的 bearer invitation token；邀请在被邀请人登录后出现在站内待处理列表。未来支持未注册邮箱邀请或邮件发送时，再设计独立 invitation 表、token hash 和 expiry。
- owner 可管理全部成员角色；admin 只能邀请 editor/viewer 并管理 editor/viewer；editor/viewer 不能管理成员。
- owner 可以在存在其他 active owner 时自行降级；最后一个 active owner 不得降级、暂停或撤销。
- revoked 成员不能直接恢复，必须重新邀请；suspended 成员可由 owner/admin 按权限恢复。
- 平台人员的 platform role assignment 与企业成员关系严格分离。

### 当前验收
已覆盖已验证账号邀请、站内待处理邀请、接受/拒绝身份绑定、成员列表、owner 提升/降级、admin 权限边界和最后 owner 保护。外部邮件、未注册邮箱邀请、成员变更审计事件和浏览器 E2E 尚未实现。

## 3. P1 — 通用企业文件中心 API

**状态（2026-12-10）**：已新增 `workbench_files.py` 初版，覆盖上传意图、企业文件列表/详情、版本状态、企业/工厂/产品关联、private/restricted 可见性和 clean 内容下载；复用现有文件资产与申请附件扫描链路。

### 当前接口
| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/files/upload-intents` | 基于同企业申请创建上传意图 |
| GET | `/workbench/files?enterprise_id=...` | 企业文件列表 |
| GET | `/workbench/files/{asset_id}?enterprise_id=...` | 文件详情、版本与关联 |
| POST | `/workbench/files/{asset_id}/relations` | 关联企业/工厂/产品 |
| DELETE | `/workbench/files/{asset_id}/relations/{relation_id}` | 解除关联 |
| PATCH | `/workbench/files/{asset_id}/visibility` | owner/admin 设置 private/restricted |
| GET | `/workbench/files/{asset_id}/content` | 受控下载 clean 文件版本 |

### 规则
- 只处理 enterprise_owned 文件；applicant_owned 不进入企业文件中心。
- 上传依赖同企业 supplier_application，复用原上传 token 和扫描队列。
- 关联对象仅限 enterprise_document、factory_document、product_document；目标必须属于当前企业。
- 新建关联前必须存在 clean/available 版本，并在事务内重新锁定扫描记录。
- private 允许企业 active 成员读取；restricted 仅 owner/admin 可读取。
- 不允许 public；暂不开放 shared_with_operator。
- 不暴露 storage_key 或永久 URL；下载每次校验 clean/available。
- 删除 relation 只解绑，不删除文件资产、版本、原始附件或物理文件。

### 当前限制
- 尚未实现同一 file_asset 的新版本上传/替换；每次申请附件上传目前生成新的 file_asset。
- 上传依赖 supplier_application；尚未解耦为完全通用的企业上传入口。
- 生产对象存储、可信扫描器生产凭据/回调、归档恢复与浏览器文件中心仍待完成。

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
| POST | `/workbench/group-productions/{id}/orders/{order_id}/confirm` | 买方确认待确认订单 |
| POST | `/workbench/group-productions/{id}/orders/{order_id}/cancel` | 取消待确认订单 |
| POST | `/workbench/group-productions/{id}/orders/{order_id}/complete` | 发起企业标记订单完成 |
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
- 产品基础 CRUD、型号/variant/规格/MOQ 数据模型（MOQ-only，不含价格/价格档位字段）。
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
- ProductCreate 有嵌套型号/规格/MOQ（MOQ-only；不含价格/价格档位），ProductUpdate 只有基础字段更新，编辑 API 需补齐。



## 工厂设备与产能编辑 API 进展（2026-12-10）

- 已实现 `PUT /workbench/factories/{factory_id}/equipment/{equipment_id}` 与 `PUT /workbench/factories/{factory_id}/capacity/{capacity_record_id}`。
- 两个接口均先校验当前企业 writer 权限和工厂归属；设备地点必须属于该工厂；产能关联产品必须属于当前企业且已关联该工厂。
- 产能更新校验数量、周期和日期范围；不存在或跨工厂记录返回 404。
- 前端设备与产能列表已增加编辑入口；删除 API/UI 仍未实现。
