# CLAUDE-PRODUCT-GAP-001 — 九大工作台模块产品覆盖独立静态审计报告

- 任务：Issue #7 comment `7611981512`（COORD-018）
- 审计人：Claude（替补 Codex；不代表 Codex 已完成）
- 审计时间：2026-12-11T06:24Z（基线复核）— 2026-12-11T06:30Z（报告）
- 性质：只读静态审计；未启动应用、未连接任何数据库、未修改代码/配置/secret
- 交付位置：Issue #7；最终接受/退回由 ChatGPT 总协调独立复核

## 0. 基线与证据等级

### 0.1 开工前后基线复核（无漂移）

| 对象 | 任务给定 SHA | 本次复核 SHA（06:24Z） | 状态 |
| --- | --- | --- | --- |
| PR #2 `design/page-inventory-v1` | `4610327fa8f9c47b57696e0370f18be96603bfa2` | `4610327fa8f9c47b57696e0370f18be96603bfa2` | 一致；Draft；OPEN |
| PR #6 `fix/nomi-core-acceptance-v1` | `71a1342ac4e037726832fcb3749ec7626006d340` | `71a1342ac4e037726832fcb3749ec7626006d340` | 一致；OPEN（非 Draft） |

补充事实：

- `git merge-base 4610327 71a1342` = `a58d424`。
- PR #2 相对 `a58d424` 的唯一独有提交 `4610327` 是 **docs-only**（+205 行，供应商准入设计文档）；PR #6 在 `a58d424` 之上有 29 个验收提交。
- 因此产品代码以 **PR #6 `71a1342`** 为最新基线审计；PR #2 代码面等同 `a58d424`，仅在少数后续修复上落后（见 §3.8、§3.2）。
- 两者均未合入 `main`；审计时 `main` 未包含这些工作台实现，也未发生部署。

### 0.2 证据等级（全文统一标记）

- **[S]** 静态代码：在固定 SHA 上读取源码/迁移/CI 配置得到的结论。
- **[T]** 测试定义：仓库内存在测试文件与用例，但仅证明“测试存在”。
- **[E]** CI 实际执行：从 GitHub Actions 日志读取到的真实运行结果（后端 `pytest`、前端 lint/typecheck/unit/build）。
- **[R]** 本次审计的运行时复现：**本任务未执行**（未启动服务、未连库、未跑浏览器）。

> 本报告不把 **[T]** 当作 **[E]**，也不把任何历史 CI 通过当作本次运行验证。所有状态均为静态覆盖判断，**没有 AC 被标记为 VERIFIED**。

## 1. 结论摘要

- 9 个模块均有真实前端页面、真实后端 API 与持久化表，未发现 mock/静态占位数据。
- 9/9 页面均通过 `apiFetch` 调用后端；对 9 个页面目录执行 `mock` / `Math.random` / `fixture` 检索均为 0 命中。
- 完整可用（IMPLEMENTED）：**首页、生产拼单、客户与合作伙伴、组织管理**。
- 部分可用（PARTIAL）：**企业搜索、产品中心、合作消息、工厂档案、资料与文件**。
- 未发现 P0（认证绕过、跨租户数据泄露、数据库破坏）级静态缺陷。
- 关键产品断点集中在两处 P1：
  1. **企业无法从产品界面开启“平台可见”目录**（`enterprise_directory_profile` 只有 API，无前端入口），导致搜索、伙伴发现、合作消息的“被找到/被联系”链路对真实租户不可用。
  2. **文件与产品图片上传仍强制绑定供应商入库申请 `application_id`**，没有独立企业文件中心；产品页自身明示“独立企业文件上传仍在后续开发计划中”。
- `/workbench` 未认证返回 HTTP 200 属于 **Next.js 静态外壳 + 客户端守卫**的预期行为，静态 HTML 不含账号/企业数据，数据 API 均 401/403；判 **P3 加固项**，不是 P1/P2 泄露。
- 测试面：后端 CI 实际执行通过（PR #2 120 passed；PR #6 127 passed），前端 CI 实际执行 8 个单测通过并完成构建；**没有浏览器/E2E 测试**，7/9 个工作台页面没有任何前端测试。

