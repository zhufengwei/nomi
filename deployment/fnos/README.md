# 部署到飞牛 fnOS（Linux NAS / 局域网自托管）

本目录是 NOMI 在局域网服务器（飞牛 fnOS 等）上的**生产形态部署栈**：
PostgreSQL 角色分离 + Alembic 迁移 + 最小权限授权 + FastAPI + 自托管 Logto
（OIDC 身份提供方）+ Next.js 前端 + Caddy 内部 TLS 反向代理。

> 旧版 `feat/fnos-deployment` 分支上的 dev 形态 compose（API 以超级用户连库、
> 无 Logto/Caddy、`APP_ENV=development`）已由本目录替代。

## 架构与端口

| 服务 | 说明 | 宿主机监听 |
|---|---|---|
| `postgres` | PostgreSQL 16 业务库，固定卷 `NOMI_PG_VOLUME` | `127.0.0.1:55432` |
| `db-roles` | 一次性：创建 `nomi_migration` / `nomi_runtime` / `nomi_maintenance` | 无 |
| `migrate` | 一次性：以 `nomi_migration` 执行 `alembic upgrade head` | 无 |
| `db-grants` | 一次性：以 `nomi_migration` 执行 `grant_runtime_role.sql` | 无 |
| `api` | FastAPI，以 `nomi_runtime` 连接 | `127.0.0.1:8000`（健康检查/调试） |
| `logto-postgres` | Logto 专用 PostgreSQL（`nomi_logto_postgres_data` 卷） | 无 |
| `logto` | Logto OSS 1.40.1（`ghcr.io/logto-io/logto:1.40.1`） | `127.0.0.1:3301/3302`（仅 SSH 隧道 provisioning） |
| `frontend` | Next.js 生产前端（含 BFF `/api/auth/*`、`/api/backend/*`） | 无（仅 Docker 内网） |
| `caddy` | 反向代理 + 内部 CA 自签 TLS | `0.0.0.0:8443/8444/8445` |

公开入口（默认 `NOMI_PUBLIC_HOST=nas.local`）：

- `https://<host>:8443`：NOMI 前端入口（工作台 / 平台管理后台 `/platform-admin`）
- `https://<host>:8444`：Logto OIDC（issuer `https://<host>:8444/oidc`）
- `https://<host>:8445`：Logto 管理控制台

服务端容器之间（`frontend` → `api`、`api`/`frontend` → `logto:3001`）走 Docker
内网 HTTP；浏览器只接触 Caddy 的 HTTPS 端口。令牌中的 `iss` 始终是公开
HTTPS issuer（`https://<host>:8444/oidc`）。

## 目录内容

| 文件 | 用途 |
|---|---|
| `docker-compose.yml` | 完整生产栈（含 Logto 与 Caddy） |
| `Caddyfile` | 8443/8444/8445 反向代理与内部 TLS |
| `frontend.Dockerfile` | 前端生产镜像（构建上下文为仓库根；配合根目录 `.dockerignore`） |
| `.env.example` | 环境变量模板（不含真实密钥） |
| `bootstrap-env.sh` | 首次生成 `.env` 与 `.env.logto-admin`（0600，不打印密钥） |
| `backup.sh` | 业务库 + Logto 库 pg_dump 与上传目录打包 |

## 前置条件

- fnOS 已开启 SSH；系统架构 `x86_64`，内存建议 ≥ 4GB；
- 能访问 Docker Hub 与 `ghcr.io`（拉取 `postgres:16-alpine`、`caddy:2-alpine`、
  `ghcr.io/logto-io/logto:1.40.1`、`node:22-alpine`、`python:3.13-slim`）；
- 用于执行 Logto 初始化脚本的电脑（Windows/macOS/Linux）装有 Node 22 与 Chrome；
- 端口 `8443/8444/8445/55432/3301/3302/8000` 未被占用。

## 1. 放置代码

```bash
cd /vol2
git clone https://github.com/zhufengwei/nomi.git nomi
cd nomi
# 部署分支合并前先切到部署分支；合并后使用 main
git checkout ops/fnos-production-deployment-v1
cd deployment/fnos
chmod 755 *.sh   # 部分 NAS（如 fnOS）git 检出后文件显示 000 权限，脚本需显式加执行位
```

