# NOMI 页面—API—数据—权限映射 V2.1

- 更新日期：2026-12-16
- 审计对象（运行代码）：`fix/nomi-core-acceptance-v1` @ `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`（PR #6）；V2.1 增量：`feat/enterprise-upload-lifecycle-v1`（基于 main `6769d4ce15ff8f66aad0dfb554d649e84e3815e3`，Issue #7 通用上传生命周期，Draft PR 待审查）
- 上游基线：`design/page-inventory-v1` @ `2e40d6261fa408ab2f6070c1145cb94410404a4b`（PR #2），base `main`
- 文档所在分支：`design/page-inventory-v1`（PR #2，仍为 Draft）；本 V2.1 更新在 `feat/enterprise-upload-lifecycle-v1`
- 关联设计：PR #8 `design/enterprise-upload-lifecycle-v1` @ `52d1a2ac6276d635ba93bd8a17cedb480fa6133f`（设计提案）；Issue #7 通用上传生命周期已按最小风险方案实现迁移 `0031_enterprise_upload_lifecycle`（扫描 worker/对象存储适配器已实现可选组件，真实环境仍未部署验证）
- 对应页面清单：`docs/product/PAGE_DESIGN_INVENTORY_V1.md`
- 文档用途：区分“页面存在”“API 存在”“业务闭环已实现”三种状态，并固定当前代码事实。
- 证据边界：V2.0 为源码静态审计；V2.1 增量基于本地隔离 PG16 集成测试与代码实现记录，未在生产 OIDC/真实 scanner/对象存储环境运行，未在真实部署执行迁移。状态表示“代码路径存在”，不表示环境已配置或业务已验收。

## 0. 状态定义

| 状态 | 含义 |
|---|---|
| **已实现且有 API** | 后端路由存在，前端页面已接入真实接口；仍不等于浏览器 E2E 或生产验收 |
| **仅 API** | 后端路由存在，前端没有对应页面或交互 |
| **仅 UI** | 前端页面或静态内容存在，但没有对应的业务 API |
| **部分实现** | API 或页面只覆盖部分字段、工作流、权限或上下文 |
| **未实现** | 没有路由、页面或对应数据表；相邻功能或消息类型不能替代 |
| **配置阻塞** | 代码路径存在，但缺少 OIDC / 扫描器 / 存储等外部配置才能真实工作（附加标记，不单独作为状态） |

“审核通过”不等于“供应商已入库并形成平台目录”；“消息存在”不等于“采购订单”；“拼单”不等于“采购寻源”。见 §5。

## 1. 基线与分支关系

| 分支 / PR | HEAD | base | 状态 | 说明 |
|---|---|---|---|---|
| `design/page-inventory-v1`（PR #2） | `2e40d6261fa408ab2f6070c1145cb94410404a4b` | `main` | OPEN / Draft | 页面清单、产品文档与初版前端落地 |
| `fix/nomi-core-acceptance-v1`（PR #6） | `569ea27a267a26bc0af42a4d52124cdba8fc2c9a` | `design/page-inventory-v1` | OPEN | 核心工作台验收修复；本矩阵的运行代码基线 |
| `design/enterprise-upload-lifecycle-v1`（PR #8） | `52d1a2ac6276d635ba93bd8a17cedb480fa6133f` | `fix/nomi-core-acceptance-v1` | OPEN / Draft | 文件生命周期设计；未执行 DDL，未实现 worker |

PR #6 叠加在 PR #2 之上，因此运行代码 = PR #6 HEAD `569ea27`。本文件在 PR #2 分支维护，描述的是该堆叠分支的合并后状态；PR #6 合并前，PR #2 单分支并不包含全部被描述的路由。

本轮执行前重新读取 PR #2、PR #6、PR #8 的 HEAD，与派单基线一致，无 SHA 漂移。

## 2. 路由注册事实

`backend/app/main.py:45-60` 注册以下模块，统一前缀 `settings.api_v1_prefix`（默认 `/api/v1`）。端点以源码装饰器为准。

