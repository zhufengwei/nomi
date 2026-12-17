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
3. **API Access token Custom JWT claims**：通过租户 Management API `PUT /api/configs/jwt-customizer/access-token` 写入 `scripts/logto-access-token-claims.mjs` 的脚本（`getCustomJwtClaims` 返回可选的 `name` / `preferred_username`，`blockIssuanceOnError=true`）并回读校验。脚本使用管理控制台登录会话保存在浏览器 localStorage 中的 Management API 访问令牌完成调用，令牌只读入内存、不打印、不落盘。NOMI 的认证以签名访问令牌 `sub` 为准，不依赖 email claim。
4. 单页应用 `NOMI Web (dev)`，回调 `http://localhost:3100/api/auth/callback`、登出回调 `http://localhost:3100/login`、CORS 来源 `http://localhost:3100`，并开启旋转刷新令牌。
5. 默认角色 `nomi_user`（授予 API 权限 `access`），使新注册用户自动获得该权限。
6. 不创建 Email connector；NOMI 注册登录不依赖邮件服务。

可通过环境变量覆盖：`LOGTO_ENDPOINT`、`LOGTO_ADMIN_ENDPOINT`、`LOGTO_API_RESOURCE_INDICATOR`、`LOGTO_SPA_REDIRECT_URI`、`LOGTO_SPA_POST_LOGOUT_URI`等。

脚本输出的是**非敏感**标识（issuer、API 资源标识、SPA client id、端点 URL），可作为 NOMI 环境变量的取值。

**临时登录会话清理**：每次运行都会用 `mkdtempSync(join(tmpdir(), "logto-provision-"))` 创建独立的一次性 Chrome profile（含管理控制台登录会话/Management API 令牌）。无论配置成功还是失败，`finally` 都会先向 Chrome 发送终止信号并等待**已确认的进程退出**（`exit` 或带 `exitCode`/`signalCode` 证据的 `close`；`error` 事件、15 秒超时、`kill` 返回 `false` 或抛错都不算退出证明），确认退出后再递归强制删除本次创建的精确 profile 目录；在 Windows 上对文件锁/短暂 EBUSY 做有界重试。若 Chrome 终止未被确认，脚本**不会删除 profile**，而是保留原始错误并以安全方式报告错误码与剩余 profile 路径；清理失败不会被静默忽略。脚本与清理日志只输出非敏感信息、错误码与 profile 路径，不会打印 token、cookie、profile 内容或凭据。回归测试见 `frontend/tests/logto-provisioning-cleanup.test.mts`（覆盖成功、抛错、已退出进程、文件锁重试，以及 `kill` 失败/抛错、超时、无退出证明的 `error`/`close` 事件不得删除 profile）。

## 开发租户：用户名 + 密码（无邮箱依赖）

开发栈与真实浏览器 E2E 统一使用用户名 + 密码，无需邮箱验证。可用脚本把**隔离租户**配置为：

```powershell
node scripts/configure-logto-dev-experience.mjs
# 可选：把额外的本地前端 origin 注册为 SPA 回调/登出地址（例如 dev 模式前端 3102）
node scripts/configure-logto-dev-experience.mjs --frontend-origin=http://localhost:3102
# 只读检查当前用户名 + 密码配置
node scripts/configure-logto-dev-experience.mjs --show
```

设置内容：`sign_up.identifiers=["username"]`、`sign_up.verify=false`、`sign_up.password=true`、`sign_in` 只启用 username + password、`forgot_password_methods=[]`；同时写入仅用于可选展示的 API Access token Custom JWT claims。更新后重启 `nomi-logto` 让缓存失效。

> 该脚本直接更新隔离容器里的 Logto 1.40.1 租户表，因为控制台没有 CLI/API bootstrap，本环境也没有保存管理员凭据。它只应作用于一次性开发租户；生产环境通过 Logto 控制台配置 Username + Password，不要运行这个本地数据库脚本。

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
- `NOMI_OIDC_SCOPE=openid profile access`

## 现有账号切换注意事项

生产租户不要直接把已有的 Email + Password 用户切成 Username-only。Logto 用户的 `username` 可能为空；Logto 文档说明新增必填标识会触发现有用户的 profile fulfillment。为避免旧账号被锁在门外，按以下顺序发布：

