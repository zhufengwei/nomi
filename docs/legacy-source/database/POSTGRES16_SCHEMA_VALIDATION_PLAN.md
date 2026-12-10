# PostgreSQL 16 schema validation

## Purpose and safety boundary

This is an isolated validation environment for the Nomi supplier enrollment schema. It is not the application database and must never be pointed at production data.

- Database: `nomi_schema_test`
- Local port: `55432`
- Compose project/service: isolated PostgreSQL 16
- Named volume: `nomi_schema_test_data`
- Test-only password: `nomi_schema_test_only` (never reuse outside this local test)

The normal `docker-compose.yml` is not changed by this test setup.

## Local validation

Run from the repository root:

```bash
docker compose -f docker-compose.schema-test.yml up -d
docker compose -f docker-compose.schema-test.yml ps
docker exec -i nomi-schema-test-postgres psql -U nomi_schema_test -d nomi_schema_test -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';"
```

Expected table count after initialization: **84**.

The official PostgreSQL image applies the four SQL files in lexical order:

1. `001_enterprise_factory_base.sql`
2. `002_product_catalog.sql`
3. `003_supplier_enrollment_capability_extension.sql`
4. `004_identity_geography_research_ai.sql`

Initialization scripts run only when the data directory is empty. To recreate this disposable test database from scratch, remove only its named test volume:

```bash
docker compose -f docker-compose.schema-test.yml down
docker volume rm nomi_schema_test_data
docker compose -f docker-compose.schema-test.yml up -d
```

Do not run the volume removal command against any other database or volume.

## CI validation

GitHub Actions workflow `.github/workflows/database-schema.yml` runs PostgreSQL 16 in an ephemeral service container. It applies all four SQL files with `ON_ERROR_STOP=1`, then asserts:

- exactly 84 public base tables;
- no unvalidated foreign keys;
- both partial unique indexes for enterprise-level and enterprise-factory supplier admissions;
- the private-only CHECK constraint on `operator_research_note`.

The workflow is configured for pushes to branches and pull requests that touch database schema files, plus manual dispatch.

## What passing CI does and does not prove

A passing run proves that PostgreSQL 16 can execute the current DDL in dependency order and that the listed structural assertions hold. It does not prove API behavior, tenant isolation, object-storage authorization, IAM integration, backup/restore, performance, or production readiness. Those require separate implementation and integration tests.