> 镜像构建内已通过 `chmod -R a+rX` 归一化权限，避免 mode-000 的检出文件导致
> 非 root 运行用户（uid 10001）无法读取源码/配置。

## 2. 生成环境变量

```bash
# 全新安装
./bootstrap-env.sh
# 从旧开发部署升级并复用旧 POSTGRES_PASSWORD，同时使用新数据卷保留旧卷：
# NOMI_LEGACY_ENV=/vol2/nomi-legacy-20261216/deployment/fnos/.env \
# NOMI_PG_VOLUME=nomi_prod_postgres_data ./bootstrap-env.sh
chmod 600 .env .env.logto-admin
```

脚本只使用 `openssl rand -hex 16` 生成字母数字密码，并写入：
`POSTGRES_PASSWORD`、`NOMI_MIGRATION_PASSWORD`、`NOMI_RUNTIME_PASSWORD`、
`LOGTO_DB_PASSWORD`；Logto 首位管理员账号密码在 `.env.logto-admin`（已 gitignore）。
检查并按下文填写 `NOMI_OIDC_CLIENT_ID` 等 OIDC 变量。

## 3. 附件目录权限

API 容器以 uid `10001` 运行：

```bash
mkdir -p data/uploads
chown -R 10001:10001 data/uploads   # 需要 root/sudo；旧部署已有该目录时可跳过
chmod 700 data/uploads
```

## 4. 启动与验证

```bash
docker compose up -d --build
```

一次性任务会按顺序执行：`postgres` 健康 → `db-roles` → `migrate`
（`alembic upgrade head`）→ `db-grants` → `api` 健康 → `frontend` / `logto` /
`caddy`。首次构建前端与后端镜像需要数分钟。

```bash
docker compose ps -a                       # 一次性服务应为 Exited (0)
curl -s http://127.0.0.1:8000/api/v1/health
curl -s http://127.0.0.1:8000/api/v1/health/db
curl -skI https://127.0.0.1:8443/login     # 200/3xx
```

> **证书说明**：`Caddyfile` 使用 `tls internal` 为 `NOMI_PUBLIC_HOST` 签发局域网
> 自签证书。首次访问浏览器会提示不受信任——可手动继续，或导出 Caddy 本地
> root CA 并在客户端信任：
> `docker cp nomi-supplier-caddy-1:/data/caddy/pki/authorities/local/root.crt ./nomi-caddy-root.crt`。
> 若需公网域名 + 可信证书，应改为经既有 TLS 入口/受控 ACME 签发，并同步更新
> `.env` 中的 `NOMI_PUBLIC_HOST`、`NOMI_OIDC_*`、`NOMI_PUBLIC_ORIGINS` 与 Logto 端点。
>
> **必须使用主机名而不是裸 IP**：多数客户端对 IP 字面量不发 TLS SNI，Caddy 内部
> 证书匹配会握手失败（`tlsv1 alert internal error`）。默认使用 fnOS 的
> `nas.local`（mDNS，Windows/macOS 可直接解析；其他设备可在路由器/本地 hosts
> 添加 `192.168.100.133 nas.local`）。如改用其他主机名，请同步替换 `.env` 中
> 所有 `nas.local`。

## 5. Logto 初始化（首次部署一次）

首次启动时 `.env` 使用 NAS 回环端点（`LOGTO_ENDPOINT=http://127.0.0.1:3301`、
`LOGTO_ADMIN_ENDPOINT=http://127.0.0.1:3302`）与占位 `NOMI_OIDC_CLIENT_ID=pending-provisioning`。

在装有 Node 22 + Chrome 的电脑上，先建立 SSH 隧道（保持运行）：

```powershell
ssh -N -L 3301:127.0.0.1:3301 -L 3302:127.0.0.1:3302 admin@nas.local
```

另开终端，在仓库根目录读取 NAS 上 `.env.logto-admin` 里的 `LOGTO_ADMIN_PASSWORD`
作为环境变量（不要把密码写进命令历史/仓库），然后：

