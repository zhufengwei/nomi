# NOMI × Logto 身份认证集成（V1）

状态：开发/测试环境完成；生产部署与真实邮件投递未执行（见“已知限制”）。
基线：`2d8063d568b54316350739931be991046da5262f` 之上的集成分支。

## 1. 目标与边界

- 使用自托管 Logto OSS 作为 NOMI 的 OIDC 身份提供方。
- Next.js 负责 Authorization Code + PKCE 登录、回调、会话 cookie、登出与静默续期。
- FastAPI 使用 Logto JWKS 验证**访问令牌**（JWT）的签名、issuer、audience、有效期，并按 Logto `sub` 建立稳定内部账号映射。
- 不迁移、不覆盖既有 `user_account`；不按邮箱自动合并账号。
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
- 只有 `email_verified === true` 时才保存邮箱；从不按邮箱合并账号；邮箱冲突返回 409，要求人工关联。
- `account_status != active` 返回 403。

## 4. Logto 租户前置条件

由 `scripts/provision-logto.mjs` 幂等创建：

1. API 资源 `NOMI API`，标识 `http://127.0.0.1:8000/api/v1`，设为 **Default API**。Logto 只有在资源被识别为资源服务器时才签发 JWT；否则返回不透明令牌。
2. API 权限 `access`（scope）。
3. 默认角色 `nomi_user`，包含 `access` 权限。新注册用户自动获得，从而让访问令牌携带资源 audience。
4. 单页应用 `NOMI Web (dev)`：PKCE 公共客户端、回调/登出回调/CORS、旋转刷新令牌。
5. HTTP Email 连接器（端点 `host.docker.internal:4318/logto-email`）。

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
| 后端集成 | `backend/tests/test_identity_jwks.py` | 真实 JWKS、ES384 验签、伪造签名、并发 `sub` 映射 |
| 前端单元 | `frontend/tests/oidc-claims.test.mts` | access/ID token claims、nonce、audience、刷新过期判定 |
| CI 浏览器 | `frontend/e2e/oidc-bff-integration.mjs` | 本地 OIDC stub + 真实 Next.js/FastAPI + 产品/文件流程 |
| 真实 Logto E2E | `frontend/e2e/logto-auth-e2e.mjs` | Logto 邮箱注册 + Mailpit 验证码、密码登录、ES384 访问令牌、静默刷新、找回密码后新密码登录、登出、双身份隔离 |

真实 E2E 的运行方式见 `deployment/logto/README.md`。开发租户通过 `scripts/configure-logto-dev-experience.mjs` 切换为邮箱注册 + 邮箱验证 + 邮箱找回密码；`scripts/logto-email-sink.mjs` 把 Logto 的 HTTP 邮件转发到 Mailpit。

## 7. 已知限制

- **短信**：未配置、不支持；保留为 Logto 能力，不进入 V1 登录流程。
- **邮件**：开发环境使用 Mailpit（内存存储）+ 本地中转脚本；生产必须接入真实邮件服务，验证码不得写入仓库或复用测试数据。
- **企业创建并成为 Owner**：当前基线没有“用户创建企业”的 API（企业由平台入驻/审核流程产生）。E2E 验证新身份不会继承任何企业；企业创建能力标记为 NOT IMPLEMENTED，未用假数据冒充。
- 开发栈默认 `LOGTO_NODE_ENV=development` 以放宽 localhost CORS；生产必须 `production` + TLS。
- 访问令牌默认不包含 email/name；NOMI 账号的显示信息可能为空，直到配置 Logto Custom JWT 或账号资料同步。邮箱绝不用于账号合并。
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