## 2. 模块覆盖矩阵

状态口径：IMPLEMENTED = 该模块主链路在代码上闭环；PARTIAL = 主链路存在明确断点；MISSING = 无实现。所有状态为静态判断。

| # | 模块 | 前端路由/文件（PR #6） | 后端 API（PR #6） | 主要数据表 | 权限/租户边界 | 测试证据 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 工作台首页 | `/workbench` · `app/workbench/page.tsx` | `GET /workbench/summary` | `enterprise`、`enterprise_membership`、各模块计数 | `_membership_role` 校验 active membership | 无该端点直接测试 [T]缺口 | IMPLEMENTED |
| 2 | 企业搜索 | `/workbench/search` · `search/page.tsx` | `GET /workbench/search`；`POST/DELETE /workbench/partners` | `enterprise`、`enterprise_directory_profile`、`enterprise_business_type`、`factory_profile`、`product` | `_membership_role` + `visibility_scope='platform'` + `searchable_fields` 字段级披露 | `test_factory_workbench_search.py` [T][E] | PARTIAL（无目录开关 UI） |
| 3 | 产品中心 | `/workbench/products` · `products/page.tsx` | `GET/POST /workbench/products`；`GET/PUT /{id}`；`product-configuration`、`product-media` 子路由 | `product`、模型/规格/MOQ、`product_price_tier`、`product_image`、`file_asset*` | `_require_writer`；图片上传需 `application_id` 且申请属于本企业 | `test_workbench_products.py`、`test_workbench_product_media.py`、`test_workbench_product_configuration.py` [T][E] | PARTIAL |
| 4 | 合作消息 | `/workbench/messages` · `messages/page.tsx` | `GET /workbench/messages`、`GET /{id}`、`POST /{id}/read`、`POST /{id}/replies`、`POST /{id}/decision`；创建会话 API 存在但无 UI 调用 | `platform_conversation`、`platform_message` | 收发双方按 membership 过滤；`_require_writer`；创建要求对方 `platform` 可见 | `test_workbench_messages.py`（1 个用例）[T][E] | PARTIAL（无发起入口） |
| 5 | 生产拼单 | `/workbench/group-productions` · `group-productions/page.tsx` | 列表/创建/编辑/发布/取消/参与/确认/拒绝/退出/订单/进度/完结 | `group_production`、`_participant`、`_order`、`_progress` | `_require_writer` + 发起企业专属决策；目标数量溢出 409 | `test_workbench_group_productions_api.py` 等 [T][E] | IMPLEMENTED（含 P2 字段暴露） |
| 6 | 工厂档案 | `/workbench/factories` · `factories/page.tsx` | `GET/POST /workbench/factories`；`GET /{id}`；设备与产能子路由 | `enterprise_factory_relation`、`factory_profile`、`factory_profile_facility`、设备、产能 | `_require_writer`；关系 active 校验 | `test_workbench_factories.py` [T][E] | PARTIAL（无档案编辑/归档） |
| 7 | 客户与合作伙伴 | `/workbench/partners` · `partners/page.tsx` | `GET /workbench/partners`、`GET /{target}`、`POST /partners`、`DELETE /partners/{target}` | `partner_bookmark` + 目录披露表 | `_membership_role`；对方撤出 platform 后详情收紧 | `test_factory_workbench_search.py` 伙伴段 [T][E] | IMPLEMENTED |
| 8 | 资料与文件 | `/workbench/files` · `files/page.tsx` | `GET /workbench/files`、`GET /{id}`、`POST /upload-intents`、关系增删、`PATCH /{id}/visibility`、`GET /{id}/content` | `file_asset`、`file_asset_version`、`file_asset_relation`、申请附件、合作/工厂关系 | 直接所有者 + PR #6 `shared` 共享读者三重关系校验 | `test_workbench_files_shared_factory.py`、`test_workbench_files_shared_versions.py`、`test_file_streaming.py` [T][E] | PARTIAL（上传仍绑申请；无新版本） |
| 9 | 组织管理 | `/workbench/members` · `members/page.tsx`；邀请横幅在 `components/workbench-shell.tsx` | 成员列表、邀请、撤销、邀请收件箱、接受/拒绝、角色 PATCH | `user_account`、`enterprise_membership`、`membership_role`、membership 事件 | account ≠ membership ≠ role；owner 保护；仅 owner/admin 可管理 | `test_workbench_members.py`、`test_membership_lifecycle_constraints.py` [T][E] | IMPLEMENTED |

