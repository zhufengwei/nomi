# Logto 隔离开发环境（NOMI）

本目录只用于**隔离的开发/测试**：Logto 与 NOMI 业务 PostgreSQL 完全分离，使用独立容器、独立数据卷、独立端口。不要把这里的配置当作生产部署清单，也不要把任何真实密钥提交到仓库。

## 版本与端口

- Logto OSS：`ghcr.io/logto-io/logto:1.40.1`（可用 `LOGTO_IMAGE_TAG` 覆盖）。
- Logto PostgreSQL：`postgres:16-alpine`。
- 租户端点（issuer）：`http://127.0.0.1:3301`，OIDC issuer 为 `http://127.0.0.1:3301/oidc`。
- 管理控制台：`http://127.0.0.1:3302/console`。
- Mailpit（开发邮件接收）：Web/API `http://127.0.0.1:8025`，SMTP `127.0.0.1:1025`。
- 邮件中转脚本：`http://127.0.0.1:4318/logto-email`（仅本机）。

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

## 邮件接收（Mailpit）

Logto 的 HTTP Email 连接器把 `{ to, type, payload: { code } }` POST 到 `http://host.docker.internal:4318/logto-email`。启动本仓库的中转脚本后，邮件会转发进 Mailpit：

```powershell
node scripts/logto-email-sink.mjs
```

- Mailpit Web/API：`http://127.0.0.1:8025`；查询示例：`GET /api/v1/search?query=to:<email>`，`GET /api/v1/message/<id>`。
- 脚本只监听 `127.0.0.1`，不打印验证码；`NODE_ENV=production` 时拒绝启动。
- 可选环境变量：`LOGTO_EMAIL_SINK_PORT`、`LOGTO_EMAIL_SINK_PATH`、`MAILPIT_API_BASE`。
- 容器访问宿主的 `host.docker.internal` 依赖 Docker Desktop；Linux 上需要给 `logto` 服务加 `extra_hosts: ["host.docker.internal:host-gateway"]`（本仓库未默认添加）。
- Mailpit 仅存内存，重启后清空；验证码用一次性测试邮箱即可。

## 自动配置租户

```powershell
$env:LOGTO_ADMIN_PASSWORD = "<local-admin-password>"
node scripts/provision-logto.mjs
```

脚本通过无头 Chrome 驱动管理控制台（Logto 没有创建应用/API 资源的 CLI，Management API 又需要只有控制台才能创建的应用），可重复执行且幂等，会创建或复用：

1. API 资源 `NOMI API`，标识 `http://127.0.0.1:8000/api/v1`，并设为 **Default API**（Logto 只为资源签发 JWT 访问令牌；否则返回不透明令牌）。
2. API 权限 `access`。
3. **API Access token Custom JWT claims**：通过租户 Management API `PUT /api/configs/jwt-customizer/access-token` 写入 `scripts/logto-access-token-claims.mjs` 的脚本（`getCustomJwtClaims` 返回 `email`/`email_verified`/`name`，`blockIssuanceOnError=true`）并回读校验。脚本使用管理控制台登录会话保存在浏览器 localStorage 中的 Management API 访问令牌完成调用，令牌只读入内存、不打印、不落盘。Logto 默认 API 访问令牌不含 email/name；缺少该配置时 FastAPI 会认为邮箱未验证，企业创建返回 403 `verified_email_required`。
4. 单页应用 `NOMI Web (dev)`，回调 `http://localhost:3100/api/auth/callback`、登出回调 `http://localhost:3100/login`、CORS 来源 `http://localhost:3100`，并开启旋转刷新令牌。
5. 默认角色 `nomi_user`（授予 API 权限 `access`），使新注册用户自动获得该权限。
6. HTTP Email 连接器（默认指向 `http://host.docker.internal:4318/logto-email`，由 `scripts/logto-email-sink.mjs` 转发到 Mailpit）。

可通过环境变量覆盖：`LOGTO_ENDPOINT`、`LOGTO_ADMIN_ENDPOINT`、`LOGTO_API_RESOURCE_INDICATOR`、`LOGTO_SPA_REDIRECT_URI`、`LOGTO_SPA_POST_LOGOUT_URI`、`LOGTO_EMAIL_CONNECTOR_ENDPOINT` 等。