| 模块（文件） | 前缀 | 端点（行号） |
|---|---|---|
| `routes.py` | 基础 | `GET /health`（13）、`GET /health/db`（18）、`GET /auth/me`（26） |
| `supplier_applications.py` | `/supplier-applications` | `POST`（126）、`GET`（210）、`GET /{id}`（245）、`PUT /{id}/steps/{step_code}`（270）、`POST /{id}/submit`（336）、`GET /{id}/revisions`（508） |
| `supplier_attachments.py` | `/supplier-applications` | `POST /{id}/upload-intents`（169）、`POST /{id}/attachments`（252）、`GET /{id}/attachments`（529）、`GET /{id}/attachments/{attachment_id}/download`（552） |
| `scanner_callbacks.py` | `/internal/scanner` | `POST /{provider_id}/callback`（33，`attachment_id` 可选）；后台回调，不是用户页面 |
| `upload_sessions.py` | `/workbench/upload-sessions` | `POST`（创建通用上传会话）、`POST /{session_id}/content`（一次性 token 上传）、`POST /{session_id}/revoke`（writer 撤销）；Issue #7 新增 |
| `platform_supplier_applications.py` | `/platform/supplier-applications` | `GET`（148）、`GET /{id}`（172）、`POST /{id}/start-review`（213）、`POST /{id}/request-supplement`（233）、`POST /{id}/approve`（254）、`POST /{id}/reject`（274） |
| `platform_supplier_attachments.py` | `/platform/supplier-applications` | `GET /{id}/attachments`（64）、下载（119） |
| `platform_access.py` | `/platform/access` | `GET /assignments`（34）、`POST /assignments`（65）、`POST /assignments/{id}/revoke`（185） |
| `workbench.py` | `/workbench` | `GET /summary`（86）、`GET /organizations`（139）、`GET/PUT /directory-profile`（175/208）、`GET /search`（249）、`GET /partners`（460）、`GET /partners/{target_enterprise_id}`（532）、`POST /partners`（683）、`DELETE /partners/{target_enterprise_id}`（749） |
| `workbench_factories.py` | `/workbench/factories` | `GET`（168）、`POST`（227）、`GET /{id}`（307）、`GET/POST /{id}/equipment`（352/377）、`PUT /{id}/equipment/{equipment_id}`（434）、`GET/POST /{id}/capacity`（502/612）、`PUT /{id}/capacity/{capacity_record_id}`（529） |
| `workbench_products.py` | `/workbench/products` | `GET`（225）、`POST`（280）、`GET /{id}`（507）、`PUT /{id}`（671） |
| `workbench_product_configuration.py` | `/workbench/products` | `PUT /{id}/structure`（342）、`PUT /{id}/commercial-terms`（566） |
| `workbench_product_media.py` | `/workbench/products` | `POST /{id}/images/upload-intents`（202）、`POST /{id}/images`（253）、`GET /{id}/images`（367）、`PATCH/DELETE /{id}/images/{image_id}`（417/458）、`GET /{id}/images/{image_id}/content`（508） |
| `workbench_messages.py` | `/workbench/messages` | `POST`（150）、`GET`（229）、`GET /{id}`（340）、`POST /{id}/read`（378）、`POST /{id}/decision`（413）、`POST /{id}/replies`（475） |
| `workbench_group_productions.py` | `/workbench/group-productions` | 列表/创建（335/387）、详情/更新（456/493）、发布/取消（552/585）、参与意向（618/797/810/823/863）、订单（888/987/1032/1077/1200）、状态（1162/1174/1186）、进度（1231/1295） |
| `workbench_members.py` | `/workbench` | `GET /members`（118）、`POST /members/invitations`（154）、`POST /members/invitations/{id}/revoke`（291）、`GET /member-invitations`（352）、`POST /member-invitations/{id}/accept|decline`（376/417）、`PATCH /members/{id}`（459） |
| `workbench_files.py` | `/workbench/files` | `POST /upload-intents`（319）、`GET`（359）、`GET /{asset_id}`（397）、`POST /{asset_id}/relations`（514）、`DELETE /{asset_id}/relations/{relation_id}`（627）、`PATCH /{asset_id}/visibility`（680）、`GET /{asset_id}/content`（720） |

### 2.1 未注册的业务域（检索结论）

以下业务域在 `backend/app/api/`、`backend/app/main.py` 和 `frontend/src/app/` 中没有对应路由、页面或数据模型注册：