## 3. 逐模块审计

### 3.1 工作台首页

**需求/用户目标**：登录后总览本企业工作台入口与待办计数。

- 前端：[S] `frontend/src/app/workbench/page.tsx`，`apiFetch` 2 处；页面在 `components/workbench-shell.tsx` 的企业选择与角色上下文内渲染。
- API：[S] `backend/app/api/workbench.py:86` `GET /workbench/summary`。
- 数据：[S] 聚合当前企业的成员、产品、消息、文件、拼单等计数（按 `enterprise_id` 过滤）。
- 权限：[S] `backend/app/api/workbench.py:45` `_membership_role` 查询 `enterprise_membership` 的 `membership_status='active'`，无 membership 返回 403。
- 状态：加载态与错误 Alert 存在 [S]；空态由卡片/表格默认展示。
- 测试：[T] 未见直接调用 `/workbench/summary` 的测试文件；[E] 后端 CI 全量通过不构成该端点断言。
- 判断：**IMPLEMENTED**；测试缺口为 P3。

### 3.2 企业搜索

**需求/用户目标**：按名称/地区/业务类型/产品搜索平台内已披露企业，并收藏合作伙伴。

- 前端：[S] `frontend/src/app/workbench/search/page.tsx`；至少两字符校验（L37）、搜索调用（L45）、收藏（L65）、披露提示（L91）、分页（L120–122）。
- API：[S] `backend/app/api/workbench.py:249` `GET /workbench/search`，参数 `limit 1–50`、`offset 0–10000`。
- 披露：[S] `workbench.py:267–360` 先构造 `visible_enterprises`：仅本企业或 `d.visibility_scope='platform'` 且 `searchable_fields` 含四类字段之一；名称/地区/业务类型逐字段用 `?` 判断后才返回，未勾选 `name` 时 `name` 返回 NULL。这是服务端字段级披露，不是前端隐藏。
- 数据：[S] `enterprise`、`enterprise_directory_profile`、`enterprise_business_type`、`factory_profile`、`product`。
- 权限：[S] 入口 `_membership_role`；搜索主体限定当前 `enterprise_id`。
- 测试：[T] `backend/tests/test_factory_workbench_search.py:11` `test_factory_workbench_search_is_internal_and_opt_in`，覆盖 private 默认、PUT 切换 platform、撤出后伙伴详情收紧（L598–615、L643–694）、search 多次调用（L504–586）。
- **关键断点（P1）**：[S] 全前端 `grep "directory-profile"` **0 命中**；目录配置只有后端 `GET/PUT /workbench/directory-profile`（`workbench.py:175/208`）。企业无法从产品界面把自己设为 `platform` 可见或勾选披露字段。结果：真实租户只能保持 private，搜索只能搜到自己，合作方也找不到它。
- 判断：**PARTIAL**。搜索/披露逻辑本身正确；缺的是“被搜索”的产品入口。

### 3.3 产品中心

**需求/用户目标**：维护本企业产品、型号/规格、MOQ、价格阶梯与产品图片。

- 前端：[S] `products/page.tsx`，`apiFetch` 14 处；价格阶梯含 `visibility_scope` 选择（L61、L899），详情展示（L801）。
- API：[S] `backend/app/api/workbench_products.py:225/280/507/671`（列表/创建/详情/更新）；配置版本化在 `workbench_product_configuration.py`；图片在 `workbench_product_media.py:202/253/367/417/458/508`。
- 数据：[S] `product`、模型/规格/MOQ、`product_price_tier`、`product_image`、`file_asset*`。
- 权限：[S] 所有写操作 `_require_writer`；产品图片上传意图要求 `supplier_application` 属于当前企业（`workbench_product_media.py:216`）。
- 测试：[T] `test_workbench_products.py`（型号/规格/MOQ/私有价格阶梯）、`test_workbench_product_media.py`、`test_workbench_product_configuration.py`；[E] PR #6 后端 127 passed。
- 缺口：
  - **P1**：产品图片上传复用供应商申请附件通道，必须先有草稿/待补充申请；页面明示“独立企业文件上传仍在后续开发计划中”（`products/page.tsx:919`）。非申请企业无法上传产品图。
  - **P2**：`price_tier.visibility_scope`（`private` / `platform` / `selected_partners`）在 UI 可编辑、数据库可存，但 `grep price_tier backend/app/api/workbench.py` 为 0，搜索与伙伴详情均未读取/执行该范围。该字段目前是“只写不生效”的披露声明。
