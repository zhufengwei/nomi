# NOMI × Logto 身份认证集成（V1）

状态：本分支改造中；生产 Logto 租户配置尚未执行，需在发布时单独切换为 Username + Password。
基线：`2d8063d568b54316350739931be991046da5262f` 之上的集成分支。

## 1. 目标与边界

- 使用自托管 Logto OSS 作为 NOMI 的 OIDC 身份提供方。
- Next.js 负责 Authorization Code + PKCE 登录、回调、会话 cookie、登出与静默续期。
- FastAPI 使用 Logto JWKS 验证**访问令牌**（JWT）的签名、issuer、audience、有效期，并按 Logto `sub` 建立稳定内部账号映射。
- 不迁移、不覆盖既有 `user_account`；账号以 `identity_provider + subject_id` 映射，不按邮箱自动合并账号。
- 不删除旧认证实现：回滚只需改环境变量。
- 不修改企业准入 Q1–Q10、Owner/法务授权与成员策略。

## 2. 认证时序

```
浏览器            Next.js BFF                     Logto                      FastAPI
  |  GET /login        |                              |                           |
  |------------------->| 302 /api/auth/login          |                           |
  |                    | state+nonce+PKCE+resource -->|                           |
  |<-------------------|                              |                           |
  |  GET /oidc/auth?resource=... ------------------->|                           |
  |<------------------ 登录/注册（Logto 托管页面） ---|                           |
  |  302 /api/auth/callback?code&state ------------->|                           |
  |                    | POST /oidc/token             |                           |
  |                    |  code+verifier+resource ---->|                           |
  |                    |<-- access_token(JWT aud=API) + id_token + refresh_token    |
  |                    | 校验 id_token nonce/aud；校验 access_token iss/aud/exp     |
  |                    | Set-Cookie: nomi_access_token / nomi_id_token(HttpOnly)    |
  |<-------------------| 302 /workbench               |                           |
  |  GET /api/backend/... (cookie)                    |                           |
  |------------------->| Bearer access_token ------------------------------------>|
  |                    |                              |  JWKS 验签/claims -------->|
  |                    |                              |  sub -> user_account       |
  |                    |  exp 临近 -> refresh_token grant（旋转）                   |
  |  GET /api/auth/logout -> 清除 cookie -> Logto end_session (id_token_hint)      |
```

## 3. 访问令牌校验规则（FastAPI）

`app/core/identity.py`：

- 算法允许列表 `OIDC_SIGNING_ALGORITHMS`（默认 `RS256/ES256/ES384/PS256`，Logto 实际为 ES384）。
- 必须存在 `exp/iat/sub/iss/aud`，`aud` 必须等于 `OIDC_AUDIENCE`（API 资源标识）。
- issuer 必须等于 `OIDC_ISSUER`；签名必须能由 `OIDC_JWKS_URL` 的密钥验证。
- 拒绝把 ID Token 当作 API 凭据：ID Token 的 `aud` 是 client id，与资源 audience 不同。
- `sub` 最长 255 字符；映射键为 `(OIDC_PROVIDER_ID, sub)`，并发首次插入用 advisory lock 串行化。
- 邮箱为可选资料，不作为登录标识或账号唯一键；现有邮箱资料不用于身份自动合并。
- `account_status != active` 返回 403。
- **身份声明的可信来源**：FastAPI 只接受 Logto 用租户私钥签名、`aud` 等于 API 资源标识的访问令牌；不信任浏览器上报的请求头，也不把 ID Token 当作 API 凭据。用户身份以签名令牌 `sub` 为准。
- Custom JWT 脚本（`scripts/logto-access-token-claims.mjs`）只输出可选的 `name` / `preferred_username` 展示声明；邮箱声明不是认证前置条件。
- `/api/v1/auth/me` 保留 `email_verified` 作为兼容性资料状态字段；username-only 用户通常为 `false`，该字段不控制登录或企业准入。
- **企业创建边界**：`POST /api/v1/workbench/enterprises` 只要求有效签名 OIDC 访问令牌，不要求 email 或 `email_verified`。企业创建者仍由内部 NOMI 账号确定，企业主体资料仍进入平台审核，加入/认领企业仍需平台审批。

