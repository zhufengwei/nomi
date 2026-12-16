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

- `migrate` 以 `nomi_migration` 执行增量迁移（当前 head `0032_file_version_lifecycle`），Alembic 只前进不回退；升级前先 `./backup.sh`（业务库 + 上传目录）。
- 迁移 0032（文件版本替换）为向前兼容迁移：为 `upload_session` 增加可空 `target_file_asset_id` 与 `enterprise_file_version` purpose/目标约束，新增 `nomi_guard_upload_session_target` 与 `nomi_guard_upload_session_update`（SECURITY INVOKER，修复 runtime 通过 SECURITY DEFINER 完成函数更新 `consumed_*` 被旧 `session_user` guard 误拒）触发器函数并更新 `nomi_complete_upload_session` 以追加不可变版本；不改写 0031 已有数据，升级后同样需运行 `db-grants`。
- 迁移 0031（企业通用上传生命周期）为向前兼容迁移：
  - 升级前会回填 `file_asset.owner_enterprise_id`、`file_asset_version` 原始名/检测 MIME 与 `file_asset_version_scan_state`；
  - 若同一版本存在冲突的旧附件状态/元数据，或同一企业资产存在多个候选企业归属，迁移直接失败、不静默猜测；先按报错清理冲突并重新备份；
  - 升级后必须运行 `db-grants`（compose 自动执行）；脚本会收紧 runtime 对 `file_asset`/`file_asset_version`/`supplier_application_attachment`/`supplier_attachment_scan_job` 的直写并校验受控函数 EXECUTE 边界。
- 回滚：保留旧代码目录/镜像 tag 与升级前备份；需要时用备份恢复数据库后切回旧版本。迁移 0032 提供结构性 `alembic downgrade 0031_enterprise_upload_lifecycle`，但若存在任何 `enterprise_file_version` 上传会话会 fail-closed 拒绝；迁移 0031 虽提供结构性 `alembic downgrade 0030_self_service_enterprise`，但若已存在无附件（版本级）扫描任务会 fail-closed 拒绝，且降级会删除 `upload_session` 与 canonical 扫描状态数据；生产回退优先用升级前备份 `pg_restore` 或经审查的前向修复迁移，恢复/降级后重新执行 `db-grants` 并确认 runtime 启动。本分支只在隔离 PG16 测试库验证升级/降级，未在真实部署/NAS 执行迁移。

## 8. 安全与已知边界

- 数据库端口仅绑定 `127.0.0.1`；`api`/Logto 调试端口仅绑定 `127.0.0.1`，仅
  Caddy `8443-8445` 对局域网开放；不要将任何端口直接映射到公网，外部访问用
  VPN 或受控反向代理。
- `.env`、`.env.logto-admin` 权限 600，不入库；`Caddyfile` 使用内部 CA 自签证书，
  仅适用于受控局域网；公网部署须换成可信证书并复核代理头信任边界
  （`NOMI_TRUST_PROXY_HEADERS=true`、`NOMI_PUBLIC_ORIGINS`）。
- 通用企业上传生命周期（迁移 0031）与文件版本替换（迁移 0032）已实现：产品图片与文件中心上传不再要求
  `supplier_application`，复用统一 `file_asset`/`file_asset_version` 与既有扫描任务/回调
  系统，canonical 扫描状态为 `file_asset_version_scan_state`；旧供应商申请附件路径保留；
  文件中心可对同一 `file_asset` 上传不可变新版本，新版本独立扫描，旧版本保留不改写。
- **对象存储适配器已实现，默认仍使用本地私有目录**：`PRIVATE_STORAGE_BACKEND=local`
  使用 `data/uploads`；可选 `PRIVATE_STORAGE_BACKEND=s3` 接入 S3 兼容私有对象存储
  （默认不启用、未在真实 S3/MinIO/NAS 环境验证，不会自动创建 bucket 或迁移旧对象）。
  NOMI Taxonomy V1 seed 不会在部署时自动应用
  （`seed_nomi_taxonomy_v1.py --apply` 在生产 `APP_ENV` 下默认拒绝，需单独授权与操作）。