| 业务域 | 检索结论 | 相邻但不能替代的功能 |
|---|---|---|
| 采购寻源与采购需求 | 无 `procurement` / `sourcing` 路由、表或页面；仅消息类型 `purchase_inquiry`、`sourcing_request`（`workbench_messages.py:14-20`） | 合作消息、拼单 |
| 官网客户线索中心 / CRM | 无 `lead` / `crm` 路由、表或页面；官网联系入口是 `mailto:`（`marketing-site/index.html:4`） | 供应商入库申请、企业合作伙伴收藏 |
| 平台供应商目录管理 | 无平台企业/工厂/产品目录 CRUD 或检索路由；平台侧只有入库审核（`platform_supplier_applications.py`） | 企业自助目录资料、入库审核 |
| 平台审计检索 | 只有 `platform_audit_event` 写入（`platform_access.py:158,236`、`platform_supplier_applications.py:116`、`platform_supplier_attachments.py:43`、`supplier_attachments.py:149`），无查询端点 | 审核事件、审核详情 |
| 平台运营统计 | 无平台 dashboard / 聚合 API；`GET /workbench/summary`（`workbench.py:86`）仅统计**当前企业**数据 | 企业工作台首页 |
| 独立文件生命周期 | 通用上传会话与 canonical scan state 已实现（迁移 0031、`upload_sessions.py`、`upload_session`、`file_asset_version_scan_state`）；**版本替换仍缺**；文件中心/产品图片上传不再要求 `application_id` | 申请附件兼容投影、产品图片、文件中心 |

## 3. 页面与 API 覆盖矩阵

### 3.1 公共站点与身份

| 页面 ID | 页面 | 状态 | API / UI 证据 | 核心数据对象 | 说明 |
|---|---|---|---|---|---|
| PUB-01~04、06~07 | 官网与公共内容 | 仅 UI（静态） | `marketing-site/index.html`、`zh.html`；无 Next.js 公共站点路由 | 静态内容 | 静态页已存在；正式站点信息架构未验收 |
| PUB-05 | 联系/咨询入口 | 未实现 | `marketing-site/index.html:4` 仅 `mailto:contact@nomi.global`；无表单接收 API | 无 | 无提交、反垃圾、隐私告知与线索落库 |
| AUTH-01~02 | 登录与 OIDC 回调 | 已实现且有 API（配置阻塞） | `frontend/src/app/login/page.tsx`；BFF `frontend/src/app/api/auth/{login,callback,session,logout}/route.ts`；`GET /auth/me`（`routes.py:26`） | user_account、membership | 生产 OIDC issuer/audience/JWKS 未配置（`config.py:18-21`） |
| AUTH-03 | 当前企业选择 | 已实现且有 API | `GET /workbench/organizations`（`workbench.py:139`）；`components/workbench-shell.tsx:227` 企业下拉 | enterprise_membership | 只展示有效成员关系；角色随组织返回 |
| AUTH-04~05 | 无权限 / 退出 | 部分实现 | BFF logout（`login/page.tsx`、`components/workbench-shell.tsx:237`）；错误以页面 Alert 呈现 | session | 无独立 403 页面；依赖后端 403 与前端提示 |

### 3.2 企业入库门户

| 页面 ID | 页面 | 状态 | API / UI 证据 | 核心数据对象 | 说明 |
|---|---|---|---|---|---|
| ENR-01 | 申请总览 | 已实现且有 API | `supplier_applications.py:126/210/245`；`enroll/page.tsx:132` | supplier_application | 列表、创建、续填 |
| ENR-02~07 | 六步资料 | 已实现且有 API | `PUT /{id}/steps/{step_code}`（`supplier_applications.py:270`）；`enroll/page.tsx:407` | supplier_application_step | 页面按步骤保存；字段级校验仍需 E2E |
| ENR-08 | 附件管理 | 部分实现（配置阻塞） | `supplier_attachments.py:169/252/529/552`；上传/列表/下载 UI（`enroll/page.tsx:433`） | attachment、file_asset_version、scan job | 默认扫描器 `UnavailableMalwareScanner`（`storage/scanning.py:31`）；非 clean 不可下载 |
| ENR-09 | 提交确认 | 已实现且有 API | `POST /{id}/submit`（`supplier_applications.py:336`）；`enroll/page.tsx:463` | supplier_application_revision | 提交快照与状态迁移 |
| ENR-10 | 进度 / 修订历史 | 已实现且有 API | `GET /{id}`、`GET /{id}/revisions`（245/508）；`enroll/page.tsx:479` | application、revision、review event | 历史抽屉已接入 |
| ENR-11 | 补充资料处理 | 已实现且有 API | `supplement_required` 可编辑并再次提交（`enroll/page.tsx:493`）；状态机 `0003_003...sql:15` | application、revision | 前端复用向导；完整闭环待 E2E |