## 4. Logto 租户前置条件

由 `scripts/provision-logto.mjs` 幂等创建：

1. API 资源 `NOMI API`，标识 `http://127.0.0.1:8000/api/v1`，设为 **Default API**。Logto 只有在资源被识别为资源服务器时才签发 JWT；否则返回不透明令牌。
2. API 权限 `access`（scope）。
3. 默认角色 `nomi_user`，包含 `access` 权限。新注册用户自动获得，从而让访问令牌携带资源 audience。
4. 单页应用 `NOMI Web (dev)`：PKCE 公共客户端、回调/登出回调/CORS、旋转刷新令牌。
5. 不配置 Email connector；NOMI 注册登录不依赖邮件服务。
6. **API Access token Custom JWT claims**：通过 Logto Management API `PUT /api/configs/jwt-customizer/access-token` 幂等写入 `scripts/logto-access-token-claims.mjs` 导出的脚本并设置 `blockIssuanceOnError=true`，然后回读校验脚本一致。`provision-logto.mjs` 使用刚刚登录管理控制台的会话令牌完成写入（令牌只从浏览器 localStorage 读取到内存、不打印、不落盘）。每次运行创建的临时 Chrome profile（`logto-provision-*`）在成功或失败后都会先终止 Chrome 并等待**已确认的进程退出**（`exit` 或带 `exitCode`/`signalCode` 证据的 `close`；`error`、超时、`kill` 失败均不视为退出证明），确认后才递归删除（含 Windows 文件锁重试）；若终止未确认则保留 profile 并以安全方式报告错误码与剩余路径，不残留控制台会话 cookie/令牌。清理逻辑不打印 token、cookie 或 profile 内容，测试见 `frontend/tests/logto-provisioning-cleanup.test.mts`。开发栈的一次性租户也可用 `scripts/configure-logto-dev-experience.mjs` 直接把同样的脚本写入隔离容器的 `logto_configs`（key=`jwt.accessToken`）。

**两个必须同时满足的条件**（排障时优先检查）：

- 授权请求与 **token 请求**都要带 `resource=<API 标识>`。Logto 配置了 `useGrantedResource: false`，token 端点不会复用授权阶段授予的资源。
- 请求的 `scope` 必须包含资源权限名（`access`），且用户通过角色拥有该权限。

## 5. Cookie 与令牌

- `nomi_access_token`：HttpOnly、Secure（生产）、SameSite=Lax，BFF 转发为 Bearer。
- `nomi_id_token`：仅用于 RP 发起登出的 `id_token_hint`，不用于 API。
- `nomi_refresh_token`：HttpOnly，14 天；BFF 在访问令牌过期前静默刷新，刷新失败才要求重新登录。
- 浏览器 JS 不读取任何令牌；令牌不写入 localStorage/sessionStorage。
- 流式 cookie `nomi_oidc_state/nonce/verifier` 仅限 `/api/auth`，回调后清除。

## 6. 测试