- 判断：**PARTIAL**。

### 3.4 合作消息

**需求/用户目标**：企业间平台内合作请求、回复与接受/拒绝，不是外部 IM。

- 前端：[S] `messages/page.tsx`：列表（L64）、详情+已读（L79–82）、回复（L102）、决策（L123）。**没有创建会话的表单/按钮**；`grep` 全前端对 `workbench/messages` 的写调用只有 read/replies/decision。
- API：[S] `backend/app/api/workbench_messages.py:150` 创建、`:229` 列表、`:340` 详情、`:378` 已读、`:413` 决策、`:475` 回复。
- 数据：[S] `platform_conversation`、`platform_message`；`workbench_messages.py:181/205/492` 是唯一插入点，未发现外部 IM SDK/Webhook。
- 权限：[S] 列表按收发企业 membership 过滤（inbox/outbox）；写操作 `_require_writer`；创建会话要求对方 `enterprise_directory_profile.visibility_scope='platform'` 且企业 active（`workbench_messages.py:166–181`）。
- 测试：[T] `test_workbench_messages.py:11` `test_platform_cooperation_inbox_is_real_and_tenant_scoped`；[E] CI 通过。
- 缺口：
  - **P2**：创建会话 API 存在，但产品 UI 无发起入口；搜索页与伙伴页也没有“发起合作/联系”动作（`search/page.tsx` 只有收藏；`partners/page.tsx` 只有备注/取消收藏）。真实用户无法从界面开启第一封合作消息；收件箱只能被动等待外部 API 调用。
  - 该缺口叠加 §3.2 的 P1（对方必须 platform 可见），使模块 4 在真实租户下基本为空。
- 判断：**PARTIAL**。消息模型与租户隔离真实，不是假集成。

### 3.5 生产拼单

**需求/用户目标**：发起拼单、企业参与、数量汇总、目标达成后确认/生产/完结，可追踪。

- 前端：[S] `group-productions/page.tsx`，`apiFetch` 15 处；状态与可见范围展示（L33、L314、L454）。
- API：[S] `workbench_group_productions.py`：列表 335、创建 387、详情 456、编辑 493、发布 552、取消 585、参与 618、确认/拒绝/退出 797/810/823、参与者 863、订单 888/987/1032/1077/1200、整体确认 1162、开工 1174、完结 1186、进度 1231/1295。
- 状态机：[S] `draft → open → target_reached → confirmed → in_production → completed / cancelled`，迁移由端点约束。
- 数量边界：[S] 确认参与时在 `FOR UPDATE` 锁内汇总 `confirmed` 数量，`confirmed_total + requested > target_quantity` 返回 409（`workbench_group_productions.py:741–756`）；达到目标自动 `target_reached`。
- 权限：[S] 参与者 `_require_writer`；接受/拒绝、发布、取消、完结按发起企业 membership 校验；非 platform 可见的拼单对非参与方 404（L618–668）。
- 测试：[T] `test_workbench_group_productions_api.py:11` 端到端生命周期；`test_group_order_integrity_constraints.py`；[E] CI 通过。
- 缺口：
  - **P2 信息暴露**：[S] `_get_visible_group` 与列表查询对 platform 可见读者返回 `gp.notes` 与 `gp.created_by_account_id`（L195–196、L351）。内部备注与创建人账号 ID 会暴露给同平台其他企业。修复：对非发起方/非参与方置 NULL 或移除字段。
  - [S] 未发现与工厂产能表的预留/占用联动；数量边界有，产能边界未闭环（若产品要求“产能”则需补）。
