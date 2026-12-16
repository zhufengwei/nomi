# 统一平台管理后台与自助企业入驻（NOMI-PLATFORM-AUTH-INTEGRATION-002）

本文档描述 PR #47（Logto / 工作台统一认证）与 PR #48（平台管理后台）集成后的单一前端架构、安全边界、自助创建企业流程、运营离岗流程、数据库迁移与回滚策略。

## 1. 统一应用架构

- **单一 Next.js 应用**：只保留一份 `frontend/package.json`、`package-lock.json`、根布局、App Router、BFF、会话与 CI。`/platform-admin/**` 是同一应用内的路由组，不再有独立的管控台工程或重复 BFF。
- **共享 BFF**：
  - `/api/auth/login`、`/api/auth/callback`、`/api/auth/logout`、`/api/auth/session`：唯一 OIDC + HttpOnly Cookie 会话入口。
  - `/api/backend/[...path]`：唯一后端代理，转发至 FastAPI `/api/v1/**`，负责 Bearer 访问令牌注入与刷新重试。
  - 旧 #48 控制台私有路由 `/api/platform-admin/*`、`nomi_pa_*` cookie、`platform-admin-config/session/http` 均已删除，不再构建或提供。
- **服务端授权**：平台管理 API 全部由 FastAPI 的 `require_platform_admin_permission(...)` 逐接口校验；企业 Owner / Admin 等企业成员角色**不会**映射为任何平台角色。前端仅根据 `/api/backend/platform/admin/me` 做入口与拒绝提示，不承担授权决策。
- **禁止浏览器直连数据库**：浏览器只访问同源 BFF；不暴露数据库地址、迁移或连接串。
- **平台运营入口**：`/platform-admin/login` 提供显式登录按钮，调用 `/api/auth/login?returnTo=/platform-admin/overview`；回调成功必须落在 `/platform-admin/**` 或 `/workbench/**` 的安全站内路径（`returnTo` 白名单过滤），未认证访问控制台跳到 `/platform-admin/login?returnTo=...`。企业 Owner / Admin 登录后访问控制台时，UI 显示「无权访问平台管理后台」，对应 API 返回 403。

## 2. 公开 Origin、代理边界与写请求保护（B4）

BFF 重定向与写请求来源校验**不再**盲目信任 `Host`、`request.url` 或 `X-Forwarded-*`：

- `NOMI_PUBLIC_ORIGINS`：逗号分隔的规范公开 origin 白名单（如 `https://nomi.example.com`）。未设置时退回到 `NOMI_OIDC_REDIRECT_URI` 的 origin（必须配置其中之一，否则 BFF 返回 503 `public_origin_not_configured`）。
- `NOMI_TRUST_PROXY_HEADERS=true`：仅在明确声明存在可信反向代理时才启用。启用后 `X-Forwarded-Host` / `X-Forwarded-Proto` 必须同时出现、单值、语法合法且结果 origin 在 `NOMI_PUBLIC_ORIGINS` 白名单中；多值或探针注入被拒绝。
- 未启用可信代理边界时：Next.js 自身为直连请求补齐的一致性转发头可放行；任何与 `Host` / 直连协议不一致的 `X-Forwarded-Host` / `X-Forwarded-Proto` 一律返回 400 `untrusted_forwarded_headers`；未知 `Host` 或协议返回 400 `untrusted_public_origin`。所有 OIDC 重定向和 BFF 代理（含 GET）都先解析并校验公开 origin。
- Cookie 认证写请求（`POST/PUT/PATCH/DELETE`）：`/api/backend/**` 与 `POST /api/auth/logout` 要求 `Origin` 头存在、非 `null`、且规范化后严格等于解析出的规范公开 origin；跨源或缺失 `Origin` 返回 403 `cross_origin_write` / `missing_origin`。
- **部署门禁保持 OPEN**：在真实反向代理拓扑（TLS 终止、`Host` 重写、`X-Forwarded-*` 覆盖规则、多跳代理）未被验证并提供部署证据前，**不得**将 `NOMI_TRUST_PROXY_HEADERS` 设为 `true`；生产域名必须显式配置在 `NOMI_PUBLIC_ORIGINS` 中。该门禁不由本仓库的隔离 CI 结果关闭。

## 3. OIDC 令牌校验与会话刷新

