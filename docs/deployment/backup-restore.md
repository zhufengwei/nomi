# PostgreSQL backup and restore runbook

## Scope and limitations

The repository's Docker Compose service stores PostgreSQL data in the named volume \`gnb_postgres_data\`. The scripts in this directory create and restore PostgreSQL custom-format dumps through the Compose \`postgres\` service.

**This is not yet a complete production disaster-recovery system.** The current application does not implement private binary upload/object storage, so these dumps cover PostgreSQL only. Once private attachments are introduced, add a separate encrypted object-storage backup and verify database-to-object references together.

## Before first use

1. Use PowerShell 7+ and install Docker Desktop / Docker Engine with the Compose plugin.
2. Create a private \`.env\` from \`.env.example\`; set a unique strong \`POSTGRES_PASSWORD\`.
3. Start PostgreSQL: \`docker compose up -d postgres\`.
4. Keep backups outside the server and outside the repository. Do not commit \`.dump\`, \`.env\`, credentials, or customer data.
5. Restrict backup directory access; customer application data may contain confidential business information.

The scripts stream dump bytes directly through .NET process streams to avoid text encoding corruption. They use \`POSTGRES_DB\` and \`POSTGRES_USER\` from the process environment, defaulting to \`gnb\`. If you keep these values in a Compose \`.env\` file, load them into the PowerShell process before running the scripts, for example:

\`\`\`powershell
Get-Content .env | ForEach-Object {
  if ($_ -match '^\\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
    [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
  }
}
\`\`\`

## Create a backup

\`\`\`powershell
.\scripts\backup-postgres.ps1 -OutputDirectory D:\NomiBackups
\`\`\`

The script creates a timestamped \`.dump\` file and a neighboring SHA-256 checksum file. Copy both to a separate machine or encrypted off-site storage. A backup left only on the same server does not protect against server loss.

## Restore a backup

**Restore is destructive to the target database.** First stop application traffic and confirm that the target is the intended database. Then:

\`\`\`powershell
.\scripts\restore-postgres.ps1 -BackupFile D:\NomiBackups\gnb-YYYYMMDD-HHMMSS.dump -ExpectedDatabase gnb
\`\`\`

The script verifies the SHA-256 checksum and requires typing the exact confirmation phrase. It uses \`pg_restore --clean\` inside a single transaction. Do not run this against a live customer database without an approved maintenance window and a separately retained pre-restore backup.

## Required recovery drill before launch

- [ ] Create a backup on the actual deployment host.
- [ ] Copy the dump and checksum off-host.
- [ ] Restore into an isolated empty PostgreSQL instance, not the live database.
- [ ] Run \`alembic upgrade head\` only if the restored environment is intentionally being upgraded; do not blindly replay migrations over an already-restored schema.
- [ ] Check API health and database health.
- [ ] Verify representative application, revision digest, review-event, and audit-event records.
- [ ] Record backup time, restore duration, PostgreSQL version, commit SHA, and operator.
- [ ] Confirm attachment recovery separately when object storage is implemented.

A successful \`pg_restore\` exit code alone is not proof that the application is recoverable.