- 判断：**IMPLEMENTED**（主链路闭环），带 P2 隐私修复项。

### 3.6 工厂档案

**需求/用户目标**：维护企业工厂档案、设施、设备与产能。

- 前端：[S] `factories/page.tsx`，`apiFetch` 10 处；新建工厂 POST（L151），设备 PUT/POST（L213），产能 PUT/POST（L300）。
- API：[S] `workbench_factories.py:168` 列表、`:227` 创建、`:307` 详情、`:352/377/434` 设备、`:502/529/612` 产能。**没有** `PUT/PATCH /factories/{id}`、归档或删除端点。
- 权限：[S] `_require_writer`；工厂关系 active 校验。
- 测试：[T] `test_workbench_factories.py`、`test_factory_asset_identity_constraints.py`；[E] CI 通过。
- 缺口：
  - **P2**：工厂档案本身创建后无法编辑/归档；只能改设备与产能。名称、地址、类型等信息录错只能走库或新建。
- 判断：**PARTIAL**。

### 3.7 客户与合作伙伴

**需求/用户目标**：收藏/备注合作伙伴，查看对方在披露范围内的资料。

- 前端：[S] `partners/page.tsx`，`apiFetch` 5 处；备注保存（L93）、取消收藏（L106）、分页（L140）、详情抽屉（L147）。
- API：[S] `workbench.py:460` 列表、`:532` 详情、`:683` 收藏、`:749` 取消。
- 披露：[S] 详情复用目录披露边界；对方切回 private 后详情收紧（测试 L643–694）。
- 权限：[S] `_membership_role`；收藏目标不能是自身（创建端点校验）。
- 测试：[T] `test_factory_workbench_search.py` 伙伴段；[E] CI 通过。
- 判断：**IMPLEMENTED**（依赖目录披露，见 §3.2 的产品入口缺口）。

### 3.8 资料与文件

**需求/用户目标**：企业文件中心：上传、版本、可见性、关联、下载；与合作工厂共享。

- 前端：[S] `files/page.tsx`，`apiFetch` 11 处；上传意图要求 `application_id`（L159、L178、L301）；关系新增/删除（L207、L230）；可见性 PATCH（L246）。
- API：[S] `workbench_files.py:319` 上传意图、`:359` 列表、`:397` 详情、`:514` 关系、`:627` 删除关系、`:680` 可见性、`:720` 下载。
- 上传耦合：[S] `FileUploadIntentCreate.application_id: UUID`（L27）；插入前校验 `supplier_application` 属于当前企业且状态可用（L330–346）。**没有独立企业文件上传路径。**
- 共享校验（PR #6 新增）：[S] `DIRECT_FILE_OWNER_SQL`（L67–84）与 `SHARED_FILE_READER_SQL`（L91–120）要求：`fa.visibility='shared'` + 读者与文件关联工厂有 active relation + 文件所有者与同一工厂有 active relation + 双方企业存在 active cooperation。所有者写操作使用 `include_shared=False`，避免共享读者篡改。
- 数据：[S] `file_asset`、`file_asset_version`、`file_asset_relation`、`supplier_application_attachment`。
- 测试：[T] `test_workbench_files_shared_factory.py:14`（共享可读不可改）、`test_workbench_files_shared_versions.py`、`test_file_streaming.py`、`test_file_visibility_migration_precheck.py`；[E] CI 通过。
- 缺口：
  - **P1**：上传仍强制 `application_id`，文件中心实际是“供应商申请附件管理器”，不是独立企业资料库；PR #8 正在做解耦设计但未实现。非申请企业无法使用模块 8 的上传主链路。
  - **P2**：[S] 只有 `supplier_attachments.py:429` 插入 `file_asset_version`，没有“上传新版本”API；文件只有单一版本生命周期。
  - PR #2 基线尚无 `shared` 可见性与共享读者 SQL；本项以 PR #6 为准。
- 判断：**PARTIAL**。

### 3.9 组织管理

**需求/用户目标**：企业成员、邀请、角色与加入状态管理；被邀请人能接受/拒绝。