- **ID Token（P2 修复）**：`frontend/src/lib/oidc-id-token.ts` 使用 `jose` + JWKS（`NOMI_OIDC_JWKS_URL`，缺省为 `${issuer}/jwks`）对回调返回的 ID Token 做完整校验：签名、`iss`、`aud=client_id`、`exp`/`nbf`、`sub` 与授权请求 `nonce`；`alg=none`、畸形/过期/错误签发方/错误受众/伪造签名/未知 kid/nonce 不匹配均拒绝，并重定向到登录页 `error=invalid_identity_token`。不再存在“只解码 claims 当作已验证”的同步函数。
- **Access Token**：BFF 仅做声明预检（`exp`、`iss`、`aud`、`client_id`、`sub`）并作为 Bearer 凭据存入 HttpOnly Cookie；FastAPI 每次请求使用 JWKS 验签并校验完整 claims。
- **刷新能力**：`/api/auth/callback` 保存访问令牌、ID Token（登出提示）与刷新令牌（如提供）为 HttpOnly、`SameSite=Lax`、生产 `Secure` cookie。`/api/auth/session` 与 `/api/backend/**` 在访问令牌缺失/临近过期或上游返回 401 时使用刷新令牌换取新令牌并回写 cookie；刷新失败才清除 cookie 并重新登录。刷新行为由 `frontend/tests/oidc-claims.test.mts`、现有 OIDC 浏览器集成工作流与平台认证 E2E 共同覆盖。

## 4. 三权分离与归档企业隔离（B3）

- 企业成员权限（`enterprise_membership`: owner/admin/editor/viewer）与平台权限（`user_platform_role` + `platform_role_permission`）完全独立。
- `backend/app/core/enterprise_access.py` 是所有企业工作台/供应商接口的中央授权入口：查询必须同时满足 `enterprise_membership.membership_status='active'` 且 `enterprise.record_status='active'`。
- 企业被平台归档（`record_status='archived'`）后：
  - 既有成员的直接 API 读写（概览、目录资料、企业资料、搜索、伙伴、产品与图片、工厂、拼单、消息、成员与邀请、文件与上传意向、供应商申请/附件）均被拒绝；供应商模块对无权资源返回 404 不泄露存在性。
  - **不会静默撤销成员关系**；恢复企业（`active`）后原成员按原角色恢复访问。归档期间新邀请不可接受、新认领申请与审批被拒绝。
  - 待审核（`pending_review`）或审核拒绝（`rejected`）企业不得对外开启平台目录可见性（`visibility_scope=platform` 返回 403）。
- 负向测试：`backend/tests/test_platform_auth_integration.py` 对归档企业逐接口断言 403/404、成员关系仍为 active、恢复后恢复访问。

## 5. 平台权限与运营离岗（B5）

`platform_admin` 角色拥有：`platform_admin.read`、`platform_admin.manage`、`platform_audit.read`、`platform_access.offboard`、`supplier_application.*`。**不授予** `platform_access.manage`（该权限仍仅属于线下引导的 `platform_access_manager`）。

- 初始 `platform_admin` 由线下受控 SQL `backend/scripts/bootstrap_platform_admin.sql` 授予（要求目标与授权账号均为 active，写入 `platform_access.bootstrap_platform_admin` 审计）。迁移 `0014` 只创建角色与权限，不自动给任何账号授权。
- 窄离岗接口 `POST /api/v1/platform/admin/users/{user_id}/platform-roles/{assignment_id}/revoke`（要求 `platform_access.offboard`）：
  - 不能撤销自己的平台角色（409）；
  - 不能撤销最后一名有效（active + 未过期 + 账号 active）`platform_admin` 分配（409，advisory lock 串行化并发离岗）；
  - 受保护的线下引导角色 `platform_access_manager` 不可通过 API 撤销（403）；
  - 目标分配必须属于路径中的用户（404）；仅 active 分配可撤销（409）；
  - 更新 `assignment_status='revoked'`、`revoked_by_account_id`、`revoked_at`、`revoke_reason`，并写入 `platform_access.offboard_role_revoked` 审计（含目标账号、角色、原因、`offboarding: true`）。