```powershell
$env:LOGTO_ADMIN_ENDPOINT = "http://127.0.0.1:3302"
$env:LOGTO_ADMIN_PASSWORD = "<从 NAS deployment/fnos/.env.logto-admin 读取>"
node scripts/setup-logto-admin.mjs
```

创建初始管理员后执行 provision（创建 API 资源、权限、Custom JWT claims、
SPA 应用、默认角色 `nomi_user`、HTTP Email connector 占位）：

```powershell
$env:LOGTO_ENDPOINT = "http://127.0.0.1:3301"
$env:LOGTO_ADMIN_ENDPOINT = "http://127.0.0.1:3302"
$env:LOGTO_API_RESOURCE_INDICATOR = "https://nas.local:8443/api/v1"
$env:LOGTO_SPA_APP_NAME = "NOMI Web"
$env:LOGTO_SPA_REDIRECT_URI = "https://nas.local:8443/api/auth/callback"
$env:LOGTO_SPA_POST_LOGOUT_URI = "https://nas.local:8443/login"
$env:LOGTO_EMAIL_CONNECTOR_ENDPOINT = "http://mail-relay:4318/logto-email"
node scripts/provision-logto.mjs
```

记录输出的 SPA `client id`（非敏感），然后在 NAS 上编辑 `.env`：

```dotenv
LOGTO_ENDPOINT=https://nas.local:8444
LOGTO_ADMIN_ENDPOINT=https://nas.local:8445
NOMI_OIDC_CLIENT_ID=<provision 输出的 client id>
```

```bash
docker compose up -d logto frontend   # 重建容器以加载最终端点与 client id
```

### 登录体验与邮件

- 登录 `https://nas.local:8445` 进入 Logto 管理控制台（浏览器接受自签证书）：
  - **Sign-in experience**：注册标识 `Email` + 邮箱验证码；登录 `Email + Password`；
    忘记密码 `Email verification code`（与开发脚本
    `scripts/configure-logto-dev-experience.mjs --show` 展示的目标一致）。
  - **Connectors → Email**：provision 脚本会创建指向 `http://mail-relay:4318/logto-email`
    的 HTTP Email connector；`mail-relay` 容器（`mail_relay.py`，仅 Docker 内网）
    把 Logto 的验证码邮件经 `.env` 中的 SMTP 设置发出。在 `.env` 填写
    `SMTP_HOST`、`SMTP_PORT`（默认 587）、`SMTP_SECURITY`（`starttls`/`ssl`/`none`）、
    `SMTP_USERNAME`、`SMTP_PASSWORD`、`SMTP_FROM`、`SMTP_FROM_NAME` 后执行
    `docker compose up -d mail-relay`。**未配置 SMTP 前，新用户无法完成邮箱验证，
    自助创建企业会被后端 403 `verified_email_required` 拒绝**；登录/只读工作台仍可用。
  - Custom JWT claims（`email`/`email_verified`/`name`）已由 provision 脚本写入，
    不要在控制台清除；`email_verified` 仅在用户主邮箱通过验证后为 `true`。
- 首位平台管理员：先在 `https://nas.local:8443` 正常注册并完成邮箱验证（至少登录一次，
  使 `user_account` 行创建），然后由运维在 NAS 上执行线下受控 SQL
  （`backend/scripts/bootstrap_platform_admin.sql`，要求目标与授权账号均为 active，
  授予 `platform_admin` 并写入 `platform_access.bootstrap_platform_admin` 审计）：

  ```bash
  cd /vol2/nomi/deployment/fnos
  docker compose exec -T postgres sh -c \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    -v identity_provider=logto \
    -v subject_id='<Logto 用户 sub>' \
    -v assigned_by_id='<user_account.id>' \
    < ../../backend/scripts/bootstrap_platform_admin.sql
  ```

  其中 `subject_id` 与 `user_account.id` 可由只读查询获得：
  `SELECT id, subject_id, email FROM user_account WHERE email = '<管理员邮箱>';`。
  迁移只创建平台角色/权限，不会自动给任何账号授权；之后可在 `/platform-admin` 使用。

## 6. 备份与恢复

```bash
./backup.sh
```

产物在 `backups/`：`nomi-<时间戳>.dump`（业务库）、`logto-<时间戳>.dump`（Logto
库）、`uploads-<时间戳>.tar.gz` 与 `.sha256`。建议通过 fnOS 计划任务定时执行并
同步到第二存储池或异地。