- 前端：[S] `members/page.tsx`，`apiFetch` 6 处；邀请（L69）、角色 PATCH（L101）、撤销（L119）、owner 保护提示（L180）、邀请说明（L232）。被邀请人入口在 [S] `components/workbench-shell.tsx:68/81` 的待处理邀请横幅，接受/拒绝调用 `workbench/member-invitations/{id}/{action}`。
- API：[S] `workbench_members.py:118` 成员、`:154` 邀请、`:291` 撤销、`:352` 邀请收件箱、`:376/417` 接受/拒绝、`:459` 角色 PATCH。
- 身份模型：[S] `user_account`（OIDC sub）↔ `enterprise_membership`（active/pending 等）↔ `membership_role`（owner/admin/editor/viewer）；工作台 API 以 account + enterprise 求 membership，不把 account id 当企业身份。
- 权限：[S] 仅 owner/admin 可邀请/改角色；owner 保护由测试覆盖。
- 测试：[T] `test_workbench_members.py`（路由注册、schema、邀请接受与 owner 保护）、`test_membership_lifecycle_constraints.py`、`test_message_identity_constraints.py`；[E] CI 通过。
- 缺口：无移除成员端点；邀请依赖对方已注册并验证邮箱（页面已明示，不是缺陷）。
- 判断：**IMPLEMENTED**。

## 4. 跨模块问题回答

1. **真实 API 与持久化？** 是。9/9 页面使用 `apiFetch`（2–15 处/页）；`mock`/`Math.random`/`fixture` 全目录 0 命中；后端全部为 SQLAlchemy `text()` SQL 访问 PG 表。
2. **入口/路由/API 完整可达？** 路由与导航完整（9 个 `/workbench/*` + 根 `/workbench`）；API 均已注册。两个例外：目录披露配置无 UI（§3.2），会话创建无 UI（§3.4）。
3. **空/错/加载/成功态？** 加载态与错误 Alert 在 9 个页面均存在 [S]；写操作成功反馈多数用 `message.success`；`messages` 无 toast 但会重新拉取详情；空态主要依赖 Ant Design Table 默认“暂无数据”，未定制文案。无 UI 级状态测试。
4. **写操作服务端权限/租户隔离？** 是。每个工作台路由入口先 `_membership_role`/`_require_writer`，`enterprise_id` 来自请求但必须匹配 active membership；测试覆盖跨租户拒绝。未发现仅前端隐藏的写权限。
5. **搜索披露是否遵守自主边界？** 是，且是服务端字段级：`visibility_scope='platform'` 且仅返回 `searchable_fields` 勾选字段；未勾选 `name` 时名称 NULL。**但企业没有产品入口去设置这些字段（P1）**。
6. **合作消息是否真实平台内消息？** 是。落 `platform_conversation`/`platform_message`，按企业 membership 收发隔离，未发现外部 IM SDK/Webhook/假集成。缺的是发起 UI（P2）。
7. **生产拼单状态/参与方/数量边界/可追踪？** 是。完整状态机、参与者/订单/进度表、目标数量溢出 409、状态变更带审计字段。缺口：platform 读者可见内部 `notes` 与 `created_by_account_id`（P2）；未与工厂产能预留联动。
8. **文件 visibility/owner/membership/relation 校验？** PR #6 已落实：直接所有者 SQL + 共享读者四条件（shared + 双向工厂 active relation + active cooperation）；所有者变更排除共享读者；下载校验 clean/available。缺口是上传仍绑申请（P1）与无新版本 API（P2）。
9. **account / membership / role 是否区分？** 是。`user_account` 是登录主体，`enterprise_membership` 是加入关系，`membership_role` 是权限；API 以 membership 求 role，邀请/接受/撤销有独立生命周期与测试。

## 5. 专项：未认证 `/workbench` 返回 HTTP 200

### 5.1 证据

1. **构建产物是静态外壳**：[E] PR #6 Frontend CI run `48705483636`（SHA `71a1342`）日志：
   ```
   Route (app)
   ┌ ○ /
   ├ ○ /workbench
   ├ ○ /workbench/factories
   ├ ○ /workbench/files
   ├ ○ /workbench/group-productions
   ├ ○ /workbench/members
   ├ ○ /workbench/messages
   ├ ○ /workbench/partners
   ├ ○ /workbench/products
   └ ○ /workbench/search
   ```
   `○` 表示静态预渲染；HTML 是客户端应用外壳，不是每请求服务端取数。