- **标准离岗顺序**：先撤销目标账号全部平台角色（`supplier_reviewer` 等非受保护角色可撤销），再调用 `POST /api/v1/platform/admin/users/{id}/status` 停用账号；若仍持有平台角色，停用被拒绝（409）。账号停用后既有令牌无法继续认证。
- UI：`/platform-admin/users` 的「角色 / 离岗」弹窗展示平台角色并可填写原因撤销；随后可在列表停用账号。E2E 覆盖离岗全流程、自撤销 409 与审计。
- **审计模型区分**：API 层不提供任何审计修改/删除路由（`/platform-audit-event` 无 DELETE，仅只读查询）；数据库层 append-only 由 `backend/scripts/grant_runtime_role.sql` 强制 `platform_audit_event` 仅 `SELECT, INSERT`（含列级/表级自检）。**部署必须执行该授权脚本**（Compose 的 `db-grants` 在每次迁移后运行），否则该数据库级保证不成立。

## 6. 自助创建企业与受控认领（ADDENDUM）

- **账号与审核解耦**：新用户通过 OIDC 提供方注册/邮箱验证/登录后，FastAPI 首次 `/auth/me` 自动建立 `user_account`；企业入驻审核状态与登录互不阻塞。新账号没有企业时工作台显示「创建企业」入口与邀请列表，同时提供「申请加入 / 认领已有企业」受控入口。
- **邮箱验证门禁（P1 修复）**：FastAPI 只信任经 JWKS 验签的访问令牌中的身份声明；Logto 默认 API 访问令牌不含 `email`/`email_verified`，由 `scripts/provision-logto.mjs` 幂等配置 API Access token Custom JWT claims（开发租户脚本 `scripts/configure-logto-dev-experience.mjs` 同样写入），脚本仅在 `primaryEmail` 存在时返回 `email_verified: true`。`/auth/me` 返回 `email_verified`；未验证身份仍可登录并显示工作台提示，但 `POST /workbench/enterprises` 在开启事务前返回 403 `verified_email_required`，不会创建企业、注册、成员、成员事件或成功审计行；不支持短信/手机号验证。一次性 IdP E2E 覆盖 `email_verified=false` 与缺失声明两种身份，真实 Logto E2E 断言签名访问令牌中的已验证邮箱声明到达 FastAPI。
- **创建企业 API**：`POST /api/v1/workbench/enterprises`（201；幂等重放 200）。
  - 支持 `Idempotency-Key`（按账号+key 唯一，指纹不同返回 409 `idempotency_key_conflict`；同指纹重放返回原结果 `idempotent_replay=true`）。
  - 事务内按账号、规范化企业名称、规范化注册号顺序获取 PostgreSQL advisory lock，配合唯一索引防止并发重复创建。
  - 原子创建 `enterprise`（`record_status='active'`, `registration_status='unknown'`）、`enterprise_registration`（`review_status='pending_review'`）、创建者 `enterprise_membership`（`owner`, `active`）、`enterprise_membership_event`（`action='created'`）与 `enterprise.self_registration.created` 审计。
  - 拒绝重复：有效企业名称重复（`enterprise_name_conflict`）、待审申请名称重复、注册号/登记标识重复（`registration_identifier_conflict`）均 409，并写入 `enterprise.self_registration.rejected`（`outcome='denied'`）审计；不能通过输入已有企业名称获得该企业访问权。
- **审核状态语义**：
  - `pending_review` = 「待平台审核（非认证）」；`approved` = 「平台资料审核通过（非认证）」；`rejected` = 「平台资料审核未通过」。
  - 审核通过**不会**修改 `enterprise.registration_status`、不写入 `supplier_admission`、不构成 NOMI 认证/担保/质量保证；待审企业可有限使用企业内部工作台（概览、资料维护），但不得开启平台目录披露；通过后仅解锁平台目录可见性配置。
- **受控加入/认领**：`POST /api/v1/workbench/enterprise-claims` 提交申请（201）不产生任何成员关系或访问权限；重复待处理申请、已是有效成员、归档企业均 409 并写 denied 审计。平台管理员通过 `POST /api/v1/platform/admin/enterprise-claims/{id}/decision` 审批：拒绝写 `enterprise.claim.rejected` 审计；通过时校验企业 active 且非成员，创建成员关系与 `enterprise_membership_event(action='created')`，写 `enterprise.claim.approved` 审计；若授予 `owner` 额外写 `enterprise.ownership.changed`（`change='owner_added'`）审计。企业内 Owner 变更（`workbench_members` 更新角色/状态涉及 owner）同样写 `enterprise.ownership.changed` 审计。
- **入驻审核 API**：`GET /api/v1/platform/admin/enterprise-registrations`、`POST .../{id}/decision`（approve/reject，重复决定 409，审计 `enterprise.registration.approved|rejected`，metadata 明确非认证说明）。
- UI：工作台创建企业表单（幂等键 `crypto.randomUUID()`，失败重试复用同一键）、待审核横幅与下拉状态标签、申请认领表单与我的申请列表；平台后台「入驻与权限审核」页签处理资料审核与企业权限申请。