1. 先盘点 Logto User management 中所有现有用户的 `username`，找出为空或重复的账号。
2. 过渡阶段保留 **Email + Password** 和 **Username + Password** 两种登录方式，但关闭邮箱验证码、自助邮件找回；不需要 SMTP。
3. 将注册标识设为 Username。让仍无用户名的旧用户通过 Logto 的 profile fulfillment 补齐，或由授权管理员在 Logto 用户管理中分配唯一用户名。
4. 确认所有仍需使用的账号都有唯一用户名，且密码可用后，再关闭 Email 登录，只保留 Username + Password。
5. 不要删除或重建旧 Logto 用户；保持原 Logto user ID / OIDC `sub`，NOMI 的 `identity_provider + subject_id` 映射不变。

Logto 用户名区分大小写（默认策略），基线规则为字母、数字和下划线，不能以数字开头，最长 128 个字符。上线前应检查大小写冲突并明确用户名策略。

## 真实浏览器 E2E

需要 Logto、后端、前端都已启动，且隔离开发租户已按上一节配置为用户名 + 密码：

```powershell
cd frontend
$env:LOGTO_E2E = "1"
$env:LOGTO_E2E_PASSWORD = "<e2e-user-password>"
$env:LOGTO_E2E_USERNAME = "nomi_e2e_user"
$env:NOMI_TEST_FRONTEND_URL = "http://localhost:3100"  # 必须与 SPA 注册的回调 origin 一致
node e2e/logto-auth-e2e.mjs
```

可选：`LOGTO_E2E_USERNAME`、`LOGTO_E2E_SECOND_USERNAME`；隔离栈使用非默认端口时设置 `LOGTO_E2E_LOGTO_PORTS`（逗号分隔，默认 `3301,3302`）与 `LOGTO_E2E_API_RESOURCE`（默认 `http://127.0.0.1:8000/api/v1`）。

覆盖：用户名 + 密码注册、密码登录、Authorization Code + PKCE 回调、**断言 Logto 签发的访问令牌包含用户名展示声明且不要求 email claim**、FastAPI 校验 ES384 访问令牌、工作台会话、访问令牌过期后的静默刷新、跨企业拒绝、RP 发起登出、第二个用户名映射到独立内部账号且不继承任何企业。

## 已知限制（本阶段）

- **短信**：不在 V1 登录范围；NOMI 只启用用户名 + 密码。
- **邮件**：NOMI 注册、登录和企业创建不依赖邮件服务。关闭 Logto 邮件找回；忘记密码由授权管理员在 Logto 用户管理中核验身份后重置。
- **企业创建/成为 Owner**：已实现自助创建企业（`POST /workbench/enterprises`，创建者为 Owner，待平台审核/非认证）；仅要求有效签名 OIDC 访问令牌，不要求 email 或 `email_verified`。
- 开发栈默认 `LOGTO_NODE_ENV=development` 以放宽 localhost CORS；生产必须使用 `production` 并以 TLS 终止。
- 控制台管理员凭据不落盘；`provision-logto.mjs` 需要操作者通过环境变量提供密码。租户设置脚本只适用于一次性开发租户。

## 回滚

旧认证实现未被删除：

1. 将后端 `OIDC_PROVIDER_ID/OIDC_ISSUER/OIDC_AUDIENCE/OIDC_JWKS_URL` 指回旧提供方，`OIDC_SIGNING_ALGORITHMS` 至少保留 `RS256`。
2. 将前端 `NOMI_OIDC_*` 指回旧端点，并移除 `NOMI_OIDC_RESOURCE`（此时 BFF 按 client id 校验 audience，旧 ID Token 流程继续可用）。
3. 已写入的 `user_account` 行不删除、不迁移；旧身份与新 Logto 身份按 `identity_provider + subject_id` 隔离，不会自动按邮箱合并。
4. 停止 Logto 容器并保留卷；`docker compose -f docker-compose.logto.yml down` 不会删除数据，`-v` 会删除本开发栈数据，仅在确认可丢弃时使用。
