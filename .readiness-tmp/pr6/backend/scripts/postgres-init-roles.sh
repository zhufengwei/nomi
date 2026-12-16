#!/bin/sh
# PostgreSQL init: separate bootstrap, migration and runtime roles.
#
# The official postgres image creates POSTGRES_USER as the database
# superuser. That credential is used only for initialization. The API must
# connect as NOMI_RUNTIME_USER, and Alembic runs as NOMI_MIGRATION_USER.
#
# Runs under /bin/sh in postgres:16-alpine; keep this file POSIX sh only.
# Existing roles keep their password and grants: rerunning is idempotent and
# does not rotate credentials. Their safety attributes are converged on every
# run (OWN-033), so a pre-existing hostile role cannot keep SUPERUSER,
# CREATEROLE or BYPASSRLS.
#
# Role names must be distinct. The grant script that runs after migrations
# (grant_runtime_role.sql) is fixed to nomi_runtime / nomi_migration; alternate
# names are accepted only with NOMI_ROLE_BOOTSTRAP_ONLY=1 for isolated
# bootstrap tests.
set -eu

: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${NOMI_RUNTIME_PASSWORD:?NOMI_RUNTIME_PASSWORD is required}"
: "${NOMI_MIGRATION_PASSWORD:?NOMI_MIGRATION_PASSWORD is required}"

RUNTIME_USER="${NOMI_RUNTIME_USER:-nomi_runtime}"
MIGRATION_USER="${NOMI_MIGRATION_USER:-nomi_migration}"

# The postgres image exposes the superuser password as POSTGRES_PASSWORD;
# psql reads PGPASSWORD.
export PGPASSWORD="${PGPASSWORD:-${POSTGRES_PASSWORD:-}}"

for name in "$RUNTIME_USER" "$MIGRATION_USER"; do
    if ! printf '%s' "$name" | grep -Eq '^[a-z_][a-z0-9_]*$'; then
        echo "invalid role name: $name" >&2
        exit 1
    fi
done

# The three principals must stay distinct. If they collide, the ALTER ROLE
# convergence below would fight itself and could even leave the API runtime as
# NOLOGIN (for example runtime = nomi_maintenance).
if [ "$RUNTIME_USER" = "$MIGRATION_USER" ] \
   || [ "$RUNTIME_USER" = "nomi_maintenance" ] \
   || [ "$MIGRATION_USER" = "nomi_maintenance" ]; then
    echo "runtime, migration and maintenance roles must have distinct names" >&2
    exit 1
fi

# grant_runtime_role.sql grants the fixed nomi_runtime / nomi_migration names.
# Custom names are only a bootstrap test facility (the CI fresh-cluster case);
# require an explicit opt-in so a real deployment cannot create principals that
# the grant script would never authorize.
if [ "$RUNTIME_USER" != "nomi_runtime" ] \
   || [ "$MIGRATION_USER" != "nomi_migration" ]; then
    if [ "${NOMI_ROLE_BOOTSTRAP_ONLY:-}" != "1" ]; then
        echo "custom runtime/migration role names require NOMI_ROLE_BOOTSTRAP_ONLY=1 (isolated bootstrap tests only);" >&2
        echo "grant_runtime_role.sql is fixed to nomi_runtime and nomi_migration." >&2
        exit 1
    fi
fi

psql -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    -v db="$POSTGRES_DB" \
    -v runtime_user="$RUNTIME_USER" \
    -v runtime_password="$NOMI_RUNTIME_PASSWORD" \
    -v migration_user="$MIGRATION_USER" \
    -v migration_password="$NOMI_MIGRATION_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE '
    'NOREPLICATION NOBYPASSRLS',
    :'migration_user', :'migration_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'migration_user')
\gexec

SELECT format(
    'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE '
    'NOREPLICATION NOBYPASSRLS',
    :'runtime_user', :'runtime_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'runtime_user')
\gexec

SELECT format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
              'NOREPLICATION NOBYPASSRLS', 'nomi_maintenance')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nomi_maintenance')
\gexec

-- OWN-033: CREATE-if-absent only secures a fresh cluster. A persistent volume
-- can already contain these names with SUPERUSER / CREATEROLE / BYPASSRLS or a
-- LOGIN maintenance role, and the API would keep using that principal. Converge
-- the attributes unconditionally. No PASSWORD clause is used for existing
-- roles, so credentials are preserved; a fresh role keeps the password set
-- above. ALTER ROLE with ON_ERROR_STOP makes an unconverged role fail closed.
ALTER ROLE :"migration_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE :"runtime_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE nomi_maintenance NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;

GRANT CONNECT ON DATABASE :"db" TO :"runtime_user", :"migration_user";
GRANT USAGE, CREATE ON SCHEMA public TO :"migration_user";
-- OWN-044: converge schema CREATE. A persistent volume can still carry the
-- pre-PG15 default (CREATE on public to PUBLIC) or an explicit runtime grant;
-- effective CREATE on a schema lets the API install objects in it. Migration
-- keeps the explicit CREATE granted above. Other business schemas are not
-- rewritten blindly: grant_runtime_role.sql fails closed if runtime still has
-- effective CREATE on any non-system schema.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM :"runtime_user";
GRANT USAGE ON SCHEMA public TO :"runtime_user";

-- Objects created by future migrations remain reachable by the runtime role,
-- but the runtime role never owns them. Default table DML is intentionally NOT
-- granted here: grant_runtime_role.sql grants it per object after migrations,
-- so protected tables cannot be re-opened by a blanket default.
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES FROM :"runtime_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    GRANT SELECT ON TABLES TO :"runtime_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"runtime_user";
SQL