## 7. 页面与 API 状态

| 页面 / 能力 | 状态 | 主要 API | 说明 |
|---|---|---|---|
| `/platform-admin/overview` 平台总览 | real | `GET /platform/admin/overview` | 数据库聚合指标，含待审企业入驻数 |
| `/platform-admin/enterprises`、`/platform-admin/enterprises/[id]` | partial | `GET /platform/admin/enterprises`、`/enterprises/{id}`、`POST /enterprises/{id}/status` | 列表/详情/归档恢复真实；无平台在线改稿/字段级修订 |
| `/platform-admin/onboarding` 入驻与权限审核 | real | `GET /platform/admin/enterprise-registrations`、`POST .../decision`、`GET/POST .../enterprise-claims` | 自助入驻资料审核、权限申请审核与审计 |
| `/platform-admin/users` 用户管理 | real | `GET /platform/admin/users`、`/users/{id}`、`POST /users/{id}/status`、`POST /users/{id}/platform-roles/{assignment_id}/revoke` | 账号停用/恢复 + 窄离岗撤销角色；自撤销/最后管理员/受保护角色受服务端保护 |
| `/platform-admin/reviews` 审核中心 | real | `GET /platform/supplier-applications`、审核/补充/决定/下载附件 API | 供应商入库审核既有流程 |
| `/platform-admin/factories` | partial | `GET /platform/admin/factories` | 只读；平台侧编辑接口未定义 |
| `/platform-admin/products` | partial | `GET /platform/admin/products` | 只读；无下架/合并/审核处理 API |
| `/platform-admin/files` | partial | `GET /platform/admin/files`、供应商附件下载 | 仅入库申请附件；通用资产隔离/清理未实现 |
| `/platform-admin/audit` | real | `GET /platform/admin/audit-events`（无 DELETE） | 只读检索；API 不可删除，DB append-only 依赖 `grant_runtime_role.sql` |
| `/platform-admin/system-config` | real | `GET /platform/admin/system-config` | 只读运行配置摘要 |
| `/workbench` 自助创建企业 / 待审核横幅 / 受控认领 | real | `POST /workbench/enterprises`、`GET /workbench/enterprise-registrations/{id}`、`POST/GET /workbench/enterprise-claims` | 新账号可创建企业并成为 Owner；待审状态不阻断登录但明确非认证 |
| 企业 Owner / Admin 平台后台 | denied | `/api/v1/platform/admin/*` 403 + UI 拒绝页 | 企业角色不映射平台角色 |

## 8. 数据库迁移、单 Head 与回滚/前向恢复（B2）

- 保留既有迁移链（PR #47 与 PR #48 各自历史迁移不改写）。
- `0029_platform_auth_merge_heads`：显式 merge revision，`down_revision = ("0028_factory_oem_capability", "0014_platform_admin_console")`。
- `0030_self_service_enterprise`：`down_revision = "0029_platform_auth_merge_heads"`，新增 `enterprise_registration`、`enterprise_ownership_claim`、扩展 `ck_enterprise_membership_event_action` 允许 `created`、插入 `platform_access.offboard` 权限并授予 `platform_admin`。单 head：`0030_self_service_enterprise (head)`。
- 迁移在空 PostgreSQL 16 数据库 `alembic upgrade head` 验证通过（本地隔离库与 CI）；`alembic_version.version_num` 为 varchar(32)，因此 revision id 均已控制在 32 字符以内。
- **降级/回滚说明（重要）**：
  - 回滚到旧版 `0013_group_production`、`0025_nomi_product_taxonomy_v1` 或 `0027_nomi_phase1_merge_heads` **不是通用生产回滚方案**。跨过 `0029` merge revision 降级会“拆分分支”，数据库保留独立分支 stamp（如 `0014_platform_admin_console` 与 0025/0028 并存的多个 `alembic_version` 行），且 `0030` 的 downgrade 在存在注册/认领/`created` 成员事件时主动抛错（append-only 历史不删除）。
  - 被守卫拒绝的降级在 PostgreSQL 事务中整体回滚，版本保持 `0030_self_service_enterprise`；不能依赖“部分降级成功”作为回滚。
  - **推荐前向恢复（forward recovery）**：优先修复或发布包含修复的新前向迁移；如需撤离平台后台功能，先停用前端路由/平台账号（离岗撤销角色 + 停用），保留表与审计数据，再以新的前向迁移在受控演练与备份验证后处理 schema，不直接执行降级到 0014 之前的旧 revision。
  - 仅空库/无数据隔离测试库可执行 `alembic downgrade 0027_nomi_phase1_merge_heads` 后再 `upgrade head`；生产禁止以该方式宣称可回滚。

