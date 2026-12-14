# Logto 隔离开发环境（NOMI）

本目录只用于**隔离的开发/测试**：Logto 与 NOMI 业务 PostgreSQL 完全分离，使用独立容器、独立数据卷、独立端口。不要把这里的配置当作生产部署清单，也不要把任何真实密钥提交到仓库。

## 版本与端口

- Logto OSS：`ghcr.io/logto-io/logto:1.40.1`（可用 `LOGTO_IMAGE_TAG` 覆盖）。
- Logto PostgreSQL：`postgres:16-alpine`。
- 租户端点（issuer）：`http://127.0.0.1:3301`，OIDC issuer 为 `http://127.0.0.1:3301/oidc`。
- 管理控制台：`http://127.0.0.1:3302/console`。

> 使用 `127.0.0.1` 而不是 `localhost`：Logto 在 `NODE_ENV=production` 时会拒绝 hostname 恰为 `localhost` 的 CORS 来源，管理控制台会因此无法调用 Management API。`LOGTO_NODE_ENV` 可覆盖（默认 `development`，仅用于该开发栈）。

## 启动

```powershell
cd deployment/logto
$env:LOGTO_DB_PASSWORD = "<local-only-password>"
docker compose -f docker-compose.logto.yml up -d
```

首次启动后访问 `http://127.0.0.1:3302/console` 创建管理员账号。管理员密码只存在于本地，不要提交。也可以用脚本创建首个管理员（同样通过无头浏览器，密码从环境变量读取、不会打印）：

```powershell
$env:LOGTO_ADMIN_PASSWORD = "<local-admin-password>"
node scripts/setup-logto-admin.mjs
```

## 自动配置租户

```powershell
$env:LOGTO_ADMIN_PASSWORD = "<local-admin-password>"
node scripts/provision-logto.mjs
```

脚本通过无头 Chrome 驱动管理控制台（Logto 没有创建应用/API 资源的 CLI，Management API 又需要只有控制台才能创建的应用），可重复执行且幂等，会创建或复用：

1. API 资源 `NOMI API`，标识 `http://127.0.0.1:8000/api/v1`，并设为 **Default API**（Logto 只为资源签发 JWT 访问令牌；否则返回不透明令牌）。
2. API 权限 `access`。
3. 单页应用 `NOMI Web (dev)`，回调 `http://localhost:3100/api/auth/callback`、登出回调 `http://localhost:3100/login`、CORS 来源 `http://localhost:3100`，并开启旋转刷新令牌。
4. 默认角色 `nomi_user`（授予 API 权限 `access`），使新注册用户自动获得该权限。
5. HTTP Email 连接器（默认指向 `http://host.docker.internal:4318/logto-email`）。

可通过环境变量覆盖：`LOGTO_ENDPOINT`、`LOGTO_ADMIN_ENDPOINT`、`LOGTO_API_RESOURCE_INDICATOR`、`LOGTO_SPA_REDIRECT_URI`、`LOGTO_SPA_POST_LOGOUT_URI`、`LOGTO_EMAIL_CONNECTOR_ENDPOINT` 等。

脚本输出的是**非敏感**标识（issuer、API 资源标识、SPA client id、端点 URL），可作为 NOMI 环境变量的取值。

## NOMI 侧环境变量（仅名称）

后端：

- `OIDC_PROVIDER_ID=logto`
- `OIDC_ISSUER=http://127.0.0.1:3301/oidc`
- `OIDC_AUDIENCE=http://127.0.0.1:8000/api/v1`（必须是 API 资源标识，绝不能是 client id）
- `OIDC_JWKS_URL=http://127.0.0.1:3301/oidc/jwks`
- `OIDC_SIGNING_ALGORITHMS=["RS256","ES256","ES384","PS256"]`

前端：

- `NOMI_OIDC_AUTHORIZATION_ENDPOINT=http://127.0.0.1:3301/oidc/auth`
- `NOMI_OIDC_TOKEN_ENDPOINT=http://127.0.0.1:3301/oidc/token`
- `NOMI_OIDC_END_SESSION_ENDPOINT=http://127.0.0.1:3301/oidc/session/end`
- `NOMI_OIDC_CLIENT_ID=<provision 输出的 spaClientId>`
- `NOMI_OIDC_ISSUER=http://127.0.0.1:3301/oidc`
- `NOMI_OIDC_REDIRECT_URI=http://localhost:3100/api/auth/callback`
- `NOMI_OIDC_POST_LOGOUT_REDIRECT_URI=http://localhost:3100/login`
- `NOMI_OIDC_RESOURCE=http://127.0.0.1:8000/api/v1`
- `NOMI_OIDC_SCOPE=openid profile email access`

## 真实浏览器 E2E

需要 Logto、后端、前端都已启动：

```powershell
cd frontend
$env:LOGTO_E2E = "1"
$env:LOGTO_E2E_PASSWORD = "<e2e-user-password>"
$env:NOMI_TEST_FRONTEND_URL = "http://localhost:3100"
node e2e/logto-auth-e2e.mjs
```

覆盖：Logto 注册与密码登录、Authorization Code + PKCE 回调、FastAPI 校验 ES384 访问令牌、工作台会话、访问令牌过期后的静默刷新、跨企业拒绝、RP 发起登出、第二个身份映射到独立内部账号且不继承任何企业。

## 已知限制（本阶段）

- **短信**：未配置短信连接器，也不在 V1 范围；Logto 控制台中保留 SMS 能力，但 NOMI 不支持短信登录/验证。
- **邮箱验证与找回密码**：HTTP Email 连接器已配置，但本仓库不包含本地邮件接收器；未接入邮件投递前，Logto 的邮箱验证码/找回密码无法在开发环境完成。这是刻意的：不得把验证码或邮件内容写入仓库或生产资源。
- **企业创建/成为 Owner**：当前代码基线没有“用户创建企业”的 API；企业由平台入驻/审核流程产生。E2E 只能验证新身份没有继承任何企业，不能伪造企业创建。
- 开发栈默认 `LOGTO_NODE_ENV=development` 以放宽 localhost CORS；生产必须使用 `production` 并以 TLS 终止。

## 回滚

旧认证实现未被删除：

1. 将后端 `OIDC_PROVIDER_ID/OIDC_ISSUER/OIDC_AUDIENCE/OIDC_JWKS_URL` 指回旧提供方，`OIDC_SIGNING_ALGORITHMS` 至少保留 `RS256`。
2. 将前端 `NOMI_OIDC_*` 指回旧端点，并移除 `NOMI_OIDC_RESOURCE`（此时 BFF 按 client id 校验 audience，旧 ID Token 流程继续可用）。
3. 已写入的 `user_account` 行不删除、不迁移；旧身份与新 Logto 身份按 `identity_provider + subject_id` 隔离，不会自动按邮箱合并。
4. 停止 Logto 容器并保留卷；`docker compose -f docker-compose.logto.yml down` 不会删除数据，`-v` 会删除本开发栈数据，仅在确认可丢弃时使用。