### 3.3 工厂工作台

| 页面 ID | 页面 | 状态 | API / UI 证据 | 核心数据对象 | 说明 |
|---|---|---|---|---|---|
| WB-01 | 工作台首页 | 已实现且有 API | `GET /workbench/summary`（`workbench.py:86`）；`workbench/page.tsx:39` | enterprise、product、factory、bookmark、conversation | 仅当前企业真实计数 |
| WB-02 | 企业/工厂/产品搜索 | 已实现且有 API | `GET /workbench/search`（`workbench.py:249`）；`workbench/search/page.tsx:45` | enterprise、factory、product、directory visibility | 搜索仅来自平台记录；分页/筛选已接入 |
| WB-03 | 搜索结果详情 | 部分实现 | 企业详情抽屉：`GET /workbench/partners/{id}`（`workbench.py:532`）+ `components/partner-detail-drawer.tsx` | enterprise、directory profile、cooperation | 企业详情可用；工厂/产品搜索行没有独立聚合详情 |
| WB-04 | 产品列表 | 已实现且有 API | `GET /workbench/products`（`workbench_products.py:225`）；`workbench/products/page.tsx:143` | product | — |
| WB-05 | 产品新建/编辑 | 已实现且有 API | `POST/PUT /workbench/products`（280/671）、`PUT /{id}/structure`（342）、`PUT /{id}/commercial-terms`（566）；`products/page.tsx:174/222` | product、category、models、variants、specifications、MOQ（MOQ-only，无价格/价格档位字段） | 分阶段保存；使用单调递增 `configuration_version` 防止覆盖，版本冲突返回 409（PR #6） |
| WB-06~07 | 产品详情、图片 | 已实现且有 API（配置阻塞：真实 scanner） | `GET /{id}`（507）；图片 202/253/367/417/458/508；`products/page.tsx:563`；`upload_sessions.py` 通用上传 | product model/variant/spec、product_image、file_asset、file_asset_version_scan_state | 图片 upload-intent/bind/list/delete/content 已接入；上传使用通用上传会话（无供应商申请），绑定/读取要求 canonical clean/available；未配置真实 scanner 时 fail-closed |
| WB-08~09 | 合作消息收件箱/详情 | 已实现且有 API | `GET /workbench/messages`（229）、`GET /{id}`（340）、`POST /{id}/read`（378）；`messages/page.tsx:64/79` | platform_conversation、platform_message | 收件箱/已发送、已读 |
| WB-10 | 发起合作请求 | 仅 API | `POST /workbench/messages`（150）、`POST /{id}/replies`（475）；前端无新建会话表单 | conversation、message | 页面只能回复/决策，不能新建会话 |
| WB-11~13 | 生产拼单 | 已实现且有 API | 列表/创建/详情/发布/取消（335/387/456/493/552/585）；`group-productions/page.tsx:155/302` | group_production、participant、order、progress | 状态值见 0013；浏览器 E2E 未跑 |
| WB-14~15 | 工厂档案 | 已实现且有 API | `GET/POST /workbench/factories`（168/227）、`GET /{id}`（307）；`factories/page.tsx:123/150` | factory_profile、facility、enterprise_factory_relation | — |
| WB-16 | 设备登记 | 已实现且有 API | `GET/POST /{id}/equipment`（352/377）、`PUT`（434）；`factories/page.tsx:212` | equipment | 不采集购买年份 |
| WB-17 | 产能申报 | 已实现且有 API | `GET/POST /{id}/capacity`（502/612）、`PUT`（529）；`factories/page.tsx:299` | factory_capacity_record | 企业自述，不推算 |
| WB-18 | 客户与合作伙伴列表 | 已实现且有 API | `GET /workbench/partners`（460）、`POST/DELETE`（683/749）；`partners/page.tsx:50/81` | enterprise_partner_bookmark、enterprise_cooperation_relationship | 收藏 + 有效合作关系；不是 CRM/联系人管理 |
| WB-19 | 合作伙伴详情 | 已实现且有 API | `GET /workbench/partners/{id}`（532）；`components/partner-detail-drawer.tsx` | enterprise、directory profile、relationship | 按披露字段返回；联系人字段未暴露 |
| WB-20~21 | 资料与文件中心 | 部分实现（配置阻塞：真实 scanner） | `workbench_files.py:319/359/397/514/627/680/720`；`upload_sessions.py`；`files/page.tsx:98/174/206/245/349` | file_asset、version、scan_state、relation、upload_session | 通用上传/关系/披露/下载/版本列表已接入；上传不再依赖供应商申请（仍兼容显式 application_id）；无版本替换 API；未配置真实 scanner 时不可下载 |
| WB-22~24 | 组织成员、邀请、角色 | 已实现且有 API | `workbench_members.py:118/154/291/352/376/417/459`；`members/page.tsx:68/99/117`；`workbench-shell.tsx:68/81` | enterprise_membership、user_account | 站内邀请；pending 邀请可在工作台外壳接受/拒绝 |
| WB-25 | 企业/工厂上下文切换 | 部分实现 | `GET /workbench/organizations`（139）+ 外壳企业下拉；工厂上下文由各页面局部选择 | enterprise_membership、factory_profile | 企业切换已实现；无全局工厂上下文切换 |