## 9. 验证与证据

- 后端：`pytest -q`、`ruff check app tests`；新增 `backend/tests/test_platform_auth_integration.py` 覆盖 B3/B5/D、并发创建与单 head/权限断言；迁移守卫测试更新以反映 merge/rollback 语义。
- 前端：`npm test`（含 jose ID Token 负向用例、public-origin/Host/X-Forwarded/Origin/returnTo 负向用例）、`npm run lint`、`npm run typecheck`、`npm run build`。
- Chromium E2E：`.github/workflows/platform-auth-integration-e2e.yml`（隔离 PostgreSQL 16 + 一次性 OIDC 提供方 + 真实 FastAPI + 生产 Next.js + Chromium）运行 `frontend/e2e/platform-auth-e2e.mjs`，覆盖注册→邮箱验证→登录→创建企业→Owner→刷新保持、未验证邮箱（false/缺失声明）登录允许但 UI/API 创建企业 403 且数据库无企业/注册/成员/成员事件行、重复创建/认领/未授权加入拒绝与审计、平台登录与审核+审计、Owner/Admin 拒绝、归档企业 API 拒绝且不撤销成员、离岗撤销+停用与自撤销 409、Host/X-Forwarded/跨源写拒绝、移动端 390×844 无横向溢出。
- 现有 OIDC Browser Integration 工作流保持运行并已为 Next.js 生产服务注入 `NOMI_PUBLIC_ORIGINS`、`NOMI_OIDC_JWKS_URL` 与 `NOMI_TRUST_PROXY_HEADERS=false`。

## 10. 文件中心与受控全局搜索集成（PR #46）

- 在同一分支/同一 Next.js 应用与共享 BFF 上集成 PR #46（`claude/file-center-search-integration-003` @ `b61b4615`），不新增第二个前端/BFF；`/workbench/files` 与 `/workbench/search` 使用统一认证会话与 `/api/backend` 代理。
- 保留 PR #46 的安全边界：active membership + active 企业校验、跨企业隔离、共享文件只读、`restricted` 文件对非 owner/admin 不可见、仅 clean 文件可下载、归档对象排除、客户/伙伴需仍处于 `visibility_scope=platform` 且 `searchable_fields` 含 `name` 的披露、不查询消息正文、不返回 storage key。
- 全局搜索 API 加固（回应 PR #46 复审 `7698725412` 的 P2-1/P2-2）：
  - `q` 先 `strip()` 再做 2–160 字符校验（Pydantic `StringConstraints(strip_whitespace=True)`）；全空白、去空白后不足 2 字符或超过 160 字符返回 422，不会退化为 `%%` 全匹配。
  - `offset` 限制为 `0..1000`（`MAX_SEARCH_OFFSET`），每个实体查询 `LIMIT offset+limit` 上限 1050，阻止无界放大；排序稳定（名称、类型、id）。前端搜索分页总数同步封顶，避免请求被拒绝的页。
  - 回归测试覆盖空白/trim 后过短/过长 `q`、`offset`/`limit` 越界、`entity_type=message` 拒绝、稳定分页、响应不含 `storage_key`。
- 文件中心筛选（`q`、`scan_status`、`attachment_status`、`visibility`）、排序（`created_at`/`original_name`/`byte_size`）、分页与详情导航（产品/工厂/厂区/文件/伙伴）保留；前端提供中英文切换与移动端适配。