| 层级 | 位置 | 覆盖 |
| --- | --- | --- |
| 后端单元 | `backend/tests/test_identity.py` | RS256/ES384、错误 audience/issuer/过期、ID Token 当作访问令牌被拒、未验证邮箱 |
| 后端集成/JWKS | `backend/tests/test_identity_jwks.py` | 真实 JWKS、ES384 验签、伪造签名、并发 `sub` 映射；真实签名访问令牌缺少 email 或 `email_verified=false` 时仍可创建企业 |
| 后端平台集成 | `backend/tests/test_platform_auth_integration.py` | 归档隔离、离岗审计、自助创建/认领、并发幂等、无邮箱身份仍可创建企业并成为 Owner |
| 前端单元 | `frontend/tests/oidc-claims.test.mts`、`frontend/tests/verified-email.test.mts`、`frontend/tests/logto-access-token-claims.test.mts` | access/ID token claims、nonce、audience、刷新过期判定；普通权限错误提示；Logto Custom JWT 用户名展示声明 |
| CI 浏览器 | `frontend/e2e/oidc-bff-integration.mjs` | 本地 OIDC stub + 真实 Next.js/FastAPI + 产品/文件流程 |
| 一次性 IdP 浏览器 E2E | `frontend/e2e/platform-auth-idp.mjs` + `frontend/e2e/platform-auth-e2e.mjs` | 覆盖没有邮箱声明的身份：登录允许、不显示邮箱验证门禁、API 可创建企业；并覆盖企业审核、角色权限和跨租户拒绝 |
| 真实 Logto E2E | `frontend/e2e/logto-auth-e2e.mjs` | Logto 用户名 + 密码注册、密码登录、ES384 访问令牌、断言无需 email claim、静默刷新、登出、双身份隔离 |

真实 E2E 的运行方式见 `deployment/logto/README.md`。开发租户通过 `scripts/configure-logto-dev-experience.mjs` 配置为用户名 + 密码注册登录，不依赖 Mailpit、SMTP 或邮件连接器。

## 7. 已知限制

- **短信**：不进入 V1 登录流程；NOMI 当前只使用用户名 + 密码。
- **邮件**：注册、登录和企业创建不依赖邮件服务器；关闭邮件找回。忘记密码由授权管理员在 Logto 用户管理中核验身份后重置。
- **企业创建并成为 Owner**：自助创建企业 API/UI 只要求有效签名 OIDC 身份；创建者成为 Owner，初始状态「待平台审核（非认证）」。企业资料审核、法人授权和平台权限仍独立控制。
- 开发栈默认 `LOGTO_NODE_ENV=development` 以放宽 localhost CORS；生产必须 `production` + TLS。
- Logto 默认 API 访问令牌不包含 username 展示资料；NOMI 通过 `provision-logto.mjs` 配置可选的 `name` / `preferred_username` 声明。即使没有这些展示声明，只要 `sub` 有效，仍可登录并创建企业。
- 登录前端 origin 必须在 Logto SPA 的回调/登出地址中注册（默认 `localhost:3100`；可用脚本追加其他本地 origin）。

## 8. 回滚

1. 后端：`OIDC_PROVIDER_ID/OIDC_ISSUER/OIDC_AUDIENCE/OIDC_JWKS_URL` 指回旧提供方；`OIDC_SIGNING_ALGORITHMS` 保留 `RS256`。
2. 前端：`NOMI_OIDC_*` 指回旧端点，删除 `NOMI_OIDC_RESOURCE`（BFF 会按 client id 校验 audience，旧 ID Token 流程恢复）。
3. 数据：不删除/迁移既有 `user_account`；Logto 身份使用独立 `identity_provider='logto'` 命名空间。
4. 停止 Logto 容器时保留数据卷；删除卷 (`down -v`) 会丢弃开发身份数据，需明确确认。


## 平台管理后台集成补充（NOMI-PLATFORM-AUTH-INTEGRATION-002）

- Next.js BFF 现对 ID Token 做 jose + JWKS 完整验签与 claims 校验（`NOMI_OIDC_JWKS_URL`），访问令牌仍由 FastAPI 验签；共享登录入口 `/api/auth/login?returnTo=/platform-admin/overview` 用于平台运营人员显式进入 `/platform-admin`。
- BFF 重定向与写请求来源只信任规范公开 origin 白名单 `NOMI_PUBLIC_ORIGINS`（未配置时退回 `NOMI_OIDC_REDIRECT_URI` origin）；`NOMI_TRUST_PROXY_HEADERS=true` 仅在验证过的可信反向代理拓扑下允许，部署门禁保持 OPEN。
- BFF 写请求（`/api/backend/**` 与 `POST /api/auth/logout`）要求同源 `Origin`；未知 `Host`、伪造 `X-Forwarded-*` 与跨源写均被拒绝。
- 详见 `docs/platform-admin-console.md`。