- Logto OSS 版页面保留 “Powered by Logto” 标识；管理员密码只保存在 NAS 的
  `.env.logto-admin`（0600），请尽快登录控制台修改并妥善保管。

### 上传与扫描器（dispatcher/provider）配置（fail-closed）

- 默认 `docker compose up -d --build` **不会启动** `clamav` / `scanner-worker`（它们位于
  `scanner` profile）；API 默认扫描器仍为 `UnavailableMalwareScanner`。只要未配置真实
  provider 并启动 worker，上传后保持 `pending/unavailable`，绑定/下载 fail-closed：
  **在真实环境验证前不得宣称产品图片、文件中心或附件扫描已生产可用**。
- 本仓库已实现可选扫描组件：
  - `backend/app/storage/clamav.py`：ClamAV `clamd` TCP `zINSTREAM` 适配器，边流式发送
    边计算 SHA-256；只有 clamd 返回 `OK` 且摘要匹配才返回 `clean`，超时/连接失败/
    协议错误/超长/摘要不符一律返回非 clean。
  - `backend/app/storage/scanner_worker.py`：通过受控 `claim_scan_jobs` 领取租约任务，
    经统一存储工厂读取不可变对象（local 为只读挂载；s3 为只读存储包装），扫描后以签名回调
    `POST /api/v1/internal/scanner/{provider_id}/callback` 提交判定；回调投递失败调用
    `release_scan_job_dispatch_failure` 做有界重试；不直接写扫描状态表，不伪造 clean。
- `.env` 关键变量：
  - `SUPPLIER_SCANNER_PROVIDER_ID`：留空或 `unavailable` 表示没有真实扫描器（不创建
    scan job）。启用时填写受控 provider 标识（例如 `clamav-local`），必须与回调路径一致。
  - `SUPPLIER_SCANNER_WEBHOOK_SECRET`：回调 HMAC 密钥，至少 32 字节随机值；未配置或
    过短时回调路由返回 404。可用 `openssl rand -hex 32` 生成，不要提交到仓库。
  - `SUPPLIER_SCANNER_CALLBACK_BASE_URL`：worker 访问 API 的回调根地址，compose 内默认
    `http://api:8000/api/v1/internal/scanner`。
  - `SUPPLIER_SCANNER_CLAMAV_HOST` / `SUPPLIER_SCANNER_CLAMAV_PORT` / `..._TIMEOUT_SECONDS`
    ：clamd 内网地址与超时（compose 内默认 `clamav:3310`、30s）。
  - `SUPPLIER_SCANNER_WORKER_BATCH_SIZE`（默认 1）、`..._LEASE_SECONDS`（默认 90）、
    `..._MAX_DISPATCH_ATTEMPTS`（默认 5）、`..._POLL_INTERVAL_SECONDS`（默认 5）、
    `SUPPLIER_SCANNER_CALLBACK_TIMEOUT_SECONDS`（默认 15）。同一批任务顺序处理且共享
    租约；worker 启动时强制校验 `LEASE_SECONDS >= BATCH_SIZE × (CLAMAV_TIMEOUT_SECONDS
    + CALLBACK_TIMEOUT_SECONDS) + 15`，不满足则 fail-fast 拒绝启动（默认 batch=1 时不
    会触发）。
  - `CLAMAV_IMAGE`：compose 可选 clamav 服务镜像，示例默认 `clamav/clamav:stable`；
    生产前应固定并验证具体 tag/digest。ClamAV 首次启动需下载/更新病毒库，NAS 资源与
    离线更新策略需现场确认（本分支未在 NAS 实际启动验证）。
