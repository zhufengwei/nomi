# PostgreSQL 16 isolated schema validation

## Purpose and safety boundary

This compose file is a disposable test-only database. It uses:
- Project name: `nomi-schema-test`
- Database: `nomi_schema_test`
- Port: `55432`
- Independent named volume: `nomi_schema_test_data`

It does not reuse `gnb_postgres_data`, does not change `docker-compose.yml`, and does not connect to a production database. Do not copy test credentials into any deployed environment.

## Run on a machine with Docker Compose

From the repository root:

```powershell
docker compose -p nomi-schema-test -f docker-compose.schema-test.yml up -d
docker compose -p nomi-schema-test -f docker-compose.schema-test.yml ps
docker compose -p nomi-schema-test -f docker-compose.schema-test.yml logs --no-color postgres
```

A successful first initialization must show PostgreSQL ready and no SQL error from any of the four initialization scripts. If startup fails, capture the complete log and stop here; do not run the DDL against the application's existing database.

Connect with psql (if installed):

```powershell
psql "postgresql://nomi_test:local_schema_test_only@localhost:55432/nomi_schema_test"
```

## Structural checks

Run the following read-only SQL after the container reports healthy:

```sql
SELECT current_database(), version();

SELECT count(*) AS application_tables
FROM information_schema.tables
WHERE table_schema='public' AND table_type='BASE TABLE';

SELECT table_name
FROM information_schema.tables
WHERE table_schema='public' AND table_type='BASE TABLE'
ORDER BY table_name;

SELECT tc.table_name, tc.constraint_name, tc.constraint_type
FROM information_schema.table_constraints tc
WHERE tc.table_schema='public'
ORDER BY tc.table_name, tc.constraint_type, tc.constraint_name;

SELECT schemaname, tablename, indexname, indexdef
FROM pg_indexes
WHERE schemaname='public'
ORDER BY tablename,indexname;

-- Must return zero: FK references that point outside public schema or are unresolved.
SELECT conrelid::regclass AS source_table, conname
FROM pg_constraint
WHERE contype='f' AND confrelid=0;

-- Verify the private-note invariant is enforced by a CHECK constraint.
SELECT conname, pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid='operator_research_note'::regclass AND contype='c';

-- Verify applicant and reviewer references point to canonical platform accounts.
SELECT conrelid::regclass AS source_table, conname, confrelid::regclass AS target_table
FROM pg_constraint
WHERE contype='f'
  AND conrelid IN ('supplier_application'::regclass,
                   'supplier_application_review_event'::regclass,
                   'enterprise_claim_request'::regclass,
                   'factory_claim_review_event'::regclass)
ORDER BY 1,2;
```

Expected static baseline: 84 business tables (26 + 11 + 32 + 15). The exact count may include future migrations if the branch changes; compare table names with the repository DDL, not count alone.

## Behavioral checks to automate next

1. Duplicate active enterprise membership for the same account/enterprise is rejected.
2. Same identity-provider subject cannot be duplicated.
3. Two active supplier admissions for the same enterprise/factory are rejected; enterprise-level admission with NULL factory is independently unique.
4. An application revision number cannot be duplicated within an application.
5. Claim revision number cannot be duplicated within a claim request.
6. Claim approval does not create supplier admission; supplier approval does not create factory claim relationship.
7. `operator_research_note.visibility` cannot be set to anything except `operator_private`.
8. Evidence/claim history is append-only at the service layer; deletion is restricted by FK.
9. AI inference starts as `proposed`; only explicit review can transition it to accepted/rejected.
10. Enterprise disclosure consent is valid only within its time window and stops granting access after revocation.

These checks require test fixtures and application/API tests. Schema creation alone does not prove authorization behavior.

## Clean up

Only the isolated test project/volume should be removed:

```powershell
docker compose -p nomi-schema-test -f docker-compose.schema-test.yml down -v
```

This command removes the disposable schema-test volume. Never substitute the main compose project name or volume.

## Current status

- Test compose file committed: yes.
- Executed in this environment: no Docker/Podman/psql binary is available here.
- Neon organization lookup: no Neon projects were returned, so there is no linked remote project suitable for isolated branch testing.
- PostgreSQL 16 runtime validation: pending execution on a Docker-capable environment.
- Existing app compose and volumes: untouched.