脚本输出的是**非敏感**标识（issuer、API 资源标识、SPA client id、端点 URL），可作为 NOMI 环境变量的取值。

**临时登录会话清理**：每次运行都会用 `mkdtempSync(join(tmpdir(), "logto-provision-"))` 创建独立的一次性 Chrome profile（含管理控制台登录会话/Management API 令牌）。无论配置成功还是失败，`finally` 都会先向 Chrome 发送终止信号并等待**已确认的进程退出**（`exit` 或带 `exitCode`/`signalCode` 证据的 `close`；`error` 事件、15 秒超时、`kill` 返回 `false` 或抛错都不算退出证明），确认退出后再递归强制删除本次创建的精确 profile 目录；在 Windows 上对文件锁/短暂 EBUSY 做有界重试。若 Chrome 终止未被确认，脚本**不会删除 profile**，而是保留原始错误并以安全方式报告错误码与剩余 profile 路径；清理失败不会被静默忽略。脚本与清理日志只输出非敏感信息、错误码与 profile 路径，不会打印 token、cookie、profile 内容或凭据。回归测试见 `frontend/tests/logto-provisioning-cleanup.test.mts`（覆盖成功、抛错、已退出进程、文件锁重试，以及 `kill` 失败/抛错、超时、无退出证明的 `error`/`close` 事件不得删除 profile）。

## 开发租户：邮箱注册、邮箱验证、找回密码

开发栈的默认租户是“用户名注册、不做邮箱验证”。真实 E2E 需要邮箱注册 + 验证码 + 找回密码，可用脚本把**隔离租户**切换为：

```powershell
node scripts/configure-logto-dev-experience.mjs
# 可选：把额外的本地前端 origin 注册为 SPA 回调/登出地址（例如 dev 模式前端 3102）
node scripts/configure-logto-dev-experience.mjs --frontend-origin=http://localhost:3102
# 只读 / 恢复用户名模式
node scripts/configure-logto-dev-experience.mjs --show
node scripts/configure-logto-dev-experience.mjs --revert
```

设置内容：`sign_up.identifiers=["email"]`、`sign_up.verify=true`、`sign_in` 为 email+password、`forgot_password_methods=["EmailVerificationCode"]`；同时写入 API Access token Custom JWT claims（`logto_configs` key=`jwt.accessToken`，脚本来自 `scripts/logto-access-token-claims.mjs`）。`--show` 会显示当前 Custom JWT 配置；`--revert` 会删除该配置。更新后重启 `nomi-logto` 让缓存失效。

> 该脚本直接更新隔离容器里的 Logto 1.40.1 租户表，因为控制台没有 CLI/API bootstrap，本环境也没有保存管理员凭据。它只应作用于一次性开发租户；其他环境请使用 `scripts/provision-logto.mjs` 或在控制台 **Custom JWT → Access token** 中配置同样的脚本（`getCustomJwtClaims` 返回 verified email claims）。

## 界面品牌（与 NOMI 工作台一致）

Logto 托管的登录/注册页默认是 Logto 紫色主题。执行 `node scripts/configure-logto-dev-experience.mjs --branding`（默认 apply 也会执行）会写入 NOMI 视觉：

- 主色 `#24496d`、深色主色 `#4f7ba8`，关闭 Logto 深色模式；
- 页面背景 `#f4f6f8`、2px 直角、与工作台一致的中文字体栈；
- 默认语言 `zh-CN`（浏览器自动检测）；
- Logo 默认读取 `frontend/public/nomi-logo.svg` 并以 data URI 写入租户配置，不依赖额外静态服务；可用 `LOGTO_BRAND_LOGO_URL` 指向真实 CDN 地址。

可覆盖变量：`LOGTO_BRAND_LOGO_URL`、`LOGTO_BRAND_LOGO_FILE`、`LOGTO_BRAND_PRIMARY_COLOR`、`LOGTO_BRAND_DARK_PRIMARY_COLOR`、`LOGTO_BRAND_LANGUAGE`、`LOGTO_BRAND_CUSTOM_CSS`。