2. **客户端守卫**：[S] `frontend/src/components/workbench-shell.tsx:164` `if (!loading && !account) router.replace("/login")`；L176–177 在 `loading || !account` 时只渲染 `<Spin>`。
3. **无服务端中间件**：[S] `frontend/src/middleware.ts`、`frontend/middleware.ts` 均不存在；`grep middleware frontend/src` 0 命中。因此服务端不会在返回 HTML 前 302。
4. **数据 API 强制认证**：[S] `frontend/src/app/api/backend/[...path]/route.ts:10–11` 缺少 `nomi_id_token` cookie 时直接 401 `{"detail":"Authentication required"}`，不会转发后端。`app/api/auth/session/route.ts:7–8` 无 token 返回 `{authenticated:false, account:null}`。
5. **后端二次认证**：[S] 所有工作台路由依赖 `get_current_account`（bearer identity）与 `_membership_role`；无 token 401，无 membership 403。
6. **静态 HTML 内容**：外壳只含导航/加载态/公开产品名称，不含用户、企业、成员、消息、文件数据；数据要等客户端拿到 token 后经代理请求。[S] 未发现服务端组件在构建时注入租户数据（页面均依赖客户端 `apiFetch`）。

### 5.2 判断

- **不是数据泄露，也不是认证绕过**。HTTP 200 是 Next.js 静态路由的正常行为；受保护数据在 API 层被 401/403 拦截。
- 定级 **P3（加固/体验）**，不是 P1/P2。
- 最小加固（可选）：增加 `middleware.ts` 在缺少 `nomi_id_token` 时对 `/workbench/:path*` 返回 307 到 `/login`，减少未认证用户看到加载壳的时间；这属于纵深防御，不改变数据安全结论。注意：middleware 只应做跳转，不能替代 API 鉴权。

## 6. 测试证据与“实际运行”边界

### 6.1 已实际执行（CI 日志读取）

| 运行 | 对象 | 结果 |
| --- | --- | --- |
| Backend CI `48700709502` | PR #2 `4610327` | `pytest -q` → **120 passed**，1 warning |
| Backend CI `48705483758` | PR #6 `71a1342` | `pytest -q` → **127 passed** |
| Frontend CI `48705483636` | PR #6 `71a1342` | 单测 **tests 8 / pass 8 / fail 0**；`✓ Compiled successfully`；lint/typecheck/build 均 success |

### 6.2 仅存在测试定义或完全缺失

- 后端：首页 `summary` 无直接断言；目录配置测试存在但只覆盖 API，不覆盖“产品入口”。
- 前端：仅 `frontend/tests/product-conflict.test.mts`、`product-detail-tracker.test.mts` 两个文件；7/9 工作台页面（含搜索、消息、拼单、工厂、伙伴、文件、成员）无前端测试。
- **没有浏览器/E2E/可访问性测试**；没有真实 OIDC 登录后的端到端验证。
- 本次审计 **未运行应用、未连接数据库、未执行迁移**；[R] 为空。

### 6.3 结论边界

CI 通过证明“这些测试在 CI 环境执行并通过”，不证明：
- 页面在真实浏览器中的视觉/交互正确；
- 真实 OIDC 会话下 cookies 与代理链路可用；
- 真实租户数据下的披露组合全部正确；
- 任何产品验收标准已通过。

## 7. 缺口登记（P0–P3）

