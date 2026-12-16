#!/bin/sh
# 首次部署时在 deployment/fnos 目录生成 .env 与 .env.logto-admin（权限 600）。
#
# - 已有 .env 时拒绝覆盖。
# - 可复用旧部署的 POSTGRES_PASSWORD：NOMI_LEGACY_ENV=/path/to/old/.env ./bootstrap-env.sh
# - 其余密钥使用 `openssl rand -hex 16`（仅字母数字，避免破坏 DATABASE_URL / DB_URL）。
# - 输出只包含生成的变量个数，不打印任何密钥值。
set -eu
cd "$(dirname "$0")"

if [ -f .env ]; then
  echo ".env 已存在，拒绝覆盖；如需重建请先手动备份并删除 .env" >&2
  exit 1
fi

PUBLIC_HOST="${NOMI_PUBLIC_HOST:-192.168.100.133}"
PG_VOLUME="${NOMI_PG_VOLUME:-nomi_prod_postgres_data}"
LEGACY_ENV="${NOMI_LEGACY_ENV:-}"
rand() {
  openssl rand -hex 16
}

PG_PW=""
if [ -n "$LEGACY_ENV" ] && [ -f "$LEGACY_ENV" ]; then
  PG_PW=$(grep '^POSTGRES_PASSWORD=' "$LEGACY_ENV" | cut -d= -f2- || true)
fi
[ -n "$PG_PW" ] || PG_PW=$(rand)
MIG_PW=$(rand)
RUN_PW=$(rand)
LOGTO_DB_PW=$(rand)
LOGTO_ADMIN_PW=$(rand)

umask 077
cat > .env <<ENVEOF
NOMI_PUBLIC_HOST=${PUBLIC_HOST}
CADDY_BIND=0.0.0.0
POSTGRES_PASSWORD=${PG_PW}
POSTGRES_DB=nomi
POSTGRES_USER=nomi
POSTGRES_PORT=55432
NOMI_PG_VOLUME=${PG_VOLUME}
NOMI_MIGRATION_PASSWORD=${MIG_PW}
NOMI_RUNTIME_PASSWORD=${RUN_PW}
APP_ENV=production
APP_NAME=Nomi Supplier Platform API
API_PORT=8000
CORS_ORIGINS=[]
LOGTO_DB_NAME=logto
LOGTO_DB_USER=logto
LOGTO_DB_PASSWORD=${LOGTO_DB_PW}
LOGTO_IMAGE_TAG=1.40.1
# 首次 provisioning 时使用 NAS 回环 + SSH 隧道端点；完成后改为公开 HTTPS 端点。
LOGTO_ENDPOINT=http://127.0.0.1:3301
LOGTO_ADMIN_ENDPOINT=http://127.0.0.1:3302
SMTP_HOST=
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=
SMTP_FROM_NAME=NOMI
LOGTO_EMAIL_AUTHORIZATION=
OIDC_PROVIDER_ID=logto
OIDC_ISSUER=https://${PUBLIC_HOST}:8444/oidc
OIDC_AUDIENCE=https://${PUBLIC_HOST}:8443/api/v1
OIDC_JWKS_URL=http://logto:3001/oidc/jwks
OIDC_SIGNING_ALGORITHMS=["RS256","ES256","ES384","PS256"]
NOMI_OIDC_AUTHORIZATION_ENDPOINT=https://${PUBLIC_HOST}:8444/oidc/auth
NOMI_OIDC_END_SESSION_ENDPOINT=https://${PUBLIC_HOST}:8444/oidc/session/end
NOMI_OIDC_CLIENT_ID=pending-provisioning
NOMI_OIDC_ISSUER=https://${PUBLIC_HOST}:8444/oidc
NOMI_OIDC_REDIRECT_URI=https://${PUBLIC_HOST}:8443/api/auth/callback
NOMI_OIDC_POST_LOGOUT_REDIRECT_URI=https://${PUBLIC_HOST}:8443/login
NOMI_OIDC_SCOPE=openid profile email access
NOMI_OIDC_RESOURCE=https://${PUBLIC_HOST}:8443/api/v1
NOMI_OIDC_TOKEN_ENDPOINT=http://logto:3001/oidc/token
NOMI_OIDC_JWKS_URL=http://logto:3001/oidc/jwks
NOMI_PUBLIC_ORIGINS=https://${PUBLIC_HOST}:8443
NOMI_TRUST_PROXY_HEADERS=true
SUPPLIER_ATTACHMENT_MAX_BYTES=20971520
SUPPLIER_UPLOAD_INTENT_TTL_SECONDS=600
SUPPLIER_SCANNER_PROVIDER_ID=
SUPPLIER_SCANNER_WEBHOOK_SECRET=
NPM_REGISTRY=https://registry.npmjs.org
NOMI_DATA_DIR=./data
TZ=Asia/Shanghai
ENVEOF

cat > .env.logto-admin <<ADMEOF
LOGTO_ADMIN_USERNAME=admin
LOGTO_ADMIN_PASSWORD=${LOGTO_ADMIN_PW}
ADMEOF

chmod 600 .env .env.logto-admin
echo "已生成 .env 与 .env.logto-admin（权限 600，内容不打印）"
