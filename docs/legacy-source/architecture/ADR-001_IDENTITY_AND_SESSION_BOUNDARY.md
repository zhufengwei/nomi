# ADR-001：账号身份、认证凭据与企业成员关系边界

- 状态：Accepted for implementation baseline
- 日期：2026-12-08
- 适用范围：诺米核心供应商入库系统 P1
- 关联：`docs/database/004_identity_geography_research_ai.sql`、`docs/architecture/P1_TECHNICAL_IMPLEMENTATION_PLAN.md`、`docs/architecture/P0_SECURITY_AND_CLAIM_DECISIONS.md`

## 1. 背景与冲突

当前物理模型的 `user_account` 使用 `identity_provider + subject_id` 映射外部身份主体，且明确不保存密码；P1 技术方案草案则提出邮箱密码注册、Argon2id 密码哈希和服务端 Cookie 会话。如果两套方案同时落地，会形成双重身份来源、密码重置责任不清和会话撤销不一致。

## 2. 决策

采用**认证提供方与业务账号分离**的边界：

1. 认证提供方负责凭据验证、密码策略、邮箱验证、密码重置、登录风控及登录会话。
2. 诺米后端只信任经过验证的 OIDC 身份令牌；通过 `issuer + subject`（对应数据库 `identity_provider + subject_id`）映射到唯一的内部 `user_account.id`。
3. `user_account` 是诺米内部稳定账号主键和业务身份映射，不存密码、原始访问令牌、刷新令牌或可复用认证秘密。
4. 企业成员关系只由 `enterprise_membership` 表达。注册、登录、邮箱验证均不自动创建企业主体、成员关系或工厂认领权限。
5. 企业角色、工厂认领权限和运营者权限由诺米后端授权服务判定；OIDC token 中的任意企业角色声明不得直接覆盖数据库授权状态。
6. 前端使用授权码流程（Authorization Code + PKCE）；浏览器不保存长期 bearer token。生产部署优先采用 BFF/服务端会话 Cookie（Secure、HttpOnly、SameSite），后端校验会话并在服务端保存/轮换令牌。不得将 access token 或 refresh token 写入 localStorage。
7. 登出、账号禁用、成员撤销和身份提供方会话结束必须协调处理。诺米后端的本地会话撤销优先立即生效，不依赖等待外部 token 自然过期。

## 3. 内部账号映射规则

- 唯一身份键：`(identity_provider, subject_id)`；issuer 必须规范化为稳定标识，禁止仅按 email 合并身份。
- email 仅作为联系/展示属性，不能作为跨身份提供方的账号合并键；邮箱变更不改变内部 user_account.id。
- 同一用户通过第二个身份提供方登录时，必须走已认证的显式账号绑定流程；不得静默按相同邮箱合并。
- 账号状态由诺米内部控制（pending/active/locked/disabled/closed）；身份提供方验证成功不代表诺米账号一定 active。
- 首次登录创建内部账号采用事务与唯一约束处理并发；映射冲突进入可审计的人工处理，不自动覆盖。

## 4. 会话与 API 信任边界

- API 只接受受信任 issuer、预期 audience、有效签名、有效时间窗及允许的签名算法；校验 `iss`、`aud`、`exp`、`iat`、`sub`，并按 OIDC discovery/JWKS 轮换密钥。
- 只接受明确配置的身份提供方 allowlist；不接受客户端自行传入 issuer/JWKS URL，避免 SSRF 和任意身份源注入。
- 服务端会话记录至少包含内部 user_account_id、token/session 哈希或提供方 session 标识、创建/过期/撤销时间、最后活动时间及必要的认证上下文。不得保存原始 bearer token。
- 会话状态必须能被服务端即时撤销；高风险写操作需重新认证或近期认证策略时，由后端校验认证时间/强度。
- CSRF 防护、Origin/Host 校验、Cookie SameSite 策略和速率限制属于认证 API 的强制实现项。

## 5. 数据库实施影响

当前 `user_account` 表可保留为内部账号映射表，不添加 password_hash。

在建立 Alembic 基线前，需先完成以下 schema 评审并形成版本化迁移：
- 增加 `auth_session`（只保存不可复用的会话标识哈希/提供方 session 句柄、user_account_id、expires_at、revoked_at、created_at、last_seen_at）。
- 增加 `auth_event`（登录成功/失败、账号绑定、登出、会话撤销、管理员禁用等最小审计事件；不得记录密码、完整 token 或不必要 IP 原文）。
- 一次性邮箱验证与密码重置令牌由身份提供方负责；如未来改为诺米自建认证，必须另立 ADR 并新增 token 哈希、过期和一次性消费模型，不能直接把凭据塞入 user_account。
- 统一所有业务表的 account FK，禁止同时引入第二张 app_user/users 作为业务账号主表。
- 当前 003/004 中 account FK 指向 user_account 的设计保持一致；创建申请和认领记录时必须由认证上下文注入 user_account.id，不能接受客户端任意指定 applicant_account_id。

## 6. 角色和授权

- `enterprise_membership` 仅表达用户与企业的成员关系及粗粒度企业角色，不替代后续权限包/资源级授权。
- membership 必须 active 且企业主体、目标资源、数据分类和披露授权均满足条件，才可访问企业资源。
- 工厂认领批准是建立企业—工厂关系及必要管理员关系的受控业务命令；不得仅凭 membership 存在推定工厂认领成功。
- 运营者角色与企业 membership 分开管理，禁止将企业 admin 角色映射为平台运营者权限。
- 所有授权在服务端执行，默认拒绝；列表、搜索、计数、详情、导出、附件访问和后台任务共用授权策略。

## 7. 尚未选定的部署参数

本 ADR 不锁定商业身份供应商。进入认证实现前，须在部署 ADR 中选定符合 OIDC 的具体提供方，并核实：
- 支持 PKCE、JWKS、issuer/audience 校验、邮箱验证和会话/刷新令牌撤销；
- 用户数据处理区域、跨境传输、数据保留、服务可用性和价格；
- 本地开发/CI 的隔离测试方案；
- 供应商不可用或迁移时的账号主体导出与迁移策略。

在提供方选定前，可以实现身份接口、令牌校验抽象和测试替身，但不得把模拟身份验证误报为真实认证已上线。

## 8. 验收门禁

- 同一 issuer+subject 并发首次登录只创建一个内部账号。
- 相同 email、不同 subject 不自动合并账号。
- 未知 issuer、错误 audience、无效签名、过期 token 均拒绝。
- disabled/locked 内部账号即使外部身份验证成功仍拒绝访问。
- 登出/管理员禁用后服务端会话立即失效。
- 客户端不能通过修改 applicant_account_id 或 enterprise_id 冒用身份/跨租户写入。
- 企业 membership 被撤销后，列表、详情、搜索、附件和导出均不可访问。
- 任何认证日志不包含密码、完整 access token、refresh token 或一次性秘密。

## 9. 结论

保留现有 `user_account` 外部身份映射设计，删除 P1 方案中“由业务后端直接管理邮箱密码”的默认实现假设。认证提供方选定前不绑定具体厂商；先完成可测试的身份适配边界，再实现企业业务授权。