恢复（会覆盖现有数据，先停 API/frontend）：

```bash
docker compose stop frontend api
docker compose exec -T postgres sh -c \
  'pg_restore --clean --if-exists --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' \
  < backups/nomi-<时间戳>.dump
docker compose exec -T logto-postgres sh -c \
  'pg_restore --clean --if-exists --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' \
  < backups/logto-<时间戳>.dump
tar -xzf backups/uploads-<时间戳>.tar.gz -C data
chown -R 10001:10001 data/uploads
docker compose up -d
```

恢复后重新执行 `docker compose up -d db-grants`（若涉及 schema 变更）并确认
`api` 以 `nomi_runtime` 正常启动。

## 7. 升级与回滚

```bash
cd /vol2/nomi && git pull
cd deployment/fnos && docker compose up -d --build
```

- `migrate` 以 `nomi_migration` 执行增量迁移，Alembic 只前进不回退；升级前先
  `./backup.sh`。
- 回滚：保留旧代码目录/镜像 tag 与升级前备份；需要时用备份恢复数据库后切回旧
  版本。从旧开发部署升级时保留的旧数据卷（如 `nomi_postgres_data`）与旧目录
  （`/vol2/nomi-legacy-<日期>`）可用于回退。

## 8. 安全与已知边界

- 数据库端口仅绑定 `127.0.0.1`；`api`/Logto 调试端口仅绑定 `127.0.0.1`，仅
  Caddy `8443-8445` 对局域网开放；不要将任何端口直接映射到公网，外部访问用
  VPN 或受控反向代理。
- `.env`、`.env.logto-admin` 权限 600，不入库；`Caddyfile` 使用内部 CA 自签证书，
  仅适用于受控局域网；公网部署须换成可信证书并复核代理头信任边界
  （`NOMI_TRUST_PROXY_HEADERS=true`、`NOMI_PUBLIC_ORIGINS`）。
- 附件扫描器（`SUPPLIER_SCANNER_*`）未配置时上传可写入但下载按设计 fail-closed
  拒绝（403）；需接入可信扫描服务后才可开放下载。
- 通用企业上传生命周期、对象存储、独立文件上传/版本替换尚未实现（见 Issue #7）；
  NOMI Taxonomy V1 seed 不会在部署时自动应用（`seed_nomi_taxonomy_v1.py --apply`
  在生产 `APP_ENV` 下默认拒绝，需单独授权与操作）。
- Logto OSS 版页面保留 “Powered by Logto” 标识；管理员密码只保存在 NAS 的
  `.env.logto-admin`（0600），请尽快登录控制台修改并妥善保管。

## 9. 常见问题

| 现象 | 处理 |
|---|---|
| `docker compose up` 提示缺少 `*_PASSWORD` | 未运行 `./bootstrap-env.sh` 或 `.env` 未填写 |
| `migrate` 失败（旧数据卷） | 旧库表归 `POSTGRES_USER` 所有，`nomi_migration` 无权限；使用新卷名（`NOMI_PG_VOLUME=...`）或先转移对象所有权 |
| `db-grants` 报 runtime 权限残留 | 不要手工给 `nomi_runtime` 授权；按脚本报错清理后重跑 |
| 登录跳转 `oidc_not_configured` | `.env` 中 OIDC 变量未填或未重建 `frontend` |
| 登录后回跳 `invalid_identity_token` / 401 | `OIDC_ISSUER` / `NOMI_OIDC_ISSUER` 与 Logto 最终 `LOGTO_ENDPOINT` 不一致；确认已用最终 HTTPS 端点重建 `logto` 与 `frontend` |
| 创建企业 403 `verified_email_required` | 用户邮箱未验证（Logto 未配置可用邮件连接器或未完成验证码） |
| 浏览器提示证书不受信任 | Caddy 内部 CA 自签证书，信任或导入 `root.crt` |
| 附件下载 403/denied | 扫描器未配置，属 fail-closed 预期 |
| 8443/8444/8445 被占用 | 修改 `Caddyfile` 与 compose 端口映射，并同步 `.env` 中所有公开 URL |