### 3.4 平台运营后台

| 页面 ID | 页面 | 状态 | API / UI 证据 | 核心数据对象 | 说明 |
|---|---|---|---|---|---|
| ADM-01 | 平台运营首页 | 未实现 | 无平台聚合 dashboard API；前端只有 `platform/review` | application/review | 不能显示虚构 KPI |
| ADM-02 | 审核队列 | 已实现且有 API | `GET /platform/supplier-applications`（148）；`platform/review/page.tsx:80` | supplier_application | 页面已接入 |
| ADM-03 | 审核详情 | 已实现且有 API | `GET /{id}`（172）；`review/page.tsx:107` | application、revision、review event | — |
| ADM-04 | 审核附件 | 已实现且有 API（配置阻塞） | `GET /{id}/attachments`（64）、下载（119）；`review/page.tsx:108/203` | attachment、scan status | 扫描器未配置时不可下载 |
| ADM-05~08 | 开始审核/补充/通过/拒绝 | 已实现且有 API | `POST /{id}/{action}`（213/233/254/274）；`review/page.tsx:130` | application status、review event、audit event | 审核动作写审计 |
| ADM-09~12 | 平台供应商/企业/工厂/产品目录管理 | 未实现 | 无平台目录 CRUD/检索路由；`supplier_admission` 表存在但代码未引用 | enterprise、factory、product、supplier_admission | 审核通过只改 application 状态，不写 admission，也不形成平台目录 |
| ADM-13 | 平台角色与权限 | 仅 API | `platform_access.py:34/65/185` | platform_role_assignment | 无前端页面 |
| ADM-14 | 平台操作审计 | 部分实现 | 写入点：`platform_access.py:158/236` 等；无 `GET` 审计检索路由 | platform_audit_event | 写入 ≠ 可检索；无页面 |
| ADM-15 | 平台账号与运营者 | 未实现 | 仅有 `GET /auth/me` 与授权查询；无平台账号管理 API/页面 | user_account、platform_role_assignment | — |

## 4. 独立业务域盘点

