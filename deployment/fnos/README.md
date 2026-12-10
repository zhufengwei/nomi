# 部署到飞牛 fnOS（Linux NAS）

本目录提供一套面向 fnOS 的 Docker Compose 部署文件。与仓库根目录的开发用
`docker-compose.yml` 相比，这里做了 NAS 需要的调整：

- PostgreSQL 端口只绑定 `127.0.0.1`，不对局域网开放；
- 附件目录挂载到宿主机，容器重建不丢文件；
- 强制要求填写数据库密码；
- 日志轮转，避免 NAS 磁盘被容器日志占满；
- 数据库卷固定命名，项目目录改名不丢数据。

> 现状说明：正式前端尚未迁入、OIDC 与恶意扫描器未配置。按本文件部署后，
> 可用的是健康检查和 API 调试；登录、附件下载需要进一步配置。

## 目录内容

| 文件 | 用途 |
|---|---|
| `docker-compose.yml` | API + PostgreSQL 16 + Next.js 前端 |
| `frontend.Dockerfile` | 前端生产镜像（构建上下文为仓库根） |
| `.env.example` | 环境变量模板 |
| `backup.sh` | 数据库 + 附件备份 |

## 前置条件

- fnOS 已开启 SSH（控制面板 → 终端与 SSH），或可使用应用中心的 Docker 管理；
- 系统架构为 x86_64（`uname -m` 输出 `x86_64`），内存建议 ≥ 2GB；
- 能访问 Docker Hub（拉取 `postgres:16-alpine` 和 `python:3.13-slim`），
  网络受限时先配置镜像加速。

## 1. 放置代码

把整个仓库放到存储池，例如（实际路径以 fnOS 文件管理为准）：

```bash
mkdir -p /vol1/1000/docker
cd /vol1/1000/docker
git clone https://github.com/zhufengwei/nomi.git
cd nomi/deployment/fnos
```

没有 git 时，在本机打包仓库上传后解压到同一路径即可。Compose 默认以
`../../backend` 为构建上下文，整仓齐全才能构建；只上传本目录时，需要在
`.env` 中设置 `NOMI_BACKEND_DIR` 指向后端目录。

## 2. 配置环境变量

```bash
cp .env.example .env
chmod 600 .env
tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 32; echo
```

把上面命令生成的 32 位密码填入 `.env` 的 `POSTGRES_PASSWORD=`。
密码只用字母和数字，避免 `@`、`:`、`/` 等字符破坏 `DATABASE_URL`。

其余变量：

- `API_PORT`：默认 8000，确认 NAS 上未被占用（`ss -lntp | grep 8000`）；
- `FRONTEND_PORT`：前端默认 3000；
- `POSTGRES_PORT`：默认 55432，避开 NAS（如飞牛）自带的 PostgreSQL 5432，只绑定 `127.0.0.1`；
- `NOMI_DATA_DIR`：附件目录，默认 `./data`，建议放到存储池上的固定路径；
- `CORS_ORIGINS`：浏览器直连 API 时的来源白名单；使用自带前端时保持 `[]`；
- `OIDC_*` 与 `NOMI_OIDC_*`：身份提供方配置，见第 5 节；
- `TZ`：默认 `Asia/Shanghai`。

## 3. 准备附件目录权限

API 容器以 uid `10001` 运行，挂载目录必须由该用户可写：

```bash
mkdir -p data/uploads
sudo chown -R 10001:10001 data/uploads
chmod 700 data/uploads
```

若修改了 `NOMI_DATA_DIR`，对应路径同样处理。

## 4. 启动与验证

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f api
```

首次启动会拉取镜像、构建前端与 API，并自动执行 `alembic upgrade head`（约 88 张表），
需要几分钟。看到 `Uvicorn running` 且健康检查通过即可：

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/health/db
curl -I http://127.0.0.1:3000/login
```

局域网其他设备访问 `http://<NAS-IP>:8000/api/v1/health`。

## 5. 身份与扫描器（可选，但业务必需）

- **OIDC**：在 NAS 上或内网部署 Authentik / Keycloak，需要同时配置两套：
  后端 `OIDC_ISSUER`、`OIDC_AUDIENCE`、`OIDC_JWKS_URL`（校验 ID Token 签名与
  claims），以及前端 `NOMI_OIDC_AUTHORIZATION_ENDPOINT`、`NOMI_OIDC_TOKEN_ENDPOINT`、
  `NOMI_OIDC_CLIENT_ID`、`NOMI_OIDC_ISSUER`、`NOMI_OIDC_REDIRECT_URI`
  （授权码 + PKCE，回调地址必须与身份提供方登记的一致）。改完执行
  `docker compose up -d api frontend` 重启。未配置时业务接口返回 401/503、
  登录页无法完成登录，属预期。
- **恶意扫描器**：配置 `SUPPLIER_SCANNER_PROVIDER_ID` 与 webhook 密钥并接入
  扫描服务。未配置时上传可写入，但下载被拒绝（fail-closed），这是设计行为。

## 6. 远程访问

不要将 8000 端口直接暴露到公网。需要外部访问时，用 fnOS 自带的反向代理
指向 `http://127.0.0.1:8000`，配置 HTTPS 域名证书，并通过 OIDC 登录控制。

## 7. 备份与恢复

备份（数据库 dump + 附件 tar）：

```bash
chmod +x backup.sh   # 从 Windows 上传时可能丢失可执行位
./backup.sh
```

产物在 `backups/`，包含 `.sha256` 校验文件。建议通过 fnOS 计划任务定期执行，
并同步到第二个存储池或异地。

恢复（会覆盖现有数据，先停 API）：

```bash
docker compose stop api
docker compose exec -T postgres sh -c \
  'pg_restore --clean --if-exists --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' \
  < backups/nomi-<时间戳>.dump
docker compose start api
```

附件恢复：

```bash
tar -xzf backups/uploads-<时间戳>.tar.gz -C data
sudo chown -R 10001:10001 data/uploads
```

## 8. 升级与回滚

```bash
cd /vol1/1000/docker/nomi
git pull
cd deployment/fnos
docker compose up -d --build
```

Alembic 迁移只前进不回退。回滚到旧版本前，先用新版本备份，必要时用备份
恢复数据库后再切回旧代码。

## 9. 安全与限制

- 数据库端口仅 `127.0.0.1`，API 建议只在内网或反代之后；
- `.env` 权限 600，不提交真实密钥；
- 生产前仍需补齐：正式前端、OIDC、可信扫描器、对象存储、备份演练与监控；
- `prototype/` 是静态原型，不能作为正式前端对外发布。

## 10. 常见问题

| 现象 | 处理 |
|---|---|
| `POSTGRES_PASSWORD must be set` | `.env` 未填写密码 |
| `Permission denied` 写 `/app/var/private-uploads` | 宿主机目录没有 `chown 10001:10001` |
| `DATABASE_URL` 解析失败 | 密码含 `@`、`:`、`/`，改为字母数字 |
| 8000 端口被占用 | 改 `API_PORT`，并检查 `ss -lntp` |
| 5432 端口被占用 | 改 `POSTGRES_PORT`（模板已设 55432） |
| 拉取镜像慢或失败 | 配置镜像加速，或在他机 `docker save` 后导入 |
| 附件下载 403/denied | 扫描器未配置，属 fail-closed 预期 |
| 健康检查一直失败 | `docker compose logs api` 查看迁移或数据库连接错误 |
