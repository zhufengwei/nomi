# NOMI 页面—API—数据—权限映射 V1.0

- 对应页面基线：`docs/product/PAGE_DESIGN_INVENTORY_V1.md`
- 审计对象：`main` @ `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- 文档用途：区分“页面有原型”“API 已存在”“完整业务闭环已实现”三种不同状态。
- 注意：下表为代码级路由盘点，不代表已完成浏览器联调。

## 1. 路由注册事实

`backend/app/main.py` 当前注册以下路由模块，统一使用配置中的 API V1 前缀：

| 模块 | 路由前缀 | 当前端点能力 |
|---|---|---|
| routes | 基础路由 | 健康检查、数据库健康检查、当前账号 |
| supplier_applications | `/supplier-applications` | 申请创建/列表/详情、六步骤保存、提交、修订历史 |
| supplier_attachments | `/supplier-applications` | 上传 intent、上传附件、附件列表、下载 |
| platform_supplier_applications | `/platform/supplier-applications` | 审核队列/详情、开始审核、要求补充、通过、拒绝 |
| platform_supplier_attachments | `/platform/supplier-applications` | 审核附件列表和下载 |
| platform_access | `/platform/access` | 平台角色授权列表、授予、撤销 |
| workbench | `/workbench` | 工作台摘要、组织列表、目录资料、企业搜索、收藏企业 |
| workbench_factories | `/workbench/factories` | 工厂 CRUD、设备列表/登记、产能列表/申报 |
| workbench_products | `/workbench/products` | 产品列表、创建、详情、更新 |
| workbench_messages | `/workbench/messages` | 会话创建/列表/详情、已读、决策、回复 |
| scanner_callbacks | `/internal/scanner` | 外部可信扫描器回调（后台基础设施，不是用户页面） |

## 2. 页面与 API 覆盖矩阵

状态：
- **已有**：在当前 main 可见相应路由。
- **部分**：有相关 API，但页面所需完整流程/字段仍需确认。
- **缺失**：当前注册路由中没有对应业务 API，不能在页面上假装已可操作。
- **配置阻塞**：代码路径存在，但必须配置外部身份/扫描服务才能真实工作。

### 2.1 公共站点与身份

| 页面 ID | 页面 | API/数据 | 权限/约束 | 覆盖判断 |
|---|---|---|---|---|
| PUB-01~07 | 官网及公共内容页 | 静态 `marketing-site/index.html`、`zh.html`；联系表单无对应业务 API 证据 | 公开访问；不得使用虚构运营数字 | 静态官网已有；其余内容需设计 |
| AUTH-01~02 | 登录与回调 | OIDC identity/auth 核心模块；`GET /auth/me` | token 校验；OIDC provider、client/callback 配置未就绪 | 配置阻塞 |
| AUTH-03 | 当前企业选择 | `GET /workbench/organizations` | 当前账号有效企业成员关系；角色按企业成员关系返回 | API 已有，页面需正式实现 |
| AUTH-04~05 | 无权限/退出 | 认证与成员校验；客户端会话清理 | 不得仅靠前端隐藏入口 | 页面与 E2E 待实现 |

### 2.2 企业入库门户

| 页面 ID | 页面 | API | 核心数据对象 | 覆盖判断 |
|---|---|---|---|---|
| ENR-01 | 申请总览 | `GET/POST /supplier-applications`、`GET /{id}` | supplier_application | 部分：状态总览和续填 UI 待设计 |
| ENR-02~07 | 六个资料步骤 | `PUT /{id}/steps/{step_code}` | supplier_application_step 及各步骤 payload | API 已有；字段映射和页面规格需逐项核对 |
| ENR-08 | 附件管理 | `POST /{id}/upload-intents`、`POST /{id}/attachments`、`GET /{id}/attachments`、下载 | attachment、file_asset_version、scan job | 部分/配置阻塞：默认扫描器 unavailable，未 clean 不得下载 |
| ENR-09 | 提交确认 | `POST /{id}/submit` | supplier_application_revision | API 已有；前端确认/错误处理待实现 |
| ENR-10 | 进度/历史版本 | `GET /{id}`、`GET /{id}/revisions` | application、revision、review event | 部分：需确认详情响应是否包含页面所需状态字段 |
| ENR-11 | 补充资料处理 | 获取申请详情、步骤保存、再次提交 | application status、revision、review event | 部分：前端流程待实现；须验证 supplement_required 状态闭环 |

### 2.3 工厂工作台

| 页面 ID | 页面 | API | 核心数据对象 | 覆盖判断 |
|---|---|---|---|---|
| WB-01 | 首页 | `GET /workbench/summary` | enterprise、product、factory、conversation、bookmark 汇总 | API 已有；必须只显示真实授权范围数据 |
| WB-02 | 企业搜索 | `GET /workbench/search` | enterprise、factory、product、directory visibility | API 已有；筛选/分页/字段可见性需浏览器验收 |
| WB-03 | 搜索详情 | 当前有搜索结果和目录资料接口；无独立完整企业详情路由证据 | directory profile、企业/工厂/产品公开字段 | 部分/缺失：不得用前端拼出未授权字段 |
| WB-04 | 产品列表 | `GET /workbench/products` | product、product_factory | API 已有 |
| WB-05 | 产品新建/编辑 | `POST/PUT /workbench/products`；`PUT /{id}/structure`；`PUT /{id}/commercial-terms` | product、category、factory relation、models、variants、specifications、MOQs、price tiers | **初版已实现**：结构和商业条款分阶段保存，使用单调递增 configuration_version 防止覆盖；待 CI/E2E |
| WB-06~07 | 产品详情、型号规格、图片 | `GET /workbench/products/{id}`；structure/commercial-terms；images upload-intent/bind/list/patch/delete/content | product model/variant/specification/MOQ/price tier/image/file_asset | **初版已实现**：产品结构、商业条款、clean 图片绑定与私有读取；上传依赖同企业申请附件，待 CI/E2E |
| WB-08~09 | 合作消息收件箱/详情 | `GET /workbench/messages`、`GET /{conversation_id}` | conversation、message | API 已有 |
| WB-10 | 发起合作请求 | `POST /workbench/messages` | conversation、participant、message | API 已有；真实接收方权限、去重和业务关联需 E2E 验证 |
| WB-11~13 | 生产拼单 | `workbench_group_productions.py` 已注册，覆盖拼单、参与意向、订单、状态迁移、进度 | 0013 已创建四张业务表 | **初版已实现**：待 CI、PostgreSQL 端到端、并发和租户隔离验收 |
| WB-14~15 | 工厂档案 | `GET/POST /workbench/factories`、`GET /{factory_id}` | factory_profile、facility、enterprise | API 已有 |
| WB-16 | 设备登记 | `GET/POST /workbench/factories/{factory_id}/equipment` | equipment | API 已有；设备字段保持精简，不采集购买年份 |
| WB-17 | 产能申报 | `GET/POST /workbench/factories/{factory_id}/capacity` | factory capacity declarations | API 已有；企业自述，不自动推算 |
| WB-18 | 客户与合作伙伴列表 | `GET/POST/DELETE /workbench/partners` | partner bookmarks、active cooperation relationships | 已有收藏与有效合作关系列表；不等于完整 CRM/联系人管理 |
| WB-19 | 合作伙伴详情 | 当前无独立完整伙伴详情路由；可从搜索/伙伴列表读取部分信息 | enterprise、directory visibility、relationship | 部分：详情聚合、披露字段和联系人资料需核对/开发 |
| WB-20~21 | 资料与文件 | `GET/POST /workbench/files`、detail、relations、visibility、content | file_asset/version/relation、supplier_application_attachment | 初版已实现：上传依赖同企业申请，clean 下载，private/restricted；版本替换/E2E 待完成 |
| WB-22~24 | 组织成员、邀请、角色管理 | `GET/POST /workbench/members`、`GET /workbench/member-invitations`、accept/decline、PATCH member | enterprise_membership、user_account | **初版已实现**：仅站内邀请已注册且邮箱验证的账号；待 E2E 验收 |
| WB-25 | 企业/工厂切换 | `GET /workbench/organizations`；工厂列表接口 | enterprise membership、factory profile | 部分：企业切换有数据基础，工厂上下文切换需确认 |

### 2.4 平台运营后台

| 页面 ID | 页面 | API | 核心数据对象 | 覆盖判断 |
|---|---|---|---|---|
| ADM-01 | 运营首页 | 当前未发现平台聚合 dashboard API | application/review/admission | 缺失：不能显示虚构 KPI |
| ADM-02 | 审核队列 | `GET /platform/supplier-applications` | supplier_application | API 已有 |
| ADM-03 | 审核详情 | `GET /platform/supplier-applications/{id}` | application、revision、review event | API 已有 |
| ADM-04 | 审核附件 | `GET /platform/supplier-applications/{id}/attachments`、下载 | immutable attachment version、scan status | API 已有；扫描器配置阻塞 |
| ADM-05 | 开始审核 | `POST /{id}/start-review` | application status transition | API 已有 |
| ADM-06 | 要求补充 | `POST /{id}/request-supplement` | review event、comment、status | API 已有 |
| ADM-07 | 审核通过 | `POST /{id}/approve` | review event、supplier admission | API 已有 |
| ADM-08 | 审核拒绝 | `POST /{id}/reject` | review event、reason | API 已有 |
| ADM-09~12 | 供应商/企业/工厂/产品运营管理 | 当前没有完整平台 CRUD/目录管理路由证据 | enterprise、factory、product、admission | 缺失/待核对 |
| ADM-13 | 平台角色权限 | `GET/POST /platform/access/assignments`、`POST /assignments/{id}/revoke` | platform role assignment | API 已有 |
| ADM-14 | 平台操作审计 | 代码中有审计写入点；未见完整审计查询 API | platform_audit_event | 部分：写入不等于可检索管理页面 |
| ADM-15 | 平台账号运营 | `GET /auth/me` 和授权查询 | user_account、platform role assignment | 部分：完整账号运营 API 待核对 |

## 3. 关键缺口清单（正式页面实现前必须处理）

| 优先级 | 缺口 | 影响页面 | 处理要求 |
|---|---|---|---|
| P0 | OIDC provider/callback 未配置 | AUTH、所有受保护页面 | 先确定身份提供方并完成登录回调和会话测试 |
| P0 | 可信扫描器未配置 | ENR-08、ADM-04、WB 文件中心 | 未 clean 一律禁止下载；unavailable 不得视为 clean |
| P1 | 拼单 API 初版已注册，待集成验收 | WB-11~13 | 基于既有四表补齐状态/权限/并发测试及浏览器联调 |
| P1 | 组织成员管理 API 初版已实现，待浏览器 E2E | WB-22~24 | 补齐页面、错误状态与权限联调；未来再扩展未注册邮箱邀请/邮件投递 |
| P1 | 通用文件中心初版已实现，仍缺版本替换/生产存储 | WB-20~21 | 完成独立上传入口、版本管理、归档恢复和浏览器 E2E |
| P1 | 企业搜索详情 API 不完整 | WB-03 | 明确可见字段、详情权限、产品和工厂关联数据 |
| P1 | 产品配置 API 初版已实现；UI 与图片 API 待开发 | WB-05~07 | 完成产品结构/商业条款编辑器；图片 API 需先统一文件资产关系 |
| P1 | 平台运营 dashboard/供应商管理 API 缺失 | ADM-01、ADM-09~12 | 定义真实统计口径和平台管理边界 |
| P2 | 审计查询 API 未见 | ADM-14 | 提供按操作者、动作、对象、时间过滤的只读查询 |
| P2 | 联系需求提交 API 未见 | PUB-05 | 确认官网表单的接收、反垃圾和隐私告知方式 |

## 4. 权限映射原则

| 访问者 | 可访问页面/数据 | 必须执行的校验 |
|---|---|---|
| 未登录访客 | 官网、公开说明、登录入口 | 仅公开内容 |
| 企业 owner/admin/editor | 当前企业授权范围内的读写页面 | 有效 enterprise_membership + 对象租户归属 |
| 企业 viewer | 当前企业授权范围内只读页面 | 有效 membership；所有写操作拒绝 |
| 平台审核人员 | 其平台权限允许的审核队列、详情和审核动作 | `require_platform_permission` 对应权限码 |
| 平台权限管理员 | 平台角色授权管理 | `platform_access.manage` |
| 文件下载用户 | 授权范围内且扫描状态 clean 的文件 | 文件归属/授权 + immutable version + clean verdict |

前端隐藏按钮只改善体验，不构成安全边界。所有读写和下载都必须由后端校验。

## 5. 当前可用于页面设计的真实接口摘要

以下接口以源码装饰器为准，统一前缀由 `settings.api_v1_prefix` 提供：

- 基础：`GET /health`、`GET /health/db`、`GET /auth/me`
- 申请：`POST/GET /supplier-applications`、`GET /{id}`、`PUT /{id}/steps/{step_code}`、`POST /{id}/submit`、`GET /{id}/revisions`
- 申请附件：`POST /{id}/upload-intents`、`POST /{id}/attachments`、`GET /{id}/attachments`、`GET /{id}/attachments/{attachment_id}/download`
- 平台审核：`GET /platform/supplier-applications`、`GET /{id}`、`POST /{id}/start-review`、`POST /{id}/request-supplement`、`POST /{id}/approve`、`POST /{id}/reject`
- 平台附件：`GET /platform/supplier-applications/{id}/attachments`、`GET /{id}/attachments/{attachment_id}/download`
- 平台授权：`GET/POST /platform/access/assignments`、`POST /platform/access/assignments/{assignment_id}/revoke`
- 工作台：`GET /workbench/summary`、`GET /workbench/organizations`、`GET/PUT /workbench/directory-profile`、`GET /workbench/search`、`GET/POST/DELETE /workbench/partners`
- 工厂：`GET/POST /workbench/factories`、`GET /workbench/factories/{id}`、`GET/POST /workbench/factories/{id}/equipment`、`GET/POST /workbench/factories/{id}/capacity`
- 产品：`GET/POST /workbench/products`、`GET/PUT /workbench/products/{id}`
- 合作消息：`POST/GET /workbench/messages`、`GET /{conversation_id}`、`POST /{conversation_id}/read`、`POST /{conversation_id}/decision`、`POST /{conversation_id}/replies`

## 6. 下一步

1. 对产品/工厂/设备/产能/消息/申请 API 做字段级 schema 与数据库约束核对。
2. 对照本矩阵修正页面清单中的覆盖状态。
3. 先完成站点地图和角色流程图，再逐页制作规格。
4. 设计阶段允许标注“接口待开发”，正式前端上线前必须补齐并测试；不允许使用假数据模拟已完成业务。


## 7. 2026-12-10 后端源码与迁移对账补充

详见 `API_PAGE_COVERAGE_AUDIT_V1.md`。本轮静态代码审计确认：
- 产品创建模型已包含型号、variant、灵活规格属性、MOQ 型号/规格关联和价格阶梯；产品更新模型目前只包含产品基础字段，不能据此认为子对象完整可编辑。
- 产品媒体/图片未见在产品请求模型中直接绑定；申请附件路由不能代替产品媒体 API。
- 工厂、设备和产能列表/新增接口均已存在；设备模型不含购买年份。
- 合作消息支持合作请求、采购询价、寻源请求和拼单邀请等消息类型；拼单邀请消息不等于独立拼单业务。
- 企业伙伴 API 已返回收藏项和 active cooperation relationships；没有独立完整伙伴详情聚合路由证据。
- 通用文件中心、平台供应商目录、平台 dashboard、审计查询仍未发现对应完整业务路由；拼单与企业成员管理 API 初版已实现，待浏览器 E2E。
- 平台审核事件会写入 `platform_audit_event`；当前路由盘点未发现审计检索端点。

上述为源码静态审计结论，不代表真实环境已联调或浏览器验收。


数据库迁移补充对账：
- `group_production`、`group_production_participant`、`group_production_order`、`group_production_progress` 已在 0013 migration 建表；状态值必须按数据库 check constraint。
- `file_asset`、`file_asset_version`、`file_asset_relation` 已在初始 SQL 建表；当前缺通用 API。
- `product_image` 已建表并由 GET 读取；写接口缺失，且与 file_asset/version 的统一关联需设计。
- `enterprise_membership` 已有成员角色和状态字段；成员管理 API 已复用现有表实现。站内邀请绑定现有账号 ID，不新增 token 表。


## 8. 2026-12-10 正式前端初版落地

开发分支 `design/page-inventory-v1` 已不再是只有静态原型的空前端，现有真实页面与接口绑定如下：

| 页面 | 当前真实交互 | 尚未完成 |
|---|---|---|
| AUTH 登录 | OIDC Authorization Code + PKCE、BFF HttpOnly cookie、session/logout | 生产 OIDC 配置与浏览器 E2E |
| WB-01 工作台 | summary 统计、企业上下文切换 | 真实数据异常/缓存隔离 E2E |
| WB-04~07 产品 | 产品列表、详情抽屉、工厂/型号/规格/MOQ/价格/受控图片读取 | 产品基础字段与 configuration 编辑器、图片上传/管理 |
| WB-14~17 工厂 | 工厂列表/详情、设备与产能记录展示 | 工厂新增、设备新增、产能新增/编辑 |
| WB-08~10 合作消息 | 收件箱/已发送、详情、已读、回复、接受/拒绝 | 新建消息表单、附件消息 |
| WB-11~13 拼单 | 创建草稿、发布、参与意向、确认/拒绝/撤回、独立订单确认/取消/完成、进度记录 | 编辑器、私有拼单邀请、浏览器 E2E |
| WB-22~24 成员 | 成员列表、邀请已验证账号、撤销待处理邀请、站内接受/拒绝邀请 | 完整角色/状态编辑表单、浏览器 E2E |
| WB-20~21 文件 | 文件资产列表与扫描状态 | 上传、版本替换、关联与披露管理 |
| WB-02 企业搜索、WB-18/19 伙伴 | 尚未接入正式前端 | 搜索筛选、伙伴详情/收藏/合作关系交互 |
| ENR 入库门户 | 新供应商申请向导、六步草稿/完成、附件上传、修订历史、提交快照 | 现有工厂专用流程、完整校验和 E2E |
| ADM 平台后台 | 尚未接入正式前端 | 审核队列、审核详情、运营与审计页面 |

### BFF 安全边界

- 浏览器只访问同源 `/api/auth/*` 与 `/api/backend/*`，不直接持有 bearer token。
- ID Token 存放 HttpOnly/SameSite=Lax cookie；BFF 检查 state、nonce、issuer、audience、expiry；FastAPI 后端仍负责验签和完整 claims 校验。
- BFF 只代理到配置的 FastAPI 根地址与固定 `/api/v1` 路径，不接受客户端任意目标 URL。
- BFF 所有 API 响应设置 private/no-store；文件读取仍由后端检查 membership、对象归属与 clean 扫描状态。

页面清单仍未全部实现；列表/详情初版不能等同于完整页面完成，也不能替代浏览器 E2E。