| 业务域 | 状态 | 现有证据 | 与相邻功能的边界 | 最小可交付范围（不扩张首期） | 依赖 | 建议顺序 |
|---|---|---|---|---|---|---|
| 采购寻源与采购需求 | 未实现 | 无路由/表/页面；仅消息类型 `purchase_inquiry`、`sourcing_request`（`workbench_messages.py:14-20`） | 消息是沟通，不是需求记录；拼单是产能聚合，不是采购寻源 | 若产品确认启动：新增 `procurement_demand`（企业、品名/类目、数量单位、目标地区、截止时间、状态）+ 列表/详情 + 关联一条会话；不做报价、撮合、合同、支付 | 采购方工作台产品范围、权限模型、消息关联 | 最后（需独立产品范围，V1 未纳入） |
| 官网客户线索中心 / CRM | 未实现 | 官网仅 `mailto:`（`marketing-site/index.html:4`）；无 lead 表/路由/页面 | 线索是外部访客咨询；供应商档案是企业自主申报；合作伙伴收藏是站内关系 | 最小：联系方式提交 API（反垃圾、隐私告知、留存期限）+ 平台只读线索列表；不做销售漏斗、分配、邮件营销 | 隐私/合规、反垃圾、平台权限 | 5（先于采购寻源，但仍在 V1 之外） |
| 平台供应商目录管理 | 未实现 | 平台侧仅审核路由；`supplier_admission` 表未被代码引用；企业目录资料由企业自维护（`workbench.py:175/208`） | 审核通过 ≠ 入库；企业自报资料 ≠ 平台维护目录 | 最小：平台只读检索已通过申请的企业/工厂/产品摘要 + 状态筛选；不编辑企业自报数据，不新增核验结论 | ADM 权限、supplier_admission 语义定义 | 3 |
| 平台审计检索 | 部分实现（仅写入） | 写入见 §2.1；无查询端点 | 审核详情是业务事件视图，不等于审计检索 | 最小：`GET /platform/audit-events`，按 actor/action/resource/time 过滤 + 分页；只读、平台权限；不做导出 | 平台权限、索引/保留策略 | 1（风险最低，复用现有表） |
| 平台运营统计 | 未实现 | 无平台聚合 API；`/workbench/summary`（`workbench.py:86`）仅企业维度 | 企业工作台统计不能冒充平台运营 KPI | 最小：只读聚合（待审数量、按状态分布、平均审核时长），全部来自真实表；无虚构指标 | 平台权限、统计口径 | 2 |
| 文件中心与独立文件生命周期 | 部分实现 | `workbench_files.py` + `files/page.tsx` + `upload_sessions.py`；通用上传会话/canonical scan state 已实现（迁移 0031），对象存储适配器已实现（默认 local/可选 S3 兼容），版本替换仍缺 | 申请附件是入库材料；文件中心是通用资产；旧附件保留为兼容投影 | 最小：先把“独立上传会话 + canonical scan state + 版本替换”作为单一受控路径；Issue #7 已完成上传会话/canonical scan state 与产品图片/文件中心接入，版本替换仍未实施 | 真实环境部署验证（scanner worker/provider、S3 兼容对象存储） | 4（真实扫描/对象存储部署验证仍待完成） |

## 5. 业务对象边界

| 对象 | 表 / 路由 | 当前状态 | 明确不是什么 |
|---|---|---|---|
| 供求消息 / 合作消息 | `platform_conversation`、`platform_message`；`workbench_messages.py:150-475` | 已实现；四类 `cooperation_request`、`purchase_inquiry`、`sourcing_request`、`group_production_invitation`（`workbench_messages.py:14-20`） | 不是采购订单、不是需求单、不是 CRM 线索。接受会话只创建合作关系（`workbench_messages.py:413-474`；`0012_cooperation_relationships.py:20`） |
| 采购订单 | 无 NOMI 采购订单表/路由 | 未实现 | `group_production_order` 是拼单内单个参与方的订单（`0013_group_production.py:164`，状态 `pending_confirmation/confirmed/cancelled/completed`），不是通用采购订单 |
| 拼单参与意向 | `group_production_participant`（`0013_group_production.py:115`；状态 `pending/confirmed/rejected/withdrawn`） | 已实现 | 意向不是订单；确认参与后仍需单独创建订单（`workbench_group_productions.py:888`） |
| 客户线索 | 无表/路由 | 未实现 | 不是供应商申请、不是企业收藏、不是合作消息 |
| 企业供应商档案 | `supplier_application` + steps/revisions（`0003_003...sql:9-46`）、`enterprise_directory_profile`（`workbench.py:175/208`）、`enterprise`/`factory_profile`/`product` | 已实现（企业自报 + 审核状态） | `supplier_admission` 表存在但未被代码写入/读取，审核通过不会生成 admission；档案不是线索，也不是平台维护目录 |
| 文件资产 | `file_asset`（含 `owner_enterprise_id`）、`file_asset_version`、`file_asset_version_scan_state`、`file_asset_relation`（`0003_003...sql:119-137`）、`upload_session`（0031）、`supplier_application_attachment` 兼容投影 | 部分实现（Issue #7：通用上传与 canonical 状态已实现；版本替换未实现） | 文件存在不等于可下载；仅 canonical clean/available（或旧投影回退）可下载/绑定；旧申请附件路径保留 |

## 6. 未实现能力的最小可交付范围与顺序

