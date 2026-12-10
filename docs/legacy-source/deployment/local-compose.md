# Local Docker Compose stack

This Compose file starts a fresh PostgreSQL 16 volume and the FastAPI service. The API container runs the reviewed Alembic migrations before starting Uvicorn.

## Start

1. Copy \`.env.example\` to \`.env\`.
2. Replace \`POSTGRES_PASSWORD\` with a strong local-only password. Use URL-safe characters because it is embedded in the async database URL.
3. Start the stack:

\`\`\`powershell
docker compose up --build -d
docker compose ps
\`\`\`

4. Check:
   - API: \`http://localhost:8000/api/v1/health\`
   - Database health: \`http://localhost:8000/api/v1/health/db\`

## Important migration and data safety

- This Compose stack uses a new named volume, \`nomi_supplier_postgres_data\`, and deliberately does not mount the older design-only SQL files from \`docs/database\`.
- Alembic is the single supported schema source for the backend. The API startup command runs \`alembic upgrade head\` against this fresh volume.
- The old \`gnb_postgres_data\` volume, if present, is left untouched. Do not delete volumes to fix a migration error.
- Never point this auto-migrating local stack at an existing database with business data or at production. For an existing database, first inventory its schema, take a verified backup, and perform a reviewed migration plan.
- This stack is for local development/integration testing, not a public production deployment.

## Identity and CORS

- Until an OIDC provider is selected and configured, \`/api/v1/auth/me\` remains unavailable and protected supplier routes cannot be used.
- For local browser integration, set \`CORS_ORIGINS\` to a JSON array containing the exact local frontend origin, for example \`["http://localhost:3000"]\`.
- Never use wildcard CORS or expose the development password publicly.
- Do not add OIDC client secrets or access tokens to Git.

## Stop

\`\`\`powershell
docker compose down
\`\`\`

This preserves the named database volume. Do not add \`-v\` unless you intentionally want to destroy the local database after confirming that no needed data remains.