- 启用步骤（需要运维明确授权；本分支未在 NAS 执行）：
  1. 先完成 `./backup.sh` 与 `docker compose up -d --build`（迁移 0031 + db-grants）；
  2. 在 `.env` 配置 `SUPPLIER_SCANNER_PROVIDER_ID`、`SUPPLIER_SCANNER_WEBHOOK_SECRET`
     （以及按需固定 `CLAMAV_IMAGE` / 调整上述参数）；
  3. 运行 `docker compose --profile scanner up -d --build clamav scanner-worker`，等待
     `clamav` 健康与 `scanner-worker` 启动日志正常；
  4. 检查 `docker compose --profile scanner ps` 与 worker 日志，并确认容器内 clamd 3310
     未发布到宿主机（compose 未配置 ports）；用隔离测试数据或经授权的小文件验证
     scan job 领取 → clamd 扫描 → 签名回调 → canonical `clean/available` / 下载；
  5. 关闭/回滚：停止 `scanner-worker` 与 `clamav`；保持 provider 配置时新任务可留在
     pending（fail-closed），不会伪造 clean；不要把 provider id/secret 与真实回调地址
     写入仓库。
- `backend/scripts/dispatch_browser_e2e_scan.py` 仅用于隔离 E2E 测试（要求
  `NOMI_E2E_SCANNER_TEST_ONLY=1` 且限制回环地址），禁止在生产部署运行。
- 测试范围：`backend/tests/test_clamav_scanner.py`（回环 fake clamd 协议/超时/摘要/
  超长）与 `backend/tests/test_scanner_worker.py`（PG16 + 真实 FastAPI 回调路由的
  clean/malicious/error、摘要/对象缺失、回调失败有界重试、legacy 附件任务）；未包含
  真实 ClamAV 病毒库或 NAS 部署验证。
- 详细 API/状态机/回滚说明见 `docs/product/ENTERPRISE_UPLOAD_LIFECYCLE_API_V1.md`。

### 私有对象存储（local / S3 兼容后端）

- 实现：`backend/app/storage/base.py`（存储协议/对象 key 校验）、`local.py`（默认本地
  适配器）、`s3.py`（S3 兼容适配器）、`factory.py`（后端选择与配置校验）。API 上传/
  读取/清理与 scanner worker 均通过 `get_private_storage()`，`storage_key` 语义不变，
  **不需要新迁移或新增数据库权限**。
- 默认 `PRIVATE_STORAGE_BACKEND=local`，继续使用 `data/uploads`，现有部署行为不变；
  scanner worker 仍只读挂载该目录。
- 可选 `PRIVATE_STORAGE_BACKEND=s3`（仅配置项；本分支未在真实 S3/MinIO/NAS 启用）：
  - 必填：`PRIVATE_STORAGE_S3_ENDPOINT_URL`（http/https origin，不含凭据/路径）、
    `PRIVATE_STORAGE_S3_BUCKET`、`PRIVATE_STORAGE_S3_REGION`、
    `PRIVATE_STORAGE_S3_ACCESS_KEY_ID`、`PRIVATE_STORAGE_S3_SECRET_ACCESS_KEY`；
    可选 `PRIVATE_STORAGE_S3_ADDRESSING_STYLE`（默认 `path`）、
    `PRIVATE_STORAGE_S3_TIMEOUT_SECONDS`（默认 30）。
  - 配置在 API 启动与 worker 启动时校验；选择 `s3` 但配置缺失/非法时 fail-fast 拒绝
    启动，**不会静默回退到本地目录**。
  - 适配器使用条件写入 `If-None-Match: *` 保证 key 不可覆盖（已存在返回冲突而非覆盖），
    并在 PutObject 发送 `x-amz-checksum-sha256`；不支持这些语义的 S3 兼容服务会失败
    （fail-closed）。bucket 必须由运维预先创建并保持私有：禁止匿名读、公共 ACL、
    公共 bucket policy 或公开 CDN 源；外部 endpoint 必须使用 TLS；凭证仅放部署 secrets，
    不要写入仓库或日志。scanner worker 代码层只读，运维侧应为其使用只读权限凭证/策略。
  - 从 `local` 切换到 `s3` 不会自动迁移对象：必须先按既有 `storage_key` 复制
    `data/uploads` 中所有被引用的不可变对象到目标 bucket 并校验 SHA-256，确认完整后
    再切换 `PRIVATE_STORAGE_BACKEND` 并重建 `api`/`scanner-worker`；未完成迁移前不得
    仅改配置，否则已上传对象将不可读取（fail-closed，不泄露/不伪造内容）。
  - 当前不含对象生命周期清理/保留策略、bucket 自动创建、跨后端自动迁移或签名 URL；
    下载仍经受控 API 流式代理。