限制：Logto OSS 版不能隐藏页面底部 “Powered by Logto” 标识（隐藏品牌属付费能力）；生产环境应使用自定义域名 + TLS，并把 Logo 指向正式托管的资源。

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

需要 Logto、Mailpit、邮件中转脚本、后端、前端都已启动，且开发租户已按上一节切换为邮箱验证模式：

```powershell
cd frontend
$env:LOGTO_E2E = "1"
$env:LOGTO_E2E_PASSWORD = "<e2e-user-password>"
$env:NOMI_TEST_FRONTEND_URL = "http://localhost:3100"  # 必须与 SPA 注册的回调 origin 一致
$env:MAILPIT_API_BASE = "http://127.0.0.1:8025"
node e2e/logto-auth-e2e.mjs
```

可选：`LOGTO_E2E_EMAIL`、`LOGTO_E2E_SECOND_EMAIL`、`LOGTO_E2E_RESET_PASSWORD`、`LOGTO_E2E_MAIL_TIMEOUT_MS`；隔离栈使用非默认端口时设置 `LOGTO_E2E_LOGTO_PORTS`（逗号分隔，默认 `3301,3302`）与 `LOGTO_E2E_API_RESOURCE`（默认 `http://127.0.0.1:8000/api/v1`）。

覆盖：邮箱注册并从 Mailpit 读取验证码、密码登录、Authorization Code + PKCE 回调、**断言 Logto 签发的访问令牌含 Custom JWT `email` 与 `email_verified=true`、FastAPI `/api/v1/auth/me` 返回对应已验证邮箱且刷新后仍保留**、FastAPI 校验 ES384 访问令牌、工作台会话、访问令牌过期后的静默刷新、跨企业拒绝、RP 发起登出、邮箱找回密码（Mailpit 验证码）后用新密码登录同一账号、第二个身份映射到独立内部账号且不继承任何企业。

## 已知限制（本阶段）

- **短信**：未配置短信连接器，也不在 V1 范围；Logto 控制台中保留 SMS 能力，但 NOMI 不支持短信登录/验证，企业创建边界也只接受已验证邮箱声明，不接受手机号/短信替代。
- **邮件**：开发环境使用 Mailpit + `scripts/logto-email-sink.mjs`；生产必须接入真实邮件服务，且不得复用本仓库的测试邮箱或验证码。
- **企业创建/成为 Owner**：已实现自助创建企业（`POST /workbench/enterprises`，创建者为 Owner，待平台审核/非认证）；要求访问令牌声明 `email_verified=true` 且 `email` 非空，缺少或为 false 返回 403 `verified_email_required` 且不创建任何企业相关记录。未配置 API Custom JWT claims 的租户中用户仍可登录但不能创建企业。
- 开发栈默认 `LOGTO_NODE_ENV=development` 以放宽 localhost CORS；生产必须使用 `production` 并以 TLS 终止。
- 控制台管理员凭据不落盘；`provision-logto.mjs` 需要操作者通过环境变量提供密码。租户设置脚本只适用于一次性开发租户。

## 回滚

旧认证实现未被删除：

1. 将后端 `OIDC_PROVIDER_ID/OIDC_ISSUER/OIDC_AUDIENCE/OIDC_JWKS_URL` 指回旧提供方，`OIDC_SIGNING_ALGORITHMS` 至少保留 `RS256`。
2. 将前端 `NOMI_OIDC_*` 指回旧端点，并移除 `NOMI_OIDC_RESOURCE`（此时 BFF 按 client id 校验 audience，旧 ID Token 流程继续可用）。
3. 已写入的 `user_account` 行不删除、不迁移；旧身份与新 Logto 身份按 `identity_provider + subject_id` 隔离，不会自动按邮箱合并。
4. 停止 Logto 容器并保留卷；`docker compose -f docker-compose.logto.yml down` 不会删除数据，`-v` 会删除本开发栈数据，仅在确认可丢弃时使用。