| 顺序 | 能力 | 最小范围 | 前端 | 后端 / API | 数据依赖 | 明确不做 |
|---|---|---|---|---|---|---|
| 1 | 平台审计检索 | 只读列表 + 过滤 + 分页 | 平台审计页（表格/筛选） | `GET /platform/audit-events` + 权限码 | `platform_audit_event` | 导出、修改、删除 |
| 2 | 平台运营统计 | 真实计数与状态分布 | 平台首页卡片/表格 | 只读聚合端点 | application/review/audit | 虚构 KPI、预测 |
| 3 | 平台供应商目录（只读） | 已通过申请的企业/工厂/产品摘要 | 平台目录列表/详情 | 只读检索 + 平台权限 | application、enterprise、factory、product | 编辑企业自报数据、认证标签 |
| 4 | 独立文件生命周期 | 上传会话 + canonical scan state + 版本替换 | 文件中心上传/版本 UI | 迁移 0031 + `upload_sessions.py` + `nomi_*` 受控函数（通用上传/canonical/存储适配器已实现）；版本替换待实现 | file_asset/version、scan_state、scan job、scanner worker、对象存储 | 版本替换需另行设计；真实环境部署验证（scanner worker/对象存储 bucket）仍未完成 |
| 5 | 官网线索中心 | 提交 + 平台只读列表 | 官网表单 + 平台线索页 | 提交 API、线索查询 API | 新线索表、隐私/留存策略 | CRM 漏斗、营销自动化 |
| 6 | 采购寻源 | 需求记录 + 列表/详情 | 采购方工作台（另立范围） | 需求 CRUD + 消息关联 | 新需求表、采购方权限 | 报价、撮合、合同、支付 |

顺序理由：1–3 复用现有表和权限，风险最低；4 依赖 PR #8 与外部扫描/存储；5–6 需要新产品范围与合规确认，不应借当前供应商工作台实现。

## 7. 未验证项

| 项目 | 状态 | 证据 / 原因 |
|---|---|---|
| 真实浏览器 E2E | **NOT RUN** | 本轮为源码静态审计，未启动前端/后端，未执行 Playwright 或手工浏览器验收 |
| 生产 OIDC | **未配置** | `config.py:18-21` 的 issuer/audience/JWKS 为空；登录页对 `oidc_not_configured` 有提示（`login/page.tsx`） |
| 对象存储 | **适配器已实现可选组件，未在真实环境部署验证** | `storage/factory.py` 选择 `local`（默认，`storage/local.py`）或 S3 兼容私有后端（`storage/s3.py`，boto3，条件防覆盖+校验和）；API 上传/读取与 scanner worker 均走统一工厂；默认仍为本地私有目录，未连接真实 S3/MinIO |
| 扫描器与 worker | **已实现可选组件，未在真实环境部署验证** | `backend/app/storage/clamav.py`（ClamAV TCP zINSTREAM 适配器）与 `scanner_worker.py`（受控队列 + 签名回调 + 有界重试）已实现；fnOS compose 增加默认不启用的 `scanner` profile；API 默认仍 `UnavailableMalwareScanner`，未配置/启用时 fail-closed |
| 数据库迁移 / PG16 测试 | **本地隔离库已验证（非生产）** | V2.1 在隔离 PG16 测试库执行迁移 0031 upgrade/downgrade 与 `tests/test_upload_lifecycle.py`；未在真实部署执行迁移 |
| 平台后台权限实配 | **未验证** | 仅有 `require_platform_permission` 代码路径；未在真实身份环境验证 |
| 线索/采购/目录/审计检索/统计 | **未实现** | 见 §2.1、§4；不能按页面原型或相邻消息类型推断已实现 |
| 通用上传前端与 OIDC E2E | **部分验证 / OIDC 场景未跑** | 产品图片/文件中心页面已改用通用上传会话；mock E2E 脚本已更新；OIDC-bff 脚本已改 canonical 状态断言，但需真实 Logto/扫描环境运行 |

## 8. 权限映射原则

| 访问者 | 可访问页面/数据 | 必须执行的校验 |
|---|---|---|
| 未登录访客 | 官网、公开说明、登录入口 | 仅公开内容；公开站点不得展示未经披露的企业数据 |
| 企业 owner/admin/editor | 当前企业授权范围内的读写页面 | 有效 `enterprise_membership` + 对象租户归属 |
| 企业 viewer | 当前企业授权范围内只读页面 | 有效 membership；写操作拒绝 |
| 平台审核人员 | 其平台权限允许的审核队列、详情和审核动作 | `require_platform_permission` 对应权限码 |
| 平台权限管理员 | 平台角色授权管理 | `platform_access.manage` |
| 文件下载用户 | 授权范围内且扫描状态 clean 的文件 | 文件归属/授权 + immutable version + clean verdict；合作方仅最新版本（PR #6） |