- 测试：`backend/tests/test_private_object_storage.py` 覆盖配置校验、local/S3 只读
  边界、key 校验、条件写入/摘要/AccessDenied/连接失败错误映射，以及通过回环
  fake S3 HTTP 服务驱动真实 boto3 客户端完成 put/open/exists/delete/防覆盖；未连接
  真实 MinIO/AWS S3，也未在 NAS 部署验证。

## 9. 常见问题

| 现象 | 处理 |
|---|---|
| `docker compose up` 提示缺少 `*_PASSWORD` | 未运行 `./bootstrap-env.sh` 或 `.env` 未填写 |
| `migrate` 失败（旧数据卷） | 旧库表归 `POSTGRES_USER` 所有，`nomi_migration` 无权限；使用新卷名（`NOMI_PG_VOLUME=...`）或先转移对象所有权 |
| `migrate` 失败（0031 回填冲突） | 按报错检查旧附件同版本状态/元数据冲突或资产多企业归属冲突；清理并重新备份后再升级 |
| `db-grants` 报 runtime 权限残留/函数 EXECUTE 不符 | 不要手工给 `nomi_runtime` 授权；按脚本报错清理后重跑 |
| 登录跳转 `oidc_not_configured` | `.env` 中 OIDC 变量未填或未重建 `frontend` |
| 登录后回跳 `invalid_identity_token` / 401 | `OIDC_ISSUER` / `NOMI_OIDC_ISSUER` 与 Logto 最终 `LOGTO_ENDPOINT` 不一致；确认已用最终 HTTPS 端点重建 `logto` 与 `frontend` |
| 创建企业 403 `verified_email_required` | 用户邮箱未验证（Logto 未配置可用邮件连接器或未完成验证码） |
| 浏览器提示证书不受信任 | Caddy 内部 CA 自签证书，信任或导入 `root.crt` |
| 上传成功但图片绑定 409 / 文件下载被拒 | 扫描器未配置/worker 未启动或扫描尚未 clean（fail-closed 预期）；配置 provider + 启动 `--profile scanner` 并确认回调完成 |
| `scanner-worker` 启动即退出 / 日志 `SUPPLIER_SCANNER_PROVIDER_ID` 或 secret 错误 | 未配置或过短的 provider id / webhook secret；补齐 `.env` 后重建 worker；未配置时不要强制启动，API 保持 fail-closed |
| `api`/`scanner-worker` 启动报 `PRIVATE_STORAGE_*` 配置错误 | `PRIVATE_STORAGE_BACKEND=s3` 时 endpoint/bucket/region/凭证/address style 缺失或非法；补齐 `.env` 后重建服务（不会回退 local） |
| S3 模式下上传失败/下载 404 | 检查 bucket 私有配置、凭证权限、endpoint 连通性、服务是否支持 `If-None-Match: *` 与 SHA-256 checksum，以及旧对象是否已从 local 完整迁移；失败保持 fail-closed |
| 8443/8444/8445 被占用 | 修改 `Caddyfile` 与 compose 端口映射，并同步 `.env` 中所有公开 URL |