| ID | 级别 | 缺口 | 证据（PR #6） | 影响 | 最小修复 | 前置依赖 |
| --- | --- | --- | --- | --- | --- | --- |
| — | P0 | 无 | 未发现认证绕过/跨租户读写/破坏性缺陷 | — | — | — |
| G1 | P1 | 企业目录披露无前端配置入口 | 全前端 `directory-profile` 0 命中；仅 `workbench.py:175/208` | 企业无法 opt-in platform；搜索/伙伴/消息链路对真实租户不可用 | 增加“企业资料/披露设置”页，调用现有 GET/PUT，含 visibility 与四类字段勾选、预览 | 无后端改动；需产品确认入口位置（工作台设置/组织管理） |
| G2 | P1 | 文件与产品图片上传强制 `application_id` | `workbench_files.py:27`；`workbench_product_media.py:28/216`；`products/page.tsx:919` | 非供应商申请企业无法上传产品图/企业文件；模块 8 名不副实 | 按 PR #8 设计解耦上传：企业级上传意图 + 文件归属/扫描/配额；产品图片改用企业文件 | PR #8 设计落地；存储/扫描/配额策略 |
| G3 | P2 | 合作消息无发起 UI | `messages/page.tsx` 仅 list/detail/read/reply/decision；创建 API `workbench_messages.py:150` | 用户无法从界面发起合作；收件箱被动为空 | 搜索/伙伴详情加“发起合作消息”表单，调用 POST；校验对方 platform 可见 | G1（对方须可见） |
| G4 | P2 | 价格阶梯 `visibility_scope` 只写不读 | `products/page.tsx:899` 可编辑；`workbench.py` 无 `price_tier` 读取 | UI 声称“平台目录可见/指定伙伴”，实际无任何披露效果 | 在搜索/伙伴详情按 scope 过滤价格，或删除该字段避免误导 | 产品确认价格披露规则 |
| G5 | P2 | 拼单内部备注/创建人暴露给 platform 读者 | `workbench_group_productions.py:195–196、351` | 同平台其他企业可读内部 `notes` 与账号 ID | 非发起方/非参与方将 `notes`、`created_by_account_id` 置 NULL 或不返回 | 无 |
| G6 | P2 | 无文件新版本 API | 仅 `supplier_attachments.py:429` 插入 version | 文件无法迭代版本，只能新建资产 | 增加 `POST /files/{id}/versions`，复用扫描/可用性状态机 | G2 或现有申请通道 |
| G7 | P2 | 工厂档案不可编辑/归档 | `workbench_factories.py` 无 PUT/PATCH/DELETE `/{id}` | 录入错误无法修正；工厂无法停用 | 增加档案更新与 `profile_status` 归档端点 + UI | 产品确认归档语义 |
| G8 | P3 | `/workbench` 静态 200、无 middleware | §5 证据 | 未认证用户短暂看到加载壳；无数据影响 | 可选 middleware 307 跳转 | 无 |
| G9 | P3 | 前端测试覆盖低、无 E2E | 仅 2 个前端测试文件 | UI 回归无保护 | 至少为搜索/消息/拼单/文件加组件或 E2E 冒烟 | 测试基础设施/浏览器环境 |
| G10 | P3 | `summary` 端点无直接测试 | 后端测试未命中 `/workbench/summary` | 首页聚合回归无断言 | 增加租户隔离 + 计数断言 | 无 |

## 8. 只读边界与未做事项

- 未修改任何代码、迁移、配置、secret；未创建实现 PR；未合并、未部署、未推送。
- 未连接或修改真实/生产数据库；未执行迁移；未启动服务；未进行浏览器操作。
- 未触碰 `D:/nomi/frontend/src/app/enroll/page.tsx` 等既有脏文件。
- 未改动 `main`、GitHub Actions secrets、PR #2/#4/#6/#8/#10/#11 分支内容。
- 本报告仅提交证据与判断；**不自我验收**，最终接受/退回由 ChatGPT 总协调复核。

## 9. 自检与限制

- 9 个模块均已覆盖，无漏项；每项均给出固定 SHA 下的路径/行号/API/表/测试。
- 所有 PARTIAL/IMPLEMENTED 判断均来自静态代码与 CI 日志，未外推为运行时验收。
- 限制：
  1. 未实际登录，无法验证 OIDC cookie、代理与后端联调的真实行为；结论基于代码路径与 CI。
  2. 未运行浏览器，无法判断视觉/可访问性/响应式；仅确认构建通过。
  3. 产品意图以代码、UI 文案与现有测试为准，未获得独立 PRD；`notes` 是否属于敏感信息、价格披露规则等需产品确认。
  4. PR #2 与 PR #6 代码面存在差异（如 `shared` 文件可见性仅在 PR #6），本报告以 PR #6 为主并标注差异。

— 报告结束 —