前端隐藏按钮只改善体验，不构成安全边界。所有读写和下载都必须由后端校验。

## 9. 变更、关键差异与自检

### 9.1 文件变更

- `docs/product/PAGE_API_DATA_MATRIX_V1.md`：审计基线从旧 `main @ 57ae9a9` 更新为 PR #2 + PR #6 当前 HEAD；新增状态定义、独立业务域盘点、业务对象边界、最小可交付范围与未验证项。
- 未修改任何应用代码、数据库、迁移、workflow、compose 或 PR #8 设计文件。
- 未修改 `frontend/src/app/enroll/page.tsx` 的工作区改动（本任务不触碰该文件）。

### 9.2 相对 V1.0 的关键差异

| 项目 | V1.0 | V2.0（本次） |
|---|---|---|
| 审计基线 | `main @ 57ae9a9` | PR #2 `2e40d62` + PR #6 `569ea27` |
| 产品图片 | “写接口缺失” | 已实现 upload-intent/bind/list/patch/delete/content |
| 文件中心 | “缺通用 API”“上传待实现” | 上传/关系/披露/下载/版本列表已实现；上传仍绑定供应商申请 |
| 合作伙伴详情 | “无独立完整伙伴详情路由” | `GET /workbench/partners/{id}` + 前端抽屉已实现 |
| 企业搜索 | “尚未接入正式前端” | 搜索页已接入 |
| 拼单/成员 | “初版待 E2E” | 页面与写入流程已接入；E2E 仍未跑 |
| 平台后台 | 审核页面未接入前端 | `platform/review` 已接入队列/详情/审核动作 |
| 缺失域 | 分散在缺口清单 | 独立列出采购寻源、线索中心、平台目录、审计检索、运营统计、文件生命周期，并区分相邻功能 |
| 状态口径 | 已有/部分/缺失/配置阻塞 | 已实现且有 API / 仅 API / 仅 UI / 部分实现 / 未实现 + 配置阻塞标记 |

### 9.3 V2.1 增量（2026-12-16，Issue #7）

- 通用上传：新增 `/workbench/upload-sessions` 创建/上传/撤销端点，`upload_session` 绑定 enterprise/创建人/用途目标/过期/一次性 token 哈希/幂等语义，不再要求 `application_id`。
- canonical 扫描状态：新增 `file_asset_version_scan_state`，scan job 支持版本级（`attachment_id` 可空）；旧 `supplier_application_attachment` 保留兼容投影，旧申请附件上传/扫描/下载流程不变。
- 产品图片/文件中心：上传走通用会话，绑定/读取/共享校验改为 canonical clean/available（无 canonical 行时回退旧投影）；产品绑定继续校验 writer、企业归属、型号/规格、版本一致与 clean/available。
- 部署：fnOS compose 仍无 scanner worker，未配置/`unavailable` scanner 时 fail-closed，不创建 job、不伪造 clean；详见 `deployment/fnos/README.md` §8 与 `docs/product/ENTERPRISE_UPLOAD_LIFECYCLE_API_V1.md`。
- 未改企业入库 Q1–Q10、Owner 法律授权或成员政策；未改旧申请状态机；未运行真实数据库迁移、部署或触碰 NAS。

### 9.4 文档自检

| 检查项 | 结果 |
|---|---|
| 执行前重读 PR #2 / PR #6 / PR #8 HEAD | **PASS**（2e40d62 / 569ea27 / 52d1a2a，无漂移） |
| 每个页面/域有状态与代码或“未实现”证据 | **PASS** |
| UI 存在未等同业务闭环 | **PASS**（WB-10、ADM-13 标为仅 API；PUB 标为静态） |
| 合作消息/拼单未冒充采购订单或 CRM | **PASS**（§5） |
| 工商/企查查数据未冒充工厂核验 | **PASS**（本文不涉及外部工商数据） |
| 六个指定业务域独立列出 | **PASS**（§4） |
| 未实现能力有最小范围、依赖与顺序 | **PASS**（§6） |
| PR #8 保持 Draft/BLOCKED | **PASS**（未修改、未实施） |
| 未改应用代码/数据库/迁移，未合并/部署 | **PASS** |
| 浏览器 E2E / OIDC / 对象存储 / scanner worker 未验证已声明 | **PASS**（§7） |
