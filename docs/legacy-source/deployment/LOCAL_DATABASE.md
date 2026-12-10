# GNB local database deployment

This repository currently provides the GNB database schema and a local PostgreSQL deployment. It does not yet contain a complete application/API deployment.

## Requirements

- Docker Desktop (Windows/macOS) or Docker Engine + Docker Compose plugin (Linux)
- Git

## Start locally

1. Clone the repository and enter its directory.
2. Copy `.env.example` to `.env` and change `POSTGRES_PASSWORD`.
3. Start PostgreSQL:

```bash
docker compose up -d
```

On the first start with an empty Docker volume, the **main local Compose** automatically executes only the two base files below, in order:

1. `docs/database/001_enterprise_factory_base.sql`
2. `docs/database/002_product_catalog.sql`

This main Compose file has deliberately not been changed to load the later extension SQL. It therefore does **not** create the complete 84-table schema.

Check readiness:

```bash
docker compose ps
docker compose logs postgres
```

Connection defaults (unless changed in `.env`):

- Host: `localhost`
- Port: `5432`
- Database: `gnb`
- User: `gnb`

## Important initialization behavior

PostgreSQL's `docker-entrypoint-initdb.d` scripts run only when the data directory is empty. Restarting the container will not re-run migrations. Editing a SQL file after first initialization will not update an existing database; use a versioned migration process for future schema changes.

To intentionally rebuild a disposable local database from scratch, run:

```bash
docker compose down -v
docker compose up -d
```

**Warning:** `docker compose down -v` permanently deletes the local database volume and all data in it. Do not run it if the database contains information you need.

## Full-schema validation (separate disposable environment)

The complete four-file schema (001–004) is tested separately by `docker-compose.schema-test.yml` and GitHub Actions. The successful PostgreSQL 16 CI run is [48081069899](https://github.com/zhufengwei/GNB/actions/runs/48081069899). The local schema-test Compose uses port `55432` and a dedicated named volume; it is separate from the main `gnb_postgres_data` volume. Use it only as a disposable schema test, not as the application or production database.

## Current scope and limitations

- This starts PostgreSQL and initializes only the base enterprise/factory and product schema (001–002), not all 84 tables.
- It does not yet deploy the FastAPI backend, frontend, login, file upload service, or AI image search.
- Uploaded product/document files are not yet configured; only the database is deployed.
- The current SQL files are the initial schema bootstrap. Before production use, add versioned Alembic migrations, backup/restore procedures, authorization/RLS policies, and integration tests.
