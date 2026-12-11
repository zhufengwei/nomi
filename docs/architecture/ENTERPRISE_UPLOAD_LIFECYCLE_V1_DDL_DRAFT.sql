-- Enterprise Upload Lifecycle V1 — DDL DRAFT
--
-- STATUS: DESIGN ONLY. NOT EXECUTED. NOT ALEMBIC-MANAGED. DO NOT RUN.
-- Revision 5 (REV7, 2026-12-11; OWN-029 update same day). Reviewed design
-- baseline (the PR #8 tip reviewed in OWN-034): PR #8 3c0de0f on PR #6
-- f5d6c63; the OWN-034 documentation-only commits advanced the pre-rebase tip
-- to 7db897f. This rebase replays the design history onto PR #6 HEAD 9de9b20;
-- PR #6 base / PR #2 HEAD 4610327; migration chain ends at
-- 0024_file_visibility_shared. The pre-rebase PR #8 SHAs and PR #2 a58d424 are
-- kept as history; the exact post-rebase tip is reported in the PR comment.
-- Historical pre-rebase baseline: PR #8 d945733 on PR #6 21554b0, with 44cd17b
-- as the pre-rebase E.11 head; superseded by the OWN-029 rebase and kept only
-- as history, not as a current declaration. backend/app, backend/alembic and
-- backend/tests are byte-identical between 569ea27 and 9de9b20, so the line
-- evidence in the companion design document remains valid.
-- REV7 OWN-019 repair (CLAUDE-PR8-UPLOAD-MEMBERSHIP-REVOCATION-RACE-FIX-001):
-- E.3a and E.4 now lock the session's enterprise_membership and enterprise rows
-- FOR SHARE in a documented order, and the consumed-session replay branch runs
-- behind the same authorization gate (account, revocation, expiry, active
-- writer membership, active enterprise) instead of returning ids first.
-- REV7 OWN-022/OWN-024 repair (CLAUDE-PR8-REPLAY-AND-MEMBERSHIP-ACL-HARDENING-001):
-- the application gate (FOR SHARE, editable status, owner binding) now also runs
-- before replay for both applicant- and enterprise-owned sessions, and E.11
-- adds the controlled membership writers so F.1b can revoke runtime direct DML
-- on enterprise_membership / enterprise_membership_event. The canonical lock
-- order is now session -> enterprise -> membership -> application -> asset.
-- Previous revision-4 head before the first rebase: 23d32a1 (backup ref
-- backup/pr8-before-rev4-rebase-23d32a1).
--
-- This file is a single, ordered, self-consistent candidate DDL. It replaces
-- every earlier draft section (§0–§11 of revision 3). There is exactly one
-- definition of each object in this file; the final implementation must split it
-- into forward-only Alembic revisions in the order given here, with the
-- executable prechecks in PART B running before the corresponding PART C/D step.
--
-- Revision 4 closes the review blockers:
--   P1-A  full role topology, INSERT/UPDATE owner guards, SECURITY DEFINER
--         completion function with a real body, fixed owner/search_path/PUBLIC.
--   P1-B  executable fail-closed precheck DO blocks and deterministic backfills.
--   P1-C  one active job per (version, provider, policy); version-based
--         idempotency key; claim/lease/callback contract with a single writer.
--   P1-D  no duplicated or superseded SQL; one ordered document.
--   P2-E  one scan policy in phase 1 (PK = version id, CHECK policy_code).
--   P2-F  exactly-one-target CHECK plus explicit unique business keys.
--   M2    canonical scan state is written only by nomi_apply_scan_verdict().
--   M4    reconciliation queries in PART F.
--   N3    UNIQUE (file_asset_id, version_no).
--
-- Revision 4 repair (CLAUDE-PR8-REV4-BACKFILL-REPAIR-001, 2026-12-11):
--   D.3 previously used attachment_status = 'unavailable', which is not in the
--   real 0003 CHECK domain. D.3 is rewritten against the actual values
--   (pending_validation, available, quarantined, rejected, deleted,
--   legacy_unverified); prechecks B.9-B.11 assert the domain, reject NULL
--   statuses and reject 'deleted' without deleted_at.
--
-- Revision 4 repair 2 (CLAUDE-PR8-REV4-P1-REPAIR-002, 2026-12-11):
--   P1-2 remove the role REVOKE the migration role cannot execute; PART A now
--        only asserts, bootstrap owns membership.
--   P1-3 add purpose/product/model/variant to the session, creation guard E.3a,
--        completion re-validation and target ids in the return value.
--   P2   deployment staging, callback/enqueue contract, legacy projection,
--        B.4 NULL digest, E.6 nullable MIME, no duplicate version index,
--        expanded G.1, cross-job event conflict, E.5a terminal guard.
--   P2b  REV5-002: block runtime downgrade of an existing terminal job,
--        one-way session revocation, minimum nomi_maintenance grants and the
--        controlled maintenance audit writer (E.8, F.2).
--
-- Revision 4 repair 3 (CLAUDE-PR8-REV5-SECURITY-REPAIR-003, 2026-12-11):
--   S1 runtime has no INSERT/UPDATE/DELETE on the scan-job table at all; job
--      creation, claim/lease and verdict writes only exist inside SECURITY
--      DEFINER functions owned by nomi_migration. F.4 asserts the effective
--      privilege (including inheritance/default-ACL flow-back) is false.
--   S2 a dedicated nomi_scanner LOGIN role is the only principal that may call
--      claim and verdict. Claim issues a one-time nonce whose hash is stored in
--      scan_job_dispatch_proof, a table runtime cannot read; verdict requires
--      the raw nonce, an unexpired unconsumed proof and a live lease. The
--      database authenticates the proof, not the external provider: provider
--      HMAC/signature is verified by the trusted callback service that holds
--      the scanner credential. A runtime-credential holder cannot forge a
--      verdict through the database API, and this file does not claim the DB
--      can tell a leaked scanner credential from the scanner.
--   S3 maintenance loses all direct owner/version/scan-state DML. Three
--      SECURITY DEFINER repair functions validate the target enterprise,
--      asset, version, state transition, ticket and reason, and insert the
--      audit row in the same transaction; an audit failure rolls the repair
--      back. The audit helper is no longer callable by any application role.
--   S4 every repair audit row records session_user (real operator login),
--      current_user (function owner), the authorization row/ticket and the
--      temporary window. maintenance_authorization is the DB record of that
--      window; an administrator, never the migration or the API, grants the
--      role membership and the window.
--
-- Revision 4 repair 4 (REV6-2, 2026-12-11):
--   R6-1 C.5a only adds policy_code/claimed_by; the 0008 columns and CHECKs
--        (dispatch_attempts, lease_expires_at, last_dispatch_error, submitted
--        lease, attempts >= 0) are reused, not duplicated.
--   R6-2 claim nonce uses two core gen_random_uuid() values; pgcrypto is not
--        required on a stock PG16 baseline.
--   R6-3 owner repair requires a verifiable old->new business relation; an
--        unrelated transfer needs a two-person, ticket-bound, single-use
--        maintenance_exception_approval consumed in the same transaction.
--   R6-4 F.3b removes runtime table DML from the default ACL (SELECT only);
--        F.5 re-checks all critical privileges after migration and after any
--        grant/role script, so legacy blanket grants cannot silently flow back.
--   R6-5 E.9a also requires pg_has_role(session_user,'nomi_maintenance','SET'),
--        binding the authorization row to the live membership.
--
-- Revision 4 repair 5 (REV6-3, 2026-12-11):
--   R6-6 F.4b replaces spot-checks with a machine matrix over every protected
--        table × application role × table privilege, every column UPDATE, and
--        every nomi_* function EXECUTE, plus PUBLIC.
--   R6-7 maintenance_exception_approval records requested/approved/second
--        subjects, approval source and reference; the repair binds the request
--        to session_user and the audit carries both subjects. Human identity
--        remains the external approval system's proof, not the DB's.
--   R6-8 §11.12 defines same-transaction grant+window and close+revoke, with a
--        fail-closed fallback if role administration cannot share a transaction.
--
-- Revision 5 repair (CLAUDE-PR8-REV6-P1-P2-REPAIR-004 / OWN-014, 2026-12-11):
--   R7-1 C.6 accepts the existing 'product_image' relation type (target
--        product_id). The shipped workbench bind path already writes that value,
--        so a three-type CHECK would make every product-image bind fail after
--        the migration. A relation target guard (E.10) additionally proves the
--        target enterprise equals file_asset.owner_enterprise_id, closing the
--        API-only tenant check at the database layer.
--   R7-2 the session table is generalized to upload_session (formerly the
--        design working name enterprise_upload_session): owner_kind
--        enterprise|applicant, purpose product_image|supplier_application_attachment.
--        nomi_complete_upload_session completes both purposes atomically
--        (asset, version, canonical state, attachment projection, scan job,
--        session consumption), so the generic supplier application upload path
--        no longer needs runtime INSERT on file_asset / file_asset_version /
--        supplier_application_attachment / supplier_attachment_scan_job.
--   R7-3 attachment revision binding is one-way and same-application (E.4b);
--        after stage 3 runtime keeps only column UPDATE(revision_id) on the
--        attachment projection, while creation and scan columns are written by
--        the controlled functions.
--   R7-4 caller matrix covers the supplier revision bind, product detail image
--        aggregation and platform review reads; each is classified as canonical
--        or legacy-projection with its cutover stage.
--
-- Stage compatibility repair (CLAUDE-PR8-STAGE-COMPATIBILITY-REPAIR-001, 2026-12-11):
--   R8-1 the owner CHECK moved out of D.1 into stage-3 D.1a: the deterministic
--        backfill is re-run over interim NULL-owner assets created by the
--        legacy adapter in stages 1-2, a fail-closed preflight counts every
--        remaining enterprise_owned row, and only then is
--        ck_file_asset_owner_required added NOT VALID and validated. No
--        default owner is chosen; unresolved rows require E.9b.
--   R8-2 F.4b and F.5 assert every required table and function exists; the
--        to_regclass guards that silently skipped absent objects are removed,
--        so a dropped/renamed stage-3 object fails the gate.
--   R8-3 E.6 is a replacement of an existing trigger function and is a stage-3
--        object: its canonical-owner/canonical-state check would reject a valid
--        legacy product-image bind in stages 1-2. The rollout comment and
--        design §11.13 record the ordered stage matrix and the migration-order
--        test matrix (all tests DESIGN ONLY / NOT RUN).
--   R8-4 (DB-ARCH-001 Revision 10 P2) D.1a takes LOCK TABLE ... ACCESS
--        EXCLUSIVE before the candidate UPDATE, so the UPDATE, the unresolved
--        preflight, ADD CONSTRAINT and VALIDATE run under one lock. The
--        §11.13 no-write-window proof now matches the statement order; MO-11
--        covers the two-session blocking test (DESIGN ONLY / NOT RUN).
--
-- Every test implied by this file is NOT RUN. No database was connected.

-- ===========================================================================
-- PART A — Preconditions and role topology
-- ===========================================================================
-- Role provisioning has TWO sources. The statement "all roles are created by
-- backend/scripts/postgres-init-roles.sh" is NOT true for this base:
--
--   1) backend/scripts/postgres-init-roles.sh (PR #6 @ 4795a90) creates only
--      nomi_migration, nomi_runtime and nomi_maintenance.
--   2) nomi_scanner and nomi_operator are NOT created by that script. A
--      controlled bootstrap change (extend the script, or a separately
--      reviewed admin runbook) must create them BEFORE this migration runs.
--      Passwords/credentials come from the deployment secret manager or
--      environment at provisioning time; they are never written into SQL,
--      this repository, or logs.
--
-- Role purposes:
--   nomi_migration  LOGIN, owns schema objects and runs Alembic
--   nomi_runtime    LOGIN, used by the API; NOT a member of nomi_maintenance
--                   or nomi_scanner
--   nomi_maintenance NOLOGIN, used only through audited SET ROLE maintenance
--   nomi_scanner    LOGIN, used only by the trusted scanner dispatcher /
--                   callback service; the only role that may claim jobs or
--                   apply verdicts
--   nomi_operator   LOGIN, human break-glass login; never used by the API
--
-- Ownership of provisioning/rotation:
--   * a database/role administrator (CREATEROLE or ADMIN OPTION) creates and
--     rotates nomi_scanner and nomi_operator; the scanner service owner
--     rotates the scanner credential in the secret manager;
--   * the administrator grants/revokes nomi_maintenance -> nomi_operator and
--     writes/revokes the maintenance_authorization window; the migration does
--     neither;
--   * the migration only asserts. It never creates a role or a password.
--
-- The DO block below asserts that topology instead of creating credentials.
-- A fresh install that runs only the current script stops here with
-- 'required roles missing' — the intended fail-closed gate until the
-- bootstrap update ships.
-- IMPLEMENTATION FOLLOW-UP (not part of this design-only PR): extend
-- backend/scripts/postgres-init-roles.sh or add an equivalent controlled
-- bootstrap, then run a fresh-install PG16 test "bootstrap -> migration
-- precheck passes". All such tests are NOT RUN in this design.

DO $$
DECLARE
    missing text;
BEGIN
    SELECT string_agg(name, ', ') INTO missing
    FROM (VALUES ('nomi_migration'), ('nomi_runtime'), ('nomi_maintenance'),
                 ('nomi_scanner'), ('nomi_operator')) AS r(name)
    WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.name);
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'required roles missing: %', missing;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles granted ON granted.oid = m.roleid
        JOIN pg_roles member ON member.oid = m.member
        WHERE granted.rolname = 'nomi_maintenance'
          AND member.rolname = 'nomi_runtime'
    ) THEN
        RAISE EXCEPTION 'nomi_runtime must not be a member of nomi_maintenance';
    END IF;

    -- The scanner credential is a separate service identity. Runtime must not
    -- be able to SET ROLE into it, and the scanner must not inherit runtime,
    -- maintenance or migration rights.
    IF EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles granted ON granted.oid = m.roleid
        JOIN pg_roles member ON member.oid = m.member
        WHERE (granted.rolname = 'nomi_scanner'
               AND member.rolname IN ('nomi_runtime', 'nomi_maintenance'))
           OR (granted.rolname IN ('nomi_runtime', 'nomi_maintenance')
               AND member.rolname = 'nomi_scanner')
    ) THEN
        RAISE EXCEPTION 'nomi_scanner must be independent of runtime/maintenance';
    END IF;

    IF (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'nomi_maintenance') THEN
        RAISE EXCEPTION 'nomi_maintenance must be NOLOGIN';
    END IF;
    IF NOT (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'nomi_scanner') THEN
        RAISE EXCEPTION 'nomi_scanner must be a LOGIN service role';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname IN ('nomi_runtime', 'nomi_scanner', 'nomi_operator')
          AND rolsuper
    ) THEN
        RAISE EXCEPTION 'runtime/scanner/operator must not be superuser';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname IN ('nomi_runtime', 'nomi_scanner', 'nomi_operator')
          AND rolcreaterole
    ) THEN
        RAISE EXCEPTION 'runtime/scanner/operator must not have CREATEROLE';
    END IF;
END;
$$;

-- A.2 Role membership is NOT changed by this migration.
-- nomi_migration is NOCREATEROLE and has no ADMIN OPTION on nomi_maintenance,
-- so a REVOKE here would abort the migration with "permission denied to revoke
-- role" before any DDL ran. The DO block above is fail-closed: if the topology
-- is wrong, the migration stops and an authorized role administrator fixes the
-- bootstrap. The migration never grants or revokes role membership.
--
-- Bootstrap (run once by a superuser or a role with CREATEROLE/ADMIN OPTION,
-- before this migration; names are environment constants). The current
-- postgres-init-roles.sh already creates the first three; the last two must be
-- added by the controlled bootstrap change described above. Passwords are
-- supplied from the secret manager/environment, not typed into this file.
--   -- current script (backend/scripts/postgres-init-roles.sh @ PR #6):
--   CREATE ROLE nomi_migration LOGIN PASSWORD <from secret manager>;
--   CREATE ROLE nomi_runtime   LOGIN PASSWORD <from secret manager>;
--   CREATE ROLE nomi_maintenance NOLOGIN;
--   -- NOT in the current script; required before this migration:
--   CREATE ROLE nomi_scanner   LOGIN PASSWORD <from secret manager>;
--   CREATE ROLE nomi_operator  LOGIN PASSWORD <from secret manager>;
--   -- no membership for runtime; maintenance is used only through audited
--   -- SET ROLE by the operator, never by the API role.
--
-- Privilege matrix (see the design document §11.12 and §11.17):
--   role              login  createrole  member of maintenance  used by
--   nomi_migration    yes    no          no                    Alembic/DDL owner
--   nomi_runtime      yes    no          no                    API
--   nomi_maintenance  no     no          n/a                   audited SET ROLE
--   nomi_scanner      yes    no          no                    trusted scanner callback service
--   nomi_operator     yes    no          yes (time-bound)      human break-glass
--
-- Maintenance authorization path (§11.16): a human operator connects as
-- nomi_operator, which has no table rights of its own. An administrator grants
-- nomi_operator membership in nomi_maintenance for a bounded window only and
-- inserts the matching maintenance_authorization row (ticket, window, grantor);
-- the operator runs SET ROLE nomi_maintenance, calls one repair function, and
-- RESETs ROLE. nomi_runtime is never a member and cannot SET ROLE. The
-- migration only asserts that runtime is not a member; it does not grant the
-- operator membership.
--
-- Scanner trust boundary (§11.18): the provider is external and has no DB
-- credential. A trusted callback service holds the nomi_scanner credential,
-- verifies the provider signature/MAC with its own secret, then calls
-- nomi_apply_scan_verdict with the one-time dispatch nonce it received from
-- nomi_claim_scan_jobs. The database proves the verdict belongs to a dispatch
-- it issued; it does not authenticate the external provider. The runtime API
-- has no job DML, no claim/veto EXECUTE, and no access to the proof table. A
-- holder of the runtime credential therefore cannot forge a clean verdict; a
-- holder of the *scanner* credential is indistinguishable from the scanner at
-- the database layer and must be contained by secret storage and rotation.
--
-- Deployment order is a hard gate (§11.13): schema/function rollout, API
-- cutover, then E.1 INSERT guard and PART F revokes. Never enable the guard
-- while the legacy runtime INSERT path is still live.

-- ===========================================================================
-- PART B — Executable prechecks (run read-only before the corresponding step)
-- ===========================================================================
-- Each DO block raises with row counts/samples so the migration aborts. None of
-- them repairs data. Run them in one transaction immediately before PART C/D.

-- B.1 enterprise_owned asset owner candidates: exactly one distinct candidate
-- is required; zero or multiple candidates block.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH candidates AS (
        SELECT a.file_asset_id, sa.enterprise_id
        FROM supplier_application_attachment a
        JOIN supplier_application sa ON sa.id = a.application_id
        WHERE sa.enterprise_id IS NOT NULL
        UNION
        SELECT r.file_asset_id, r.enterprise_id
        FROM file_asset_relation r
        WHERE r.enterprise_id IS NOT NULL
        UNION
        SELECT r.file_asset_id, efr.enterprise_id
        FROM file_asset_relation r
        JOIN enterprise_factory_relation efr
          ON efr.factory_profile_id = r.factory_profile_id
         AND efr.relation_status = 'active'
        UNION
        SELECT r.file_asset_id, p.enterprise_id
        FROM file_asset_relation r
        JOIN product p ON p.id = r.product_id
        UNION
        SELECT pi.file_asset_id, pi.enterprise_id
        FROM product_image pi
    ), counted AS (
        SELECT fa.id,
               count(DISTINCT c.enterprise_id) AS owner_candidates
        FROM file_asset fa
        LEFT JOIN candidates c ON c.file_asset_id = fa.id
        WHERE fa.ownership_scope = 'enterprise_owned'
        GROUP BY fa.id
        HAVING count(DISTINCT c.enterprise_id) <> 1
    )
    SELECT count(*),
           string_agg(id::text || ':' || owner_candidates::text, ',' ORDER BY id)
      INTO bad, sample
    FROM (SELECT * FROM counted ORDER BY id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'owner precheck failed for % enterprise_owned asset(s); sample id:candidates = %',
            bad, sample;
    END IF;
END;
$$;

-- B.2 one version must have at most one distinct (file_name, detected_mime_type).
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH pairs AS (
        SELECT DISTINCT file_asset_version_id, file_name, detected_mime_type
        FROM supplier_application_attachment
        WHERE file_asset_version_id IS NOT NULL
          AND deleted_at IS NULL
    ), counted AS (
        SELECT file_asset_version_id, count(*) AS distinct_metadata
        FROM pairs
        GROUP BY file_asset_version_id
        HAVING count(*) > 1
    )
    SELECT count(*),
           string_agg(file_asset_version_id::text || ':' || distinct_metadata::text,
                      ',' ORDER BY file_asset_version_id)
      INTO bad, sample
    FROM (SELECT * FROM counted ORDER BY file_asset_version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'version metadata precheck failed for % version(s); sample id:distinct = %',
            bad, sample;
    END IF;
END;
$$;

-- B.3 one version must have at most one distinct (scan_status, attachment_status).
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH pairs AS (
        SELECT DISTINCT file_asset_version_id, scan_status, attachment_status
        FROM supplier_application_attachment
        WHERE file_asset_version_id IS NOT NULL
          AND deleted_at IS NULL
    ), counted AS (
        SELECT file_asset_version_id, count(*) AS distinct_pairs
        FROM pairs
        GROUP BY file_asset_version_id
        HAVING count(*) > 1
    )
    SELECT count(*),
           string_agg(file_asset_version_id::text || ':' || distinct_pairs::text,
                      ',' ORDER BY file_asset_version_id)
      INTO bad, sample
    FROM (SELECT * FROM counted ORDER BY file_asset_version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'scan-state precheck failed for % version(s); sample id:distinct-pairs = %',
            bad, sample;
    END IF;
END;
$$;

-- B.4 digest policy. A version referenced by any scan job, or by an attachment
-- whose scan_status is not not_scanned, must have a non-NULL sha256 equal to
-- every reference. A not_scanned/legacy_unverified attachment may start with a
-- NULL version digest (design §9.6: legacy not_scanned); a non-NULL digest must
-- still agree everywhere. This reconciles B.4 with D.3 instead of aborting on
-- every legacy row.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH mismatches AS (
        SELECT DISTINCT v.id AS version_id
        FROM file_asset_version v
        LEFT JOIN supplier_application_attachment a
          ON a.file_asset_version_id = v.id
         AND a.deleted_at IS NULL
        LEFT JOIN supplier_attachment_scan_job j
          ON j.file_asset_version_id = v.id
        WHERE (
              j.id IS NOT NULL
              AND (v.sha256 IS NULL OR j.object_sha256 IS DISTINCT FROM v.sha256)
          )
          OR (
              a.id IS NOT NULL
              AND a.scan_status <> 'not_scanned'
              AND (v.sha256 IS NULL OR a.sha256 IS DISTINCT FROM v.sha256)
          )
          OR (
              a.id IS NOT NULL
              AND v.sha256 IS NOT NULL
              AND a.sha256 IS DISTINCT FROM v.sha256
          )
    )
    SELECT count(*), string_agg(version_id::text, ',' ORDER BY version_id)
      INTO bad, sample
    FROM (SELECT * FROM mismatches ORDER BY version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'version digest precheck failed for % version(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.5 duplicate file_asset_relation rows block the unique indexes.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH duplicates AS (
        SELECT file_asset_id, relation_type, enterprise_id,
               factory_profile_id, product_id, count(*) AS duplicate_rows
        FROM file_asset_relation
        GROUP BY file_asset_id, relation_type, enterprise_id,
                 factory_profile_id, product_id
        HAVING count(*) > 1
    )
    SELECT count(*), string_agg(file_asset_id::text, ',' ORDER BY file_asset_id)
      INTO bad, sample
    FROM (SELECT * FROM duplicates ORDER BY file_asset_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'relation duplicate precheck failed for % group(s); sample asset id = %',
            bad, sample;
    END IF;
END;
$$;

-- B.6 relation rows must satisfy exactly-one-target before the CHECK is added.
-- product_image is accepted because the shipped product-media bind path already
-- writes it (revision 5); every other type is rejected.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH invalid AS (
        SELECT id
        FROM file_asset_relation
        WHERE NOT (
            (relation_type = 'enterprise_document'
             AND enterprise_id IS NOT NULL
             AND factory_profile_id IS NULL
             AND product_id IS NULL)
            OR (relation_type = 'factory_document'
                AND enterprise_id IS NULL
                AND factory_profile_id IS NOT NULL
                AND product_id IS NULL)
            OR (relation_type = 'product_document'
                AND enterprise_id IS NULL
                AND factory_profile_id IS NULL
                AND product_id IS NOT NULL)
            OR (relation_type = 'product_image'
                AND enterprise_id IS NULL
                AND factory_profile_id IS NULL
                AND product_id IS NOT NULL)
        )
    )
    SELECT count(*), string_agg(id::text, ',' ORDER BY id)
      INTO bad, sample
    FROM (SELECT * FROM invalid ORDER BY id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'relation target precheck failed for % row(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.7 (file_asset_id, version_no) must already be unique.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH duplicates AS (
        SELECT file_asset_id, version_no, count(*) AS row_count
        FROM file_asset_version
        GROUP BY file_asset_id, version_no
        HAVING count(*) > 1
    )
    SELECT count(*), string_agg(file_asset_id::text || '#' || version_no::text,
                                ',' ORDER BY file_asset_id, version_no)
      INTO bad, sample
    FROM (SELECT * FROM duplicates ORDER BY file_asset_id, version_no LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'version sequence precheck failed for % (asset, version_no) group(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.8 at most one active (queued/submitted) job per (version, provider).
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH duplicates AS (
        SELECT file_asset_version_id, provider_id, count(*) AS active_jobs
        FROM supplier_attachment_scan_job
        WHERE status IN ('queued', 'submitted')
        GROUP BY file_asset_version_id, provider_id
        HAVING count(*) > 1
    )
    SELECT count(*),
           string_agg(file_asset_version_id::text || ':' || provider_id || ':' ||
                      active_jobs::text, ',' ORDER BY file_asset_version_id)
      INTO bad, sample
    FROM (SELECT * FROM duplicates ORDER BY file_asset_version_id LIMIT 20) s;

    IF bad > 0 THEN
        RAISE EXCEPTION
            'active scan job precheck failed for % (version, provider) group(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- B.9 the attachment status CHECK domains must equal the revision-4 mapping
-- assumptions exactly. If a future migration adds/removes a value, this aborts
-- instead of silently mapping rows to unknown. The expected sets are the 0003
-- domains; there is no attachment_status 'unavailable'.
DO $$
DECLARE
    attachment_def text;
    scan_def text;
    attachment_values text[];
    scan_values text[];
BEGIN
    SELECT pg_get_constraintdef(oid) INTO attachment_def
    FROM pg_constraint
    WHERE conrelid = 'supplier_application_attachment'::regclass
      AND conname = 'ck_supplier_attachment_status';
    SELECT pg_get_constraintdef(oid) INTO scan_def
    FROM pg_constraint
    WHERE conrelid = 'supplier_application_attachment'::regclass
      AND conname = 'ck_supplier_attachment_scan_status';

    IF attachment_def IS NULL OR scan_def IS NULL THEN
        RAISE EXCEPTION 'attachment status CHECK constraints are missing';
    END IF;

    -- Collect the quoted literals in the CHECK definition, sorted.
    SELECT array_agg(m[1] ORDER BY m[1]) INTO attachment_values
    FROM regexp_matches(attachment_def, $re$'([^']+)'$re$, 'g') AS m;
    SELECT array_agg(m[1] ORDER BY m[1]) INTO scan_values
    FROM regexp_matches(scan_def, $re$'([^']+)'$re$, 'g') AS m;

    IF attachment_values IS DISTINCT FROM
       ARRAY['available', 'deleted', 'legacy_unverified',
             'pending_validation', 'quarantined', 'rejected']::text[] THEN
        RAISE EXCEPTION
            'attachment_status CHECK domain differs from the revision-4 mapping assumption: % (values = %)',
            attachment_def, attachment_values;
    END IF;

    IF scan_values IS DISTINCT FROM
       ARRAY['clean', 'error', 'infected', 'not_scanned',
             'pending', 'unknown']::text[] THEN
        RAISE EXCEPTION
            'scan_status CHECK domain differs from the revision-4 mapping assumption: % (values = %)',
            scan_def, scan_values;
    END IF;
END;
$$;

-- B.10 no projected attachment may carry a NULL status (defensive; columns are
-- currently NOT NULL).
DO $$
DECLARE
    bad integer;
BEGIN
    SELECT count(*) INTO bad
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND (scan_status IS NULL OR attachment_status IS NULL);
    IF bad > 0 THEN
        RAISE EXCEPTION '% attachment row(s) have a NULL scan/attachment status', bad;
    END IF;
END;
$$;

-- B.11 'deleted' status without deleted_at is an inconsistent projection. Rows
-- with deleted_at are excluded from the backfill; rows without it must not claim
-- to be deleted.
DO $$
DECLARE
    bad integer;
    sample text;
BEGIN
    WITH invalid AS (
        SELECT id
        FROM supplier_application_attachment
        WHERE file_asset_version_id IS NOT NULL
          AND attachment_status = 'deleted'
          AND deleted_at IS NULL
    )
    SELECT count(*), string_agg(id::text, ',' ORDER BY id)
      INTO bad, sample
    FROM (SELECT * FROM invalid ORDER BY id LIMIT 20) s;
    IF bad > 0 THEN
        RAISE EXCEPTION
            'deleted projection precheck failed for % row(s); sample = %',
            bad, sample;
    END IF;
END;
$$;

-- ===========================================================================
-- PART C — Schema changes (ordered; each step is its own Alembic revision)
-- ===========================================================================

-- C.1 shared upload session (product images and supplier application evidence).
-- One table serves both purposes; purpose, owner and target are immutable.
-- Enterprise uploads carry owner_enterprise_id and the creator's writer
-- membership. Applicant-owned uploads (new_supplier applications without an
-- enterprise) carry no enterprise and no membership; the applicant account is
-- the owner. created_by_account_id is the uploader and must equal the account
-- that presents the token at completion. The composite product FK proves
-- product ownership; model/variant FKs prove the hierarchy. For application
-- attachments the target is the application + step, validated by E.3a.
--
-- token_hash is a digest, NOT a bearer capability. nomi_complete_upload_session
-- receives the raw high-entropy token from the client, computes SHA-256 inside
-- the function and compares it with this column. Reading upload_session.token_hash
-- (runtime has SELECT) therefore does not let the reader consume the session:
-- passing the hash as the token hashes it a second time and matches nothing.
-- The raw token is never stored, never returned by any function and must never
-- be logged.
CREATE TABLE upload_session (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_kind VARCHAR(16) NOT NULL,
    owner_enterprise_id UUID REFERENCES enterprise(id) ON DELETE RESTRICT,
    purpose VARCHAR(48) NOT NULL,
    product_id UUID,
    model_id UUID,
    variant_id UUID,
    application_id UUID REFERENCES supplier_application(id) ON DELETE RESTRICT,
    step_code VARCHAR(32),
    attachment_category VARCHAR(32),
    token_hash CHAR(64) NOT NULL UNIQUE,
    provider_id VARCHAR(120) NOT NULL,
    asset_id UUID REFERENCES file_asset(id) ON DELETE RESTRICT,
    storage_key VARCHAR(512) NOT NULL,
    object_sha256 CHAR(64) NOT NULL,
    byte_size BIGINT NOT NULL,
    detected_mime_type VARCHAR(160) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    created_by_account_id UUID NOT NULL,
    created_by_membership_id UUID REFERENCES enterprise_membership(id) ON DELETE RESTRICT,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    consumed_at TIMESTAMPTZ,
    consumed_asset_id UUID REFERENCES file_asset(id) ON DELETE RESTRICT,
    consumed_version_id UUID REFERENCES file_asset_version(id) ON DELETE RESTRICT,
    consumed_attachment_id UUID REFERENCES supplier_application_attachment(id) ON DELETE RESTRICT,
    consumed_scan_job_id UUID REFERENCES supplier_attachment_scan_job(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_upload_session_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_upload_session_digest CHECK (object_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_upload_session_size CHECK (byte_size > 0),
    CONSTRAINT ck_upload_session_mime CHECK (detected_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    CONSTRAINT ck_upload_session_owner CHECK (
        (owner_kind = 'enterprise'
         AND owner_enterprise_id IS NOT NULL
         AND created_by_membership_id IS NOT NULL)
        OR (owner_kind = 'applicant'
            AND owner_enterprise_id IS NULL
            AND created_by_membership_id IS NULL)
    ),
    CONSTRAINT ck_upload_session_purpose CHECK (
        purpose IN ('product_image', 'supplier_application_attachment')
    ),
    CONSTRAINT ck_upload_session_target CHECK (
        (purpose = 'product_image'
         AND owner_kind = 'enterprise'
         AND product_id IS NOT NULL
         AND application_id IS NULL
         AND step_code IS NULL
         AND attachment_category IS NULL)
        OR (purpose = 'supplier_application_attachment'
            AND product_id IS NULL
            AND model_id IS NULL
            AND variant_id IS NULL
            AND application_id IS NOT NULL
            AND step_code IS NOT NULL
            AND attachment_category IS NOT NULL)
    ),
    CONSTRAINT ck_upload_session_image_mime CHECK (
        purpose <> 'product_image'
        OR detected_mime_type IN ('image/jpeg', 'image/png')
    ),
    CONSTRAINT ck_upload_session_attachment_mime CHECK (
        purpose <> 'supplier_application_attachment'
        OR detected_mime_type IN ('application/pdf', 'image/jpeg', 'image/png')
    ),
    CONSTRAINT ck_upload_session_step_code CHECK (
        step_code IS NULL
        OR step_code IN ('enterprise', 'factory', 'products',
                         'equipment_capacity', 'quality_qualification', 'site_media')
    ),
    CONSTRAINT ck_upload_session_attachment_category CHECK (
        attachment_category IS NULL OR attachment_category = 'evidence'
    ),
    CONSTRAINT ck_upload_session_target_hierarchy CHECK (
        variant_id IS NULL OR model_id IS NOT NULL
    ),
    CONSTRAINT ck_upload_session_expiry CHECK (expires_at > created_at),
    CONSTRAINT ck_upload_session_consumed CHECK (
        (consumed_at IS NULL AND consumed_asset_id IS NULL
         AND consumed_version_id IS NULL AND consumed_attachment_id IS NULL
         AND consumed_scan_job_id IS NULL)
        OR (consumed_at IS NOT NULL AND consumed_asset_id IS NOT NULL
            AND consumed_version_id IS NOT NULL AND consumed_scan_job_id IS NOT NULL
            AND ((purpose = 'product_image' AND consumed_attachment_id IS NULL)
                 OR (purpose = 'supplier_application_attachment'
                     AND consumed_attachment_id IS NOT NULL)))
    ),
    CONSTRAINT fk_upload_session_product_enterprise
        FOREIGN KEY (product_id, owner_enterprise_id)
        REFERENCES product(id, enterprise_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_upload_session_model_product
        FOREIGN KEY (model_id, product_id)
        REFERENCES product_model(id, product_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_upload_session_variant_model
        FOREIGN KEY (variant_id, model_id)
        REFERENCES product_variant(id, model_id)
        ON DELETE RESTRICT
);

CREATE INDEX ix_upload_session_enterprise
    ON upload_session (owner_enterprise_id, created_at DESC);

CREATE INDEX ix_upload_session_application
    ON upload_session (application_id, created_at DESC)
    WHERE application_id IS NOT NULL;

-- C.2 canonical asset owner.
ALTER TABLE file_asset
    ADD COLUMN owner_enterprise_id UUID;

ALTER TABLE file_asset
    ADD CONSTRAINT fk_file_asset_owner_enterprise
    FOREIGN KEY (owner_enterprise_id)
    REFERENCES enterprise(id)
    ON DELETE RESTRICT;

CREATE INDEX ix_file_asset_owner_enterprise
    ON file_asset (owner_enterprise_id, created_at DESC)
    WHERE owner_enterprise_id IS NOT NULL;

-- C.3 immutable version metadata. The bootstrap schema already has
-- UNIQUE (file_asset_id, version_no) (sql/0003_003_...sql:135), so this design
-- does not create a duplicate unique index. B.7 still runs as a defensive
-- assertion before the completion function relies on that constraint.
ALTER TABLE file_asset_version
    ADD COLUMN original_name VARCHAR(255);

ALTER TABLE file_asset_version
    ADD COLUMN detected_mime_type VARCHAR(160);

-- C.4 canonical version scan state. Phase 1 has exactly one scan policy, so the
-- primary key is the version id and policy_code is constrained to 'default_v1'.
-- A future multi-policy release must migrate the key to (version_id, policy_code).
CREATE TABLE file_asset_version_scan_state (
    file_asset_version_id UUID PRIMARY KEY
        REFERENCES file_asset_version(id) ON DELETE RESTRICT,
    scan_status VARCHAR(20) NOT NULL,
    availability_status VARCHAR(20) NOT NULL,
    provider_code VARCHAR(120),
    policy_code VARCHAR(64) NOT NULL DEFAULT 'default_v1',
    verdict_at TIMESTAMPTZ,
    verified_at TIMESTAMPTZ,
    last_scan_job_id UUID REFERENCES supplier_attachment_scan_job(id) ON DELETE RESTRICT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_favss_scan_status CHECK (
        scan_status IN ('not_scanned', 'pending', 'clean', 'infected', 'error', 'unknown')
    ),
    CONSTRAINT ck_favss_availability_status CHECK (
        availability_status IN ('unavailable', 'available', 'quarantined')
    ),
    CONSTRAINT ck_favss_single_policy CHECK (policy_code = 'default_v1'),
    CONSTRAINT ck_favss_state_mapping CHECK (
        (scan_status = 'clean' AND availability_status = 'available')
        OR (scan_status = 'infected' AND availability_status = 'quarantined')
        OR (scan_status IN ('not_scanned', 'pending', 'error', 'unknown')
            AND availability_status = 'unavailable')
    )
);

CREATE INDEX ix_favss_available
    ON file_asset_version_scan_state (file_asset_version_id)
    WHERE scan_status = 'clean' AND availability_status = 'available';

-- C.5 scan job bound to the version; one active job per version/provider/policy.
ALTER TABLE supplier_attachment_scan_job
    ALTER COLUMN attachment_id DROP NOT NULL;

ALTER TABLE supplier_attachment_scan_job
    ADD CONSTRAINT fk_scan_job_file_asset_version
    FOREIGN KEY (file_asset_version_id)
    REFERENCES file_asset_version(id)
    ON DELETE RESTRICT;

-- Legacy attachment jobs remain valid through the existing composite FK
-- (MATCH SIMPLE skips it when attachment_id is NULL).
CREATE UNIQUE INDEX uq_supplier_scan_job_active_version_provider
    ON supplier_attachment_scan_job (file_asset_version_id, provider_id)
    WHERE status IN ('queued', 'submitted');

-- Kept for the same reason it was introduced in 0006: one row per
-- (version, attempt). The active index above is the stronger invariant.
COMMENT ON INDEX uq_supplier_scan_job_attachment_attempt IS
    'Legacy (attachment, version, attempt) identity; active jobs are unique per (version, provider).';

-- C.5a dispatch/lease bookkeeping. IMPORTANT: 0008_scan_dispatch_leases.py
-- already created dispatch_attempts, lease_expires_at and last_dispatch_error,
-- plus ck_supplier_scan_job_submitted_lease and
-- ck_supplier_scan_job_dispatch_attempts. This design does NOT add them again
-- and does NOT replace those constraints:
--   * ck_supplier_scan_job_submitted_lease requires submitted => lease NOT NULL
--     and every other status => lease NULL; claim and fail dispatch obey it;
--   * ck_supplier_scan_job_dispatch_attempts already enforces >= 0.
-- Only the genuinely new columns are added here. Runtime has no write on the
-- table at all (PART F).
ALTER TABLE supplier_attachment_scan_job
    ADD COLUMN policy_code VARCHAR(64) NOT NULL DEFAULT 'default_v1',
    ADD COLUMN claimed_by TEXT;

ALTER TABLE supplier_attachment_scan_job
    ADD CONSTRAINT ck_scan_job_single_policy CHECK (policy_code = 'default_v1');

-- C.5b one-time dispatch proof. The claim function generates a 64-hex nonce
-- from two core gen_random_uuid() values (no pgcrypto), returns the raw value
-- to nomi_scanner and stores only its SHA-256. The verdict function requires
-- the raw nonce, an unconsumed unexpired row and a live lease, then consumes
-- the proof. The table is readable by no application role: runtime cannot
-- SELECT it, so it can neither learn nor mint a nonce. A reclaim (expired
-- lease) invalidates the previous proof so a late callback for an abandoned
-- dispatch fails closed.
CREATE TABLE scan_job_dispatch_proof (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scan_job_id UUID NOT NULL
        REFERENCES supplier_attachment_scan_job(id) ON DELETE RESTRICT,
    nonce_hash CHAR(64) NOT NULL UNIQUE,
    issued_to TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ,
    invalidated_at TIMESTAMPTZ,
    CONSTRAINT ck_dispatch_proof_nonce CHECK (nonce_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_dispatch_proof_window CHECK (expires_at > issued_at),
    CONSTRAINT ck_dispatch_proof_single_outcome CHECK (
        NOT (consumed_at IS NOT NULL AND invalidated_at IS NOT NULL)
    )
);

CREATE UNIQUE INDEX uq_scan_job_dispatch_proof_active
    ON scan_job_dispatch_proof (scan_job_id)
    WHERE consumed_at IS NULL AND invalidated_at IS NULL;

-- C.5c maintenance authorization window. A database record of the temporary
-- break-glass authorization: which operator login, which ticket/reason, which
-- administrator granted it and when it ends. Repair functions require a
-- matching active row (session_user = operator_role, now() inside the window,
-- revoked_at IS NULL, ticket equals the caller's p_ticket). Administrators,
-- never the migration or the API, insert the row and grant the role membership.
CREATE TABLE maintenance_authorization (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    operator_role TEXT NOT NULL,
    ticket_ref VARCHAR(120) NOT NULL,
    reason TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    window_end TIMESTAMPTZ NOT NULL,
    granted_by_role TEXT NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_maintenance_auth_window CHECK (window_end > window_start),
    CONSTRAINT ck_maintenance_auth_fields CHECK (
        btrim(operator_role) <> '' AND btrim(ticket_ref) <> ''
        AND btrim(reason) <> '' AND btrim(granted_by_role) <> ''
    )
);

CREATE INDEX ix_maintenance_auth_operator_window
    ON maintenance_authorization (operator_role, window_end DESC)
    WHERE revoked_at IS NULL;

-- C.5c2 exception approval for an owner transfer with NO verifiable business
-- relation. Default owner repair requires a relation between the old and new
-- enterprise (active cooperation, a shared active factory, an existing asset
-- relation, attachment evidence, or product-image evidence). Only when none
-- exists may the operator pass this approval id. The row is created by an
-- administrator before the repair, names two distinct approvers, and is
-- consumed in the repair transaction. The operator cannot approve their own
-- exception. No application role has table access.
CREATE TABLE maintenance_exception_approval (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    repair_action VARCHAR(80) NOT NULL,
    asset_id UUID NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
    from_enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    to_enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    ticket_ref VARCHAR(120) NOT NULL,
    reason TEXT NOT NULL,
    requested_by_role TEXT NOT NULL,
    requested_by_subject TEXT NOT NULL,
    approved_by_role TEXT NOT NULL,
    approved_by_subject TEXT NOT NULL,
    second_approver_role TEXT NOT NULL,
    second_approver_subject TEXT NOT NULL,
    approval_source VARCHAR(120) NOT NULL,
    approval_reference VARCHAR(240) NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ,
    CONSTRAINT ck_exception_action CHECK (
        repair_action = 'file_asset.repair_owner'
    ),
    CONSTRAINT ck_exception_distinct_enterprises CHECK (
        from_enterprise_id <> to_enterprise_id
    ),
    CONSTRAINT ck_exception_two_approvers CHECK (
        approved_by_role <> second_approver_role
        AND approved_by_subject <> second_approver_subject
        AND requested_by_subject <> approved_by_subject
        AND requested_by_subject <> second_approver_subject
    ),
    CONSTRAINT ck_exception_window CHECK (expires_at > approved_at),
    CONSTRAINT ck_exception_fields CHECK (
        btrim(ticket_ref) <> '' AND btrim(reason) <> ''
        AND btrim(requested_by_role) <> '' AND btrim(requested_by_subject) <> ''
        AND btrim(approved_by_role) <> '' AND btrim(approved_by_subject) <> ''
        AND btrim(second_approver_role) <> '' AND btrim(second_approver_subject) <> ''
        AND btrim(approval_source) <> '' AND btrim(approval_reference) <> ''
    )
);

CREATE INDEX ix_exception_approval_asset_window
    ON maintenance_exception_approval (asset_id, expires_at DESC)
    WHERE consumed_at IS NULL;

-- C.5d audit columns for maintenance repairs. The existing table only has a
-- nullable account id and a free-text actor_type. These columns record the
-- real database principal, the function owner, the authorization row, the
-- exception approval (when used) and the ticket, so an audit row cannot be
-- detached from who ran it, under which window, and with which approval.
ALTER TABLE platform_audit_event
    ADD COLUMN actor_db_role VARCHAR(63),
    ADD COLUMN actor_db_session_user VARCHAR(63),
    ADD COLUMN authorization_id UUID
        REFERENCES maintenance_authorization(id) ON DELETE RESTRICT,
    ADD COLUMN exception_approval_id UUID
        REFERENCES maintenance_exception_approval(id) ON DELETE RESTRICT,
    ADD COLUMN ticket_ref VARCHAR(120);

-- C.6 relation target and uniqueness. The relation type set is aligned with
-- the shipped callers: workbench_product_media.py already inserts
-- relation_type='product_image' with product_id, so it must be a first-class
-- target type. Any other type is rejected by the absence of a matching branch.
ALTER TABLE file_asset_relation
    ADD CONSTRAINT ck_file_asset_relation_exactly_one_target CHECK (
        (relation_type = 'enterprise_document'
         AND enterprise_id IS NOT NULL
         AND factory_profile_id IS NULL
         AND product_id IS NULL)
        OR (relation_type = 'factory_document'
            AND enterprise_id IS NULL
            AND factory_profile_id IS NOT NULL
            AND product_id IS NULL)
        OR (relation_type = 'product_document'
            AND enterprise_id IS NULL
            AND factory_profile_id IS NULL
            AND product_id IS NOT NULL)
        OR (relation_type = 'product_image'
            AND enterprise_id IS NULL
            AND factory_profile_id IS NULL
            AND product_id IS NOT NULL)
    );

CREATE UNIQUE INDEX uq_file_asset_relation_enterprise
    ON file_asset_relation (file_asset_id, relation_type, enterprise_id)
    WHERE enterprise_id IS NOT NULL;

CREATE UNIQUE INDEX uq_file_asset_relation_factory
    ON file_asset_relation (file_asset_id, relation_type, factory_profile_id)
    WHERE factory_profile_id IS NOT NULL;

CREATE UNIQUE INDEX uq_file_asset_relation_product
    ON file_asset_relation (file_asset_id, relation_type, product_id)
    WHERE product_id IS NOT NULL;

-- ===========================================================================
-- PART D — Deterministic backfills (no min()/max()/arbitrary choice)
-- ===========================================================================
-- Run PART B blocks first; they abort the migration on any conflict. Read-only preview: §11.28 / ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql.
--
-- STAGE ORDER (PR8-STAGE-COMPATIBILITY-REPAIR-001; see design §11.13):
--   * D.1, D.2, D.3 run in stage 1. They touch pre-existing rows only and are
--     idempotent. D.1 deliberately does NOT add a constraint.
--   * D.1a runs in stage 3, in the same transaction as
--     ck_file_asset_owner_required. It re-runs the D.1 candidate query over
--     rows created during stages 1-2 (the legacy adapter still inserts
--     enterprise_owned assets without an owner) and then fails closed if any
--     enterprise_owned row remains unresolved.

-- D.1 owner backfill (stage 1): only assets with exactly one distinct
-- candidate owner. The CHECK is NOT created here: the legacy adapter keeps
-- inserting enterprise_owned assets without owner_enterprise_id until the
-- stage-3 cutover, so a stage-1 constraint would break the live upload path.
WITH candidates AS (
    SELECT a.file_asset_id, sa.enterprise_id
    FROM supplier_application_attachment a
    JOIN supplier_application sa ON sa.id = a.application_id
    WHERE sa.enterprise_id IS NOT NULL
    UNION
    SELECT r.file_asset_id, r.enterprise_id
    FROM file_asset_relation r
    WHERE r.enterprise_id IS NOT NULL
    UNION
    SELECT r.file_asset_id, efr.enterprise_id
    FROM file_asset_relation r
    JOIN enterprise_factory_relation efr
      ON efr.factory_profile_id = r.factory_profile_id
     AND efr.relation_status = 'active'
    UNION
    SELECT r.file_asset_id, p.enterprise_id
    FROM file_asset_relation r
    JOIN product p ON p.id = r.product_id
    UNION
    SELECT pi.file_asset_id, pi.enterprise_id
    FROM product_image pi
), counted AS (
    SELECT file_asset_id, enterprise_id,
           count(*) OVER (PARTITION BY file_asset_id) AS candidate_count
    FROM (SELECT DISTINCT file_asset_id, enterprise_id FROM candidates) d
)
UPDATE file_asset fa
SET owner_enterprise_id = counted.enterprise_id
FROM counted
WHERE fa.id = counted.file_asset_id
  AND counted.candidate_count = 1
  AND fa.ownership_scope = 'enterprise_owned'
  AND fa.owner_enterprise_id IS NULL;

-- D.1a interim owner re-backfill + fail-closed preflight (STAGE 3 ONLY).
-- Runs immediately before the constraint, in the same transaction. It covers
-- every enterprise_owned asset created after stage 1, including rows written
-- by the legacy adapter during stages 1-2. Every legacy enterprise upload also
-- writes one projection that carries the enterprise
-- (supplier_application_attachment -> supplier_application.enterprise_id, a
-- relation row -> enterprise/factory/product, or product_image.enterprise_id),
-- so each interim asset has exactly one candidate here. A row with zero or
-- more than one distinct candidate is NOT defaulted: the transaction aborts and
-- the operator resolves it with nomi_repair_file_asset_owner (E.9b).
--
-- Take the write-exclusion lock BEFORE the candidate UPDATE and the preflight
-- (DB-ARCH-001 Revision 10 P2). LOCK TABLE ... ACCESS EXCLUSIVE is held until
-- COMMIT, so the UPDATE, the unresolved preflight, ADD CONSTRAINT and
-- VALIDATE all run under one lock: no writer can insert between the preflight
-- and the constraint, and the §11.13 no-write-window argument matches the
-- statement order. Must run inside the migration transaction (Alembic does).
-- The lock blocks all file_asset readers/writers until COMMIT; see §11.13
-- "Lock impact and deployment preconditions" for the drain/window rules.
LOCK TABLE public.file_asset IN ACCESS EXCLUSIVE MODE;

WITH candidates AS (
    SELECT a.file_asset_id, sa.enterprise_id
    FROM supplier_application_attachment a
    JOIN supplier_application sa ON sa.id = a.application_id
    WHERE sa.enterprise_id IS NOT NULL
    UNION
    SELECT r.file_asset_id, r.enterprise_id
    FROM file_asset_relation r
    WHERE r.enterprise_id IS NOT NULL
    UNION
    SELECT r.file_asset_id, efr.enterprise_id
    FROM file_asset_relation r
    JOIN enterprise_factory_relation efr
      ON efr.factory_profile_id = r.factory_profile_id
     AND efr.relation_status = 'active'
    UNION
    SELECT r.file_asset_id, p.enterprise_id
    FROM file_asset_relation r
    JOIN product p ON p.id = r.product_id
    UNION
    SELECT pi.file_asset_id, pi.enterprise_id
    FROM product_image pi
), counted AS (
    SELECT file_asset_id, enterprise_id,
           count(*) OVER (PARTITION BY file_asset_id) AS candidate_count
    FROM (SELECT DISTINCT file_asset_id, enterprise_id FROM candidates) d
)
UPDATE file_asset fa
SET owner_enterprise_id = counted.enterprise_id
FROM counted
WHERE fa.id = counted.file_asset_id
  AND counted.candidate_count = 1
  AND fa.ownership_scope = 'enterprise_owned'
  AND fa.owner_enterprise_id IS NULL;

DO $$
DECLARE
    unresolved bigint;
BEGIN
    SELECT count(*) INTO unresolved
    FROM file_asset
    WHERE ownership_scope = 'enterprise_owned'
      AND owner_enterprise_id IS NULL;

    IF unresolved > 0 THEN
        RAISE EXCEPTION
            'D.1a: % enterprise_owned asset(s) still have no provable owner; resolve them with nomi_repair_file_asset_owner before stage 3',
            unresolved;
    END IF;
END;
$$;

-- Stage 3 constraint (same transaction, after D.1a). Applicant-owned rows keep
-- owner_enterprise_id = NULL at every stage; the predicate only constrains
-- enterprise-owned rows. The ACCESS EXCLUSIVE lock was taken at the start of
-- D.1a and is still held here, so ADD CONSTRAINT does not widen the exclusion
-- window: any writer that committed before the lock is covered by the D.1a
-- UPDATE/preflight, any writer that arrives during the lock blocks, and every
-- writer after COMMIT is evaluated against the active CHECK. The only writer
-- that could produce a violating enterprise_owned row is the legacy adapter,
-- which the stage-3 deployment gate has removed; if a deploy violates the
-- gate, VALIDATE fails closed and the migration rolls back.
ALTER TABLE file_asset
    ADD CONSTRAINT ck_file_asset_owner_required
    CHECK (ownership_scope <> 'enterprise_owned' OR owner_enterprise_id IS NOT NULL)
    NOT VALID;

ALTER TABLE file_asset VALIDATE CONSTRAINT ck_file_asset_owner_required;

-- D.2 version metadata backfill: exactly one distinct (file_name, mime) pair.
WITH pairs AS (
    SELECT DISTINCT file_asset_version_id, file_name, detected_mime_type
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND deleted_at IS NULL
), counted AS (
    SELECT file_asset_version_id, file_name, detected_mime_type,
           count(*) OVER (PARTITION BY file_asset_version_id) AS pair_count
    FROM pairs
)
UPDATE file_asset_version v
SET original_name = counted.file_name,
    detected_mime_type = counted.detected_mime_type
FROM counted
WHERE v.id = counted.file_asset_version_id
  AND counted.pair_count = 1
  AND v.original_name IS NULL
  AND v.detected_mime_type IS NULL;

-- D.3 canonical scan-state backfill.
-- Uses the real 0003 CHECK domains (asserted by B.9):
--   attachment_status: pending_validation | available | quarantined |
--                      rejected | deleted | legacy_unverified
--   scan_status:       not_scanned | pending | clean | infected | error | unknown
-- There is no attachment_status value 'unavailable'; revision 3 incorrectly
-- assumed one and mapped those branches to unknown. The mapping table below is
-- exhaustive for recognized pairs and defaults every unrecognized pair to
-- unknown/unavailable (never clean).
-- B.3 guarantees one distinct pair per version; a version with more than one
-- pair is mapped to unknown/unavailable here and is a hard blocker in B.3.
-- Deleted projections (deleted_at IS NOT NULL) are excluded; a 'deleted'
-- status without deleted_at is rejected by B.11. A version with no attachment
-- is not_scanned/unavailable unless a live job exists, then pending/unavailable.
-- NULL version digest can never become clean. ON CONFLICT DO NOTHING makes
-- reruns idempotent.
WITH pairs AS (
    SELECT DISTINCT file_asset_version_id, scan_status, attachment_status
    FROM supplier_application_attachment
    WHERE file_asset_version_id IS NOT NULL
      AND deleted_at IS NULL
), counted AS (
    SELECT file_asset_version_id, scan_status, attachment_status,
           count(*) OVER (PARTITION BY file_asset_version_id) AS pair_count
    FROM pairs
), unique_pairs AS (
    SELECT file_asset_version_id, scan_status, attachment_status
    FROM counted
    WHERE pair_count = 1
), conflicting AS (
    SELECT DISTINCT file_asset_version_id
    FROM counted
    WHERE pair_count > 1
), live_job AS (
    SELECT DISTINCT file_asset_version_id
    FROM supplier_attachment_scan_job
    WHERE status IN ('queued', 'submitted')
), mapping(scan_status, attachment_status, canonical_scan, canonical_availability) AS (
    VALUES
        ('clean',       'available',          'clean',       'available'),
        ('infected',    'quarantined',        'infected',    'quarantined'),
        -- An infected verdict stays infected/quarantined even when the legacy
        -- attachment projection was not updated to quarantined. Quarantine is
        -- the fail-closed container; it never exposes the version.
        ('infected',    'pending_validation', 'infected',    'quarantined'),
        ('infected',    'available',          'infected',    'quarantined'),
        ('infected',    'rejected',           'infected',    'quarantined'),
        ('infected',    'legacy_unverified',  'infected',    'quarantined'),
        ('infected',    'deleted',            'infected',    'quarantined'),
        ('pending',     'pending_validation', 'pending',     'unavailable'),
        ('error',       'pending_validation', 'error',       'unavailable'),
        ('not_scanned', 'pending_validation', 'not_scanned', 'unavailable'),
        ('unknown',     'pending_validation', 'unknown',     'unavailable'),
        ('not_scanned', 'legacy_unverified',  'not_scanned', 'unavailable'),
        ('unknown',     'legacy_unverified',  'unknown',     'unavailable'),
        ('not_scanned', 'rejected',           'unknown',     'unavailable'),
        ('error',       'rejected',           'unknown',     'unavailable'),
        ('unknown',     'rejected',           'unknown',     'unavailable'),
        ('not_scanned', 'deleted',            'unknown',     'unavailable'),
        ('error',       'deleted',            'unknown',     'unavailable'),
        ('unknown',     'deleted',            'unknown',     'unavailable')
)
INSERT INTO file_asset_version_scan_state
    (file_asset_version_id, scan_status, availability_status, policy_code, updated_at)
SELECT v.id,
       CASE
           WHEN v.sha256 IS NULL THEN 'not_scanned'
           WHEN cf.file_asset_version_id IS NOT NULL THEN 'unknown'
           WHEN u.file_asset_version_id IS NULL
            AND l.file_asset_version_id IS NOT NULL THEN 'pending'
           WHEN u.file_asset_version_id IS NULL THEN 'not_scanned'
           ELSE COALESCE(m.canonical_scan, 'unknown')
       END,
       CASE
           WHEN v.sha256 IS NOT NULL
            AND m.canonical_availability = 'available' THEN 'available'
           WHEN v.sha256 IS NOT NULL
            AND m.canonical_availability = 'quarantined' THEN 'quarantined'
           ELSE 'unavailable'
       END,
       'default_v1',
       now()
FROM file_asset_version v
LEFT JOIN unique_pairs u
  ON u.file_asset_version_id = v.id
LEFT JOIN conflicting cf
  ON cf.file_asset_version_id = v.id
LEFT JOIN mapping m
  ON m.scan_status = u.scan_status
 AND m.attachment_status = u.attachment_status
LEFT JOIN live_job l
  ON l.file_asset_version_id = v.id
ON CONFLICT (file_asset_version_id) DO NOTHING;

-- ===========================================================================
-- PART E — Functions, triggers and controlled write paths
-- ===========================================================================

-- E.1 owner guard. INSERT is allowed only for the migration role, which means
-- through the SECURITY DEFINER completion function or a controlled repair
-- function. Maintenance has no direct table privilege or trigger allowance.
CREATE OR REPLACE FUNCTION nomi_guard_file_asset_owner()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.ownership_scope = 'enterprise_owned' AND NEW.owner_enterprise_id IS NULL THEN
            RAISE EXCEPTION 'enterprise_owned file_asset requires owner_enterprise_id';
        END IF;
        IF current_user <> 'nomi_migration' THEN
            RAISE EXCEPTION
                'file_asset rows may only be created through the controlled upload completion path';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.owner_enterprise_id IS DISTINCT FROM NEW.owner_enterprise_id
       AND current_user <> 'nomi_migration'
    THEN
        RAISE EXCEPTION 'file_asset owner is immutable outside the controlled repair function';
    END IF;
    IF NEW.ownership_scope = 'enterprise_owned' AND NEW.owner_enterprise_id IS NULL THEN
        RAISE EXCEPTION 'enterprise_owned file_asset cannot lose its owner';
    END IF;
    RETURN NEW;
END;
$$;

-- DEPLOYMENT GATE: create this trigger only after the API no longer inserts
-- file_asset rows through nomi_runtime (stage 3, after the completion-function
-- cutover). Enabling it in the same release as the schema while the legacy
-- upload path still runs as nomi_runtime would make every legacy upload fail
-- with 500. See §11.13.
CREATE TRIGGER trg_guard_file_asset_owner
    BEFORE INSERT OR UPDATE ON file_asset
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_file_asset_owner();

-- E.2 version immutability. Deletion is allowed only inside the controlled
-- SECURITY DEFINER repair function owned by nomi_migration.
CREATE OR REPLACE FUNCTION nomi_reject_file_asset_version_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF current_user = 'nomi_migration' THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'file_asset_version is append-only outside the controlled repair function';
    END IF;
    IF NEW.file_asset_id IS DISTINCT FROM OLD.file_asset_id
       OR NEW.version_no IS DISTINCT FROM OLD.version_no
       OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
       OR NEW.sha256 IS DISTINCT FROM OLD.sha256
       OR NEW.byte_size IS DISTINCT FROM OLD.byte_size
       OR NEW.original_name IS DISTINCT FROM OLD.original_name
       OR NEW.detected_mime_type IS DISTINCT FROM OLD.detected_mime_type
    THEN
        RAISE EXCEPTION 'file_asset_version content identity is immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_file_asset_version_immutable
    BEFORE UPDATE OR DELETE ON file_asset_version
    FOR EACH ROW
    EXECUTE FUNCTION nomi_reject_file_asset_version_mutation();

-- E.3a upload-session intent guard. Creation and retargeting are separate
-- concerns: the session row is the authoritative owner/purpose/target binding,
-- so an API bug or a compromised runtime cannot create a session for another
-- enterprise, product or application, nor retarget an existing session after
-- validation. The composite FKs re-check product/model/variant ownership and
-- hierarchy; this trigger additionally proves:
--   * product_image: active writer membership for the session enterprise;
--   * supplier_application_attachment: the creator is the applicant account
--     for an enterprise-less (new_supplier) application, or an active writer
--     of the application's enterprise for an existing application; and the
--     application is still editable (draft / supplement_required).
--
-- Lock policy (OWN-019/OWN-024). Creation, completion and replay must
-- linearize with membership revocation, membership downgrade and enterprise
-- suspension. The canonical order is:
--   upload_session row -> enterprise row -> enterprise_membership row ->
--   supplier_application row -> file_asset row
-- E.3a takes the enterprise row and then the membership row FOR SHARE before
-- the insert commits, so a revocation either waits for this short creation
-- transaction or is already visible and rejects the insert. E.4 takes the same
-- locks in the same order. Enterprise before membership is required because
-- the controlled membership writers (E.11) and the deferred
-- nomi_assert_enterprise_owner trigger lock the enterprise row first; taking
-- membership first here would invert that order and deadlock with an
-- invitation/accept/role-change transaction. Any other transaction that
-- touches both an upload_session row and membership state must use this order
-- too; a pure membership revocation only locks the membership row and
-- therefore cannot deadlock with completion.
CREATE OR REPLACE FUNCTION nomi_guard_upload_session()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_application supplier_application%ROWTYPE;
    v_membership_status text;
    v_membership_role text;
    v_enterprise_status text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF current_user <> 'nomi_migration' THEN
            IF NEW.owner_kind IS DISTINCT FROM OLD.owner_kind
               OR NEW.owner_enterprise_id IS DISTINCT FROM OLD.owner_enterprise_id
               OR NEW.purpose IS DISTINCT FROM OLD.purpose
               OR NEW.product_id IS DISTINCT FROM OLD.product_id
               OR NEW.model_id IS DISTINCT FROM OLD.model_id
               OR NEW.variant_id IS DISTINCT FROM OLD.variant_id
               OR NEW.application_id IS DISTINCT FROM OLD.application_id
               OR NEW.step_code IS DISTINCT FROM OLD.step_code
               OR NEW.attachment_category IS DISTINCT FROM OLD.attachment_category
               OR NEW.token_hash IS DISTINCT FROM OLD.token_hash
               OR NEW.provider_id IS DISTINCT FROM OLD.provider_id
               OR NEW.asset_id IS DISTINCT FROM OLD.asset_id
               OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
               OR NEW.object_sha256 IS DISTINCT FROM OLD.object_sha256
               OR NEW.byte_size IS DISTINCT FROM OLD.byte_size
               OR NEW.detected_mime_type IS DISTINCT FROM OLD.detected_mime_type
               OR NEW.original_name IS DISTINCT FROM OLD.original_name
               OR NEW.created_by_account_id IS DISTINCT FROM OLD.created_by_account_id
               OR NEW.created_by_membership_id IS DISTINCT FROM OLD.created_by_membership_id
               OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
               OR NEW.consumed_at IS DISTINCT FROM OLD.consumed_at
               OR NEW.consumed_asset_id IS DISTINCT FROM OLD.consumed_asset_id
               OR NEW.consumed_version_id IS DISTINCT FROM OLD.consumed_version_id
               OR NEW.consumed_attachment_id IS DISTINCT FROM OLD.consumed_attachment_id
               OR NEW.consumed_scan_job_id IS DISTINCT FROM OLD.consumed_scan_job_id
            THEN
                RAISE EXCEPTION 'upload session intent is immutable after creation';
            END IF;
            -- Revocation is one-way for runtime: NULL -> timestamp once, and
            -- never back to NULL or a different timestamp. Migration/maintenance
            -- may repair it outside this branch.
            IF NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
                IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL THEN
                    RAISE EXCEPTION 'upload session revocation is one-way';
                END IF;
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.purpose NOT IN ('product_image', 'supplier_application_attachment') THEN
        RAISE EXCEPTION 'unsupported upload session purpose: %', NEW.purpose;
    END IF;

    IF NEW.purpose = 'product_image' THEN
        IF NEW.owner_kind <> 'enterprise' OR NEW.owner_enterprise_id IS NULL THEN
            RAISE EXCEPTION 'product_image session requires an enterprise owner';
        END IF;
        IF NEW.asset_id IS NOT NULL AND NOT EXISTS (
            SELECT 1
            FROM file_asset fa
            WHERE fa.id = NEW.asset_id
              AND fa.owner_enterprise_id = NEW.owner_enterprise_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
        ) THEN
            RAISE EXCEPTION 'replacement session asset must belong to the session enterprise';
        END IF;
        IF NEW.detected_mime_type NOT IN ('image/jpeg', 'image/png') THEN
            RAISE EXCEPTION 'product_image session requires an image MIME type';
        END IF;
        -- Canonical order: enterprise first, then the exact membership row
        -- recorded in the session. A concurrent revocation/downgrade UPDATE
        -- waits for this share lock and, if it already committed, the re-read
        -- below sees the new status/role and rejects the session. Selecting by
        -- the immutable id avoids ambiguity with history rows (a membership
        -- pair may have revoked rows plus one active row; only the session's
        -- own row is authoritative).
        SELECT e.record_status
        INTO v_enterprise_status
        FROM enterprise e
        WHERE e.id = NEW.owner_enterprise_id
        FOR SHARE;
        IF NOT FOUND OR v_enterprise_status <> 'active' THEN
            RAISE EXCEPTION 'upload session enterprise must be active';
        END IF;
        SELECT m.membership_status, m.membership_role
        INTO v_membership_status, v_membership_role
        FROM enterprise_membership m
        WHERE m.id = NEW.created_by_membership_id
          AND m.user_account_id = NEW.created_by_account_id
          AND m.enterprise_id = NEW.owner_enterprise_id
        FOR SHARE;
        IF NOT FOUND
           OR v_membership_status <> 'active'
           OR v_membership_role NOT IN ('owner', 'admin', 'editor')
        THEN
            RAISE EXCEPTION
                'upload session requires an active writer membership for the session enterprise';
        END IF;
        IF NEW.product_id IS NULL OR NOT EXISTS (
            SELECT 1
            FROM product p
            WHERE p.id = NEW.product_id
              AND p.enterprise_id = NEW.owner_enterprise_id
        ) THEN
            RAISE EXCEPTION
                'upload session product must belong to the session enterprise';
        END IF;
        RETURN NEW;
    END IF;

    -- supplier_application_attachment
    IF NEW.asset_id IS NOT NULL THEN
        RAISE EXCEPTION 'application attachment sessions never replace an existing asset';
    END IF;
    IF NEW.detected_mime_type NOT IN ('application/pdf', 'image/jpeg', 'image/png') THEN
        RAISE EXCEPTION 'application attachment session requires pdf/jpeg/png';
    END IF;
    -- This read is intentionally unlocked: the application status here is an
    -- early, advisory check only (it tells the caller that a session would be
    -- pointless). Completion re-reads the application FOR SHARE and is the
    -- authoritative gate; locking it here would invert the canonical lock
    -- order listed above.
    SELECT * INTO v_application
    FROM supplier_application sa
    WHERE sa.id = NEW.application_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'upload session application does not exist';
    END IF;
    IF v_application.status NOT IN ('draft', 'supplement_required') THEN
        RAISE EXCEPTION 'attachments may only be added to an editable application';
    END IF;
    IF v_application.enterprise_id IS NULL THEN
        IF NEW.owner_kind <> 'applicant'
           OR NEW.created_by_account_id <> v_application.applicant_account_id
        THEN
            RAISE EXCEPTION
                'enterprise-less application requires the applicant account as owner';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.owner_kind <> 'enterprise'
       OR NEW.owner_enterprise_id <> v_application.enterprise_id
    THEN
        RAISE EXCEPTION
            'application attachment session must use the application enterprise';
    END IF;
    -- Canonical order: enterprise, then membership (E.11 writers and the
    -- deferred owner-guard trigger lock enterprise first).
    SELECT e.record_status
    INTO v_enterprise_status
    FROM enterprise e
    WHERE e.id = NEW.owner_enterprise_id
    FOR SHARE;
    IF NOT FOUND OR v_enterprise_status <> 'active' THEN
        RAISE EXCEPTION 'upload session enterprise must be active';
    END IF;
    SELECT m.membership_status, m.membership_role
    INTO v_membership_status, v_membership_role
    FROM enterprise_membership m
    WHERE m.id = NEW.created_by_membership_id
      AND m.user_account_id = NEW.created_by_account_id
      AND m.enterprise_id = NEW.owner_enterprise_id
    FOR SHARE;
    IF NOT FOUND
       OR v_membership_status <> 'active'
       OR v_membership_role NOT IN ('owner', 'admin', 'editor')
    THEN
        RAISE EXCEPTION
            'upload session requires an active writer membership for the application enterprise';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_upload_session
    BEFORE INSERT OR UPDATE ON upload_session
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_upload_session();

-- E.3 digest guards: an attachment or job pointing at a version must carry the
-- version's exact digest, and a NULL version digest is never eligible.
CREATE OR REPLACE FUNCTION nomi_require_attachment_version_digest()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_sha256 char(64);
BEGIN
    IF NEW.file_asset_version_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT sha256 INTO v_sha256
    FROM file_asset_version
    WHERE id = NEW.file_asset_version_id;
    IF v_sha256 IS NULL OR NEW.sha256 IS DISTINCT FROM v_sha256 THEN
        RAISE EXCEPTION
            'attachment digest must equal file_asset_version.sha256 for version %',
            NEW.file_asset_version_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_attachment_version_digest
    BEFORE INSERT OR UPDATE ON supplier_application_attachment
    FOR EACH ROW EXECUTE FUNCTION nomi_require_attachment_version_digest();

CREATE OR REPLACE FUNCTION nomi_require_scan_job_version_digest()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_sha256 char(64);
BEGIN
    SELECT sha256 INTO v_sha256
    FROM file_asset_version
    WHERE id = NEW.file_asset_version_id;
    IF v_sha256 IS NULL OR NEW.object_sha256 IS DISTINCT FROM v_sha256 THEN
        RAISE EXCEPTION
            'scan job digest must equal file_asset_version.sha256 for version %',
            NEW.file_asset_version_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_scan_job_version_digest
    BEFORE INSERT OR UPDATE ON supplier_attachment_scan_job
    FOR EACH ROW EXECUTE FUNCTION nomi_require_scan_job_version_digest();

-- E.4 controlled upload completion. This is the only path that inserts a
-- file_asset or a file_asset_version, and (for supplier application evidence)
-- the only path that inserts a supplier_application_attachment row. It runs in
-- the caller's transaction: any failure rolls back every insert and the
-- session consumption. It serves both session purposes:
--   * product_image: enterprise-owned asset/version + canonical pending state
--     + scan job with attachment_id NULL; binding happens later (E.6);
--   * supplier_application_attachment: enterprise-owned or applicant-owned
--     asset/version + canonical pending state + attachment projection
--     (attachment_status pending_validation, scan_status pending) + scan job
--     bound to the attachment and version.
-- Replay: a consumed session returns the same ids when the caller presents the
-- exact same account, content fingerprint and raw token (matching the legacy
-- intent replay contract); any other post-consumption call is rejected. Replay
-- is not a capability that survives revocation: the consumed branch is reached
-- only after the same authorization gate as first completion — the session is
-- not revoked, has not expired, (for enterprise sessions) its recorded
-- membership row is still an active writer and the enterprise is still active,
-- and (for application-bound sessions, applicant-owned included) the
-- application still exists, is still editable and is still bound to the same
-- applicant/enterprise. Revoking a consumed session or the uploader's
-- membership therefore stops further replays while leaving the already-created
-- asset/version/job intact; submitting the application ends the replay window
-- and returns an error instead of ids.
--
-- Concurrency (OWN-019): the session row is locked FOR UPDATE, then the
-- enterprise row and the membership row are locked FOR SHARE (canonical order,
-- see E.3a). A membership revocation or downgrade committed before completion
-- is visible to the locked re-read and rejects the call; a revocation that
-- arrives while completion holds the share lock waits for the completion
-- transaction to finish. The database therefore defines the linearization
-- order: share lock first means completion wins, exclusive lock first means
-- revocation wins — never an unlocked snapshot.
--
-- Token capability: the client passes the raw high-entropy token; the function
-- computes SHA-256 with the core `sha256`/`convert_to` functions and compares
-- the digest with token_hash. The stored hash is never accepted as the token,
-- so a runtime that SELECTs it cannot consume the session. The raw token is
-- not persisted, not returned and must never be logged. `p_account_id` is an
-- assertion about the application-layer principal, not proof of identity: the
-- shared nomi_runtime login cannot authenticate an end user at the database
-- layer (§11.18, §11.25).
CREATE OR REPLACE FUNCTION nomi_complete_upload_session(
    p_raw_token text,
    p_account_id uuid,
    p_object_sha256 text,
    p_storage_key text,
    p_byte_size bigint,
    p_detected_mime_type text,
    p_original_name text
) RETURNS TABLE (
    asset_id uuid,
    version_id uuid,
    scan_job_id uuid,
    attachment_id uuid,
    purpose text,
    product_id uuid,
    model_id uuid,
    variant_id uuid,
    application_id uuid
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_session upload_session%ROWTYPE;
    v_application supplier_application%ROWTYPE;
    v_asset_id uuid;
    v_version_id uuid;
    v_job_id uuid;
    v_attachment_id uuid;
    v_token_hash char(64);
    v_attempt integer := 1;
    v_idempotency_key char(64);
    v_membership_status text;
    v_membership_role text;
    v_enterprise_status text;
    v_fingerprint_ok boolean;
BEGIN
    IF p_raw_token IS NULL
       OR p_raw_token !~ '^[A-Za-z0-9_-]{20,200}$'
       OR p_object_sha256 !~ '^[0-9a-f]{64}$'
    THEN
        RAISE EXCEPTION 'invalid upload token or object digest';
    END IF;
    v_token_hash := encode(sha256(convert_to(p_raw_token, 'UTF8')), 'hex');

    SELECT * INTO v_session
    FROM upload_session s
    WHERE s.token_hash = v_token_hash
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'upload session not found';
    END IF;

    -- One authorization path for first completion and replay. The uploader is
    -- the account that created the intent; applicant sessions have no
    -- membership, enterprise sessions must still be an active writer of the
    -- owner enterprise.
    IF p_account_id <> v_session.created_by_account_id THEN
        RAISE EXCEPTION 'upload session belongs to another account';
    END IF;

    v_fingerprint_ok := p_object_sha256 = v_session.object_sha256
        AND p_storage_key = v_session.storage_key
        AND p_byte_size = v_session.byte_size
        AND p_detected_mime_type = v_session.detected_mime_type
        AND p_original_name = v_session.original_name;

    -- Revocation and expiry gate both first completion and replay.
    IF v_session.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'upload session revoked';
    END IF;
    IF v_session.expires_at <= now() THEN
        RAISE EXCEPTION 'upload session expired';
    END IF;

    -- Lock order: upload_session -> enterprise -> enterprise_membership ->
    -- supplier_application -> file_asset (see E.3a). The locked re-read is the
    -- linearization point against membership revocation/downgrade and
    -- enterprise suspension: a committed exclusive update is visible here and
    -- rejects the call, while an uncommitted one waits for this transaction.
    IF v_session.owner_kind = 'enterprise' THEN
        SELECT e.record_status
        INTO v_enterprise_status
        FROM enterprise e
        WHERE e.id = v_session.owner_enterprise_id
        FOR SHARE;
        IF NOT FOUND OR v_enterprise_status <> 'active' THEN
            RAISE EXCEPTION 'session enterprise is no longer active';
        END IF;
        SELECT m.membership_status, m.membership_role
        INTO v_membership_status, v_membership_role
        FROM enterprise_membership m
        WHERE m.id = v_session.created_by_membership_id
          AND m.user_account_id = p_account_id
          AND m.enterprise_id = v_session.owner_enterprise_id
        FOR SHARE;
        IF NOT FOUND
           OR v_membership_status <> 'active'
           OR v_membership_role NOT IN ('owner', 'admin', 'editor')
        THEN
            RAISE EXCEPTION 'active writer membership required for the session enterprise';
        END IF;
    END IF;

    -- OWN-022: application-bound sessions, applicant-owned included, run the
    -- same authoritative application gate before first completion AND replay.
    -- A consumed session must not become a way to keep returning attachment
    -- and application identifiers after the application left the editable
    -- state, or after its owner binding changed. The lock keeps the canonical
    -- order (application after enterprise/membership). Policy: once the
    -- application is submitted, exact replay returns an error, not ids; the
    -- upload step's idempotency window ends with the application's draft /
    -- supplement_required state.
    IF v_session.purpose = 'supplier_application_attachment' THEN
        SELECT * INTO v_application
        FROM supplier_application sa
        WHERE sa.id = v_session.application_id
        FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'upload session application no longer exists';
        END IF;
        IF v_application.status NOT IN ('draft', 'supplement_required') THEN
            RAISE EXCEPTION 'application is no longer editable';
        END IF;
        IF v_application.enterprise_id IS NULL THEN
            IF v_session.owner_kind <> 'applicant'
               OR v_session.created_by_account_id <> v_application.applicant_account_id
            THEN
                RAISE EXCEPTION 'application owner no longer matches the session';
            END IF;
        ELSE
            IF v_session.owner_kind <> 'enterprise'
               OR v_session.owner_enterprise_id <> v_application.enterprise_id
            THEN
                RAISE EXCEPTION 'application enterprise no longer matches the session';
            END IF;
        END IF;
    END IF;

    IF v_session.consumed_at IS NOT NULL THEN
        IF NOT v_fingerprint_ok THEN
            RAISE EXCEPTION 'upload session already consumed';
        END IF;
        RETURN QUERY SELECT
            v_session.consumed_asset_id, v_session.consumed_version_id,
            v_session.consumed_scan_job_id, v_session.consumed_attachment_id,
            v_session.purpose::text, v_session.product_id,
            v_session.model_id, v_session.variant_id, v_session.application_id;
        RETURN;
    END IF;

    IF NOT v_fingerprint_ok THEN
        RAISE EXCEPTION 'upload does not match the session intent';
    END IF;

    IF v_session.purpose = 'product_image' THEN
        -- Re-validate the immutable target at consumption time. The session FKs
        -- already prove ownership and hierarchy at creation; this re-read closes a
        -- later product/model/variant change and gives a stable error instead of a
        -- foreign-key failure in the caller transaction.
        IF p_detected_mime_type NOT IN ('image/jpeg', 'image/png') THEN
            RAISE EXCEPTION 'product_image completion requires an image MIME type';
        END IF;
        IF NOT EXISTS (
            SELECT 1
            FROM product p
            WHERE p.id = v_session.product_id
              AND p.enterprise_id = v_session.owner_enterprise_id
        ) THEN
            RAISE EXCEPTION
                'session product no longer belongs to the session enterprise';
        END IF;
        IF v_session.model_id IS NOT NULL AND NOT EXISTS (
            SELECT 1
            FROM product_model pm
            WHERE pm.id = v_session.model_id
              AND pm.product_id = v_session.product_id
        ) THEN
            RAISE EXCEPTION
                'session model no longer belongs to the session product';
        END IF;
        IF v_session.variant_id IS NOT NULL AND NOT EXISTS (
            SELECT 1
            FROM product_variant pv
            WHERE pv.id = v_session.variant_id
              AND pv.model_id = v_session.model_id
        ) THEN
            RAISE EXCEPTION
                'session variant no longer belongs to the session model';
        END IF;

        IF v_session.asset_id IS NOT NULL THEN
            SELECT fa.id INTO v_asset_id
            FROM file_asset fa
            WHERE fa.id = v_session.asset_id
              AND fa.owner_enterprise_id = v_session.owner_enterprise_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
            FOR UPDATE;
            IF v_asset_id IS NULL THEN
                RAISE EXCEPTION 'session asset is not owned by the session enterprise';
            END IF;
        END IF;
    ELSE
        -- supplier_application_attachment: the application rows were locked
        -- and re-validated above (before first completion and replay alike);
        -- only the purpose-specific MIME gate remains here.
        IF p_detected_mime_type NOT IN ('application/pdf', 'image/jpeg', 'image/png') THEN
            RAISE EXCEPTION 'application attachment requires pdf/jpeg/png';
        END IF;
    END IF;

    IF v_asset_id IS NULL THEN
        INSERT INTO file_asset
            (owner_enterprise_id, ownership_scope, visibility, original_name,
             mime_type, byte_size, sha256, storage_key, uploaded_by_account_id)
        VALUES
            (v_session.owner_enterprise_id,
             CASE WHEN v_session.owner_kind = 'enterprise'
                  THEN 'enterprise_owned' ELSE 'applicant_owned' END,
             'private', p_original_name, p_detected_mime_type, p_byte_size,
             p_object_sha256, p_storage_key, p_account_id)
        RETURNING id INTO v_asset_id;
    END IF;

    INSERT INTO file_asset_version
        (file_asset_id, version_no, storage_key, sha256, byte_size,
         original_name, detected_mime_type)
    SELECT v_asset_id,
           COALESCE(max(version_no), 0) + 1,
           p_storage_key, p_object_sha256, p_byte_size, p_original_name,
           p_detected_mime_type
    FROM file_asset_version
    WHERE file_asset_id = v_asset_id
    RETURNING id INTO v_version_id;

    INSERT INTO file_asset_version_scan_state
        (file_asset_version_id, scan_status, availability_status, policy_code)
    VALUES (v_version_id, 'pending', 'unavailable', 'default_v1');

    -- The legacy attachment projection is created here, in the same
    -- transaction. revision_id stays NULL until the submit path binds the
    -- immutable revision; E.4b makes that binding one-way.
    IF v_session.purpose = 'supplier_application_attachment' THEN
        INSERT INTO supplier_application_attachment
            (id, application_id, revision_id, step_code, storage_key, file_name,
             mime_type, file_size_bytes, uploaded_by_account_id,
             file_asset_id, file_asset_version_id, attachment_category,
             attachment_status, declared_mime_type, detected_mime_type,
             sha256, scan_status)
        VALUES
            (gen_random_uuid(), v_session.application_id, NULL, v_session.step_code,
             p_storage_key, p_original_name, p_detected_mime_type, p_byte_size,
             p_account_id, v_asset_id, v_version_id, v_session.attachment_category,
             'pending_validation', v_session.detected_mime_type,
             p_detected_mime_type, p_object_sha256, 'pending')
        RETURNING id INTO v_attachment_id;
    END IF;

    -- Identity is version-scoped: provider:version:policy:attempt. attachment_id
    -- is not part of the key; it is populated only for application sessions so
    -- the scan verdict can update the legacy projection in the same transaction.
    v_idempotency_key := encode(
        sha256(convert_to(
            v_session.provider_id || ':' || v_version_id::text || ':default_v1:' ||
            v_attempt::text, 'UTF8')),
        'hex');

    INSERT INTO supplier_attachment_scan_job
        (id, attachment_id, file_asset_version_id, object_sha256, provider_id,
         status, attempt_number, idempotency_key)
    VALUES
        (gen_random_uuid(), v_attachment_id, v_version_id, p_object_sha256,
         v_session.provider_id, 'queued', v_attempt, v_idempotency_key)
    RETURNING id INTO v_job_id;

    UPDATE upload_session
    SET consumed_at = now(),
        consumed_asset_id = v_asset_id,
        consumed_version_id = v_version_id,
        consumed_attachment_id = v_attachment_id,
        consumed_scan_job_id = v_job_id
    WHERE id = v_session.id;

    RETURN QUERY SELECT
        v_asset_id, v_version_id, v_job_id, v_attachment_id,
        v_session.purpose::text, v_session.product_id,
        v_session.model_id, v_session.variant_id, v_session.application_id;
END;
$$;

ALTER FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    OWNER TO nomi_migration;
-- The revision-4 draft returned seven columns and took the token hash; revision
-- 5 adds attachment_id, application_id, the raw-token parameter (hashed inside
-- the function) and consumed_scan_job_id. No draft has been executed. If a
-- disposable dev database ever applied the earlier shape, DROP the function
-- before applying this one, because CREATE OR REPLACE cannot change the OUT
-- column list (and the argument name change is cosmetic for the signature).
REVOKE ALL ON FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    TO nomi_runtime;

-- E.4b attachment revision binding is one-way and same-application. 0019
-- already enforces same-application through the composite FK
-- (revision_id, application_id) -> supplier_application_revision(id, application_id).
-- This trigger adds the missing lifecycle invariant: revision_id moves from
-- NULL to one immutable revision and can never be cleared or rebound. The
-- insert check also means the controlled completion path must create the
-- projection unbound; only the submit transaction may bind it. After stage 3
-- runtime keeps only column UPDATE(revision_id) on this table, so the trigger
-- is the invariant, not the authorization check.
CREATE OR REPLACE FUNCTION nomi_guard_attachment_revision_binding()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.revision_id IS NOT NULL THEN
            RAISE EXCEPTION
                'attachment revision must be bound by the submit path, not at insert';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.revision_id IS DISTINCT FROM OLD.revision_id THEN
        IF current_user = 'nomi_migration' THEN
            RETURN NEW;
        END IF;
        IF OLD.revision_id IS NOT NULL OR NEW.revision_id IS NULL THEN
            RAISE EXCEPTION 'attachment revision binding is one-way';
        END IF;
        IF NOT EXISTS (
            SELECT 1
            FROM supplier_application_revision r
            WHERE r.id = NEW.revision_id
              AND r.application_id = NEW.application_id
        ) THEN
            RAISE EXCEPTION 'attachment revision must belong to the same application';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_attachment_revision_binding
    BEFORE INSERT OR UPDATE ON supplier_application_attachment
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_attachment_revision_binding();

-- E.5 canonical scan verdict writer. Exactly one writer updates
-- file_asset_version_scan_state and the legacy attachment projection: this
-- SECURITY DEFINER function, called only by the trusted scanner callback
-- service under the nomi_scanner login. The scanner service is external and
-- only submits signed verdicts; it receives no database write role and no
-- table privileges (only EXECUTE on claim/verdict).
--
-- Trust boundary: the database does NOT verify the external provider's
-- signature or MAC. That is the trusted callback service's job, using a secret
-- that never reaches the database. What the database proves here is that the
-- verdict is bound to a one-time nonce issued by nomi_claim_scan_jobs to this
-- exact job and still inside its window. A runtime credential holder cannot
-- read the proof table or execute this function, so it cannot mint a clean
-- verdict. A scanner credential holder is, at the DB layer, the scanner; that
-- credential must live only in the callback service secret store and be
-- rotated on suspicion (see §11.18).
--
-- Callback contract: attachment_id is optional. It must be NULL for a
-- session-only job (job.attachment_id IS NULL) and must equal the job's value
-- when present; it is not part of the job identity. The legacy attachment
-- projection is derived from file_asset_version_id, so a session job can update
-- every non-deleted attachment of that version (zero or one in practice).
CREATE OR REPLACE FUNCTION nomi_apply_scan_verdict(
    p_job_id uuid,
    p_provider_id text,
    p_event_id text,
    p_body_sha256 text,
    p_object_sha256 text,
    p_verdict text,
    p_failure_code text,
    p_callback_timestamp bigint,
    p_dispatch_nonce text
) RETURNS TABLE (scan_status text, availability_status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_job supplier_attachment_scan_job%ROWTYPE;
    v_proof scan_job_dispatch_proof%ROWTYPE;
    v_nonce_hash char(64);
    v_version_sha256 char(64);
    v_scan_status text;
    v_availability text;
BEGIN
    -- The login, not just current_user (the definer), must be the scanner.
    IF session_user <> 'nomi_scanner' THEN
        RAISE EXCEPTION 'only the nomi_scanner service may apply scan verdicts'
            USING ERRCODE = '42501';
    END IF;
    IF p_dispatch_nonce IS NULL OR p_dispatch_nonce !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'a dispatch nonce is required for a verdict'
            USING ERRCODE = '42501';
    END IF;
    IF p_verdict NOT IN ('clean', 'malicious', 'error') THEN
        RAISE EXCEPTION 'unsupported verdict %', p_verdict;
    END IF;
    IF p_event_id IS NULL OR p_event_id = '' OR p_body_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'callback event id and body digest are required';
    END IF;

    SELECT * INTO v_job
    FROM supplier_attachment_scan_job j
    WHERE j.id = p_job_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'scan job not found';
    END IF;

    -- A callback event id is globally unique across jobs. A replay for a
    -- different job is a stable conflict (SQLSTATE 23505), mapped by the API to
    -- 409; it must not surface as an unhandled 500. Under concurrency the
    -- uq_supplier_scan_job_callback_event constraint is the final arbiter.
    IF EXISTS (
        SELECT 1
        FROM supplier_attachment_scan_job other
        WHERE other.callback_event_id = p_event_id
          AND other.id <> v_job.id
    ) THEN
        RAISE EXCEPTION 'scanner event id already used by another job'
            USING ERRCODE = '23505';
    END IF;

    IF v_job.provider_id <> p_provider_id THEN
        RAISE EXCEPTION 'scan job provider mismatch';
    END IF;

    -- Exact replay is idempotent; the same event id with different evidence is
    -- a conflict. Terminal jobs never accept a new event id. An exact replay
    -- writes nothing, so it does not need a fresh nonce (the original proof was
    -- consumed by the first delivery).
    IF v_job.callback_event_id IS NOT NULL THEN
        IF v_job.callback_event_id = p_event_id
           AND v_job.callback_body_sha256 = p_body_sha256 THEN
            RETURN QUERY
                SELECT s.scan_status::text, s.availability_status::text
                FROM file_asset_version_scan_state s
                WHERE s.file_asset_version_id = v_job.file_asset_version_id;
            RETURN;
        END IF;
        RAISE EXCEPTION 'scan job already has a different terminal callback';
    END IF;

    IF v_job.status <> 'submitted' THEN
        RAISE EXCEPTION 'scan job is not in a submitted lease';
    END IF;
    IF v_job.lease_expires_at IS NULL OR v_job.lease_expires_at <= now() THEN
        RAISE EXCEPTION 'scan job lease is stale';
    END IF;

    -- One-time dispatch proof. FOR UPDATE serialises two callbacks racing for
    -- the same job; the loser sees no active proof. The nonce is compared by
    -- hash so the table never stores the raw value. A reclaim invalidates the
    -- previous proof, so a callback for an abandoned dispatch cannot win.
    SELECT * INTO v_proof
    FROM scan_job_dispatch_proof p
    WHERE p.scan_job_id = v_job.id
      AND p.consumed_at IS NULL
      AND p.invalidated_at IS NULL
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'no active dispatch proof for this scan job'
            USING ERRCODE = '42501';
    END IF;

    v_nonce_hash := encode(
        sha256(convert_to(p_dispatch_nonce, 'UTF8')), 'hex');

    IF v_proof.nonce_hash IS DISTINCT FROM v_nonce_hash THEN
        RAISE EXCEPTION 'dispatch proof does not match the callback nonce'
            USING ERRCODE = '42501';
    END IF;
    IF v_proof.issued_to <> session_user THEN
        RAISE EXCEPTION 'dispatch proof was issued to another principal'
            USING ERRCODE = '42501';
    END IF;
    IF v_proof.expires_at <= now() THEN
        RAISE EXCEPTION 'dispatch proof expired';
    END IF;

    UPDATE scan_job_dispatch_proof
    SET consumed_at = now()
    WHERE id = v_proof.id;

    SELECT sha256 INTO v_version_sha256
    FROM file_asset_version
    WHERE id = v_job.file_asset_version_id;

    IF v_version_sha256 IS NULL
       OR v_job.object_sha256 IS DISTINCT FROM v_version_sha256
       OR p_object_sha256 IS DISTINCT FROM v_version_sha256
    THEN
        RAISE EXCEPTION 'callback digest does not match the version content identity';
    END IF;

    -- An infected canonical verdict is terminal for the automated lifecycle.
    -- Only a reviewed maintenance repair may clear it; a later clean callback
    -- for another job/attempt must not overwrite it.
    IF EXISTS (
        SELECT 1
        FROM file_asset_version_scan_state s
        WHERE s.file_asset_version_id = v_job.file_asset_version_id
          AND s.scan_status = 'infected'
    ) AND p_verdict <> 'malicious' THEN
        RAISE EXCEPTION
            'infected version requires a reviewed maintenance repair before another verdict';
    END IF;

    UPDATE supplier_attachment_scan_job
    SET status = CASE p_verdict
                     WHEN 'clean' THEN 'clean'
                     WHEN 'malicious' THEN 'infected'
                     ELSE 'error'
                 END,
        verdict = p_verdict,
        callback_event_id = p_event_id,
        callback_received_at = now(),
        callback_timestamp = p_callback_timestamp,
        callback_body_sha256 = p_body_sha256,
        failure_code = p_failure_code,
        lease_expires_at = NULL,
        updated_at = now()
    WHERE id = v_job.id;

    v_scan_status := CASE p_verdict
                         WHEN 'clean' THEN 'clean'
                         WHEN 'malicious' THEN 'infected'
                         ELSE 'error'
                     END;
    v_availability := CASE p_verdict
                          WHEN 'clean' THEN 'available'
                          WHEN 'malicious' THEN 'quarantined'
                          ELSE 'unavailable'
                      END;

    INSERT INTO file_asset_version_scan_state
        (file_asset_version_id, scan_status, availability_status, provider_code,
         policy_code, verdict_at, verified_at, last_scan_job_id, updated_at)
    VALUES
        (v_job.file_asset_version_id, v_scan_status, v_availability,
         p_provider_id, 'default_v1', now(), now(), v_job.id, now())
    ON CONFLICT (file_asset_version_id) DO UPDATE
    SET scan_status = EXCLUDED.scan_status,
        availability_status = EXCLUDED.availability_status,
        provider_code = EXCLUDED.provider_code,
        verdict_at = EXCLUDED.verdict_at,
        verified_at = EXCLUDED.verified_at,
        last_scan_job_id = EXCLUDED.last_scan_job_id,
        updated_at = now()
    WHERE file_asset_version_scan_state.scan_status <> 'infected'
       OR EXCLUDED.scan_status = 'infected';

    -- Projection rules:
    --  * malicious: every non-deleted attachment of the version is quarantined,
    --    regardless of its previous projection (security override).
    --  * clean/error: only pending_validation and legacy_unverified history rows
    --    follow the verdict. available/rejected/deleted history is not
    --    rewritten by this function; a later reviewed repair owns those cases.
    IF p_verdict = 'malicious' THEN
        UPDATE supplier_application_attachment
        SET attachment_status = 'quarantined',
            scan_status = 'infected',
            verified_at = NULL
        WHERE file_asset_version_id = v_job.file_asset_version_id
          AND deleted_at IS NULL;
    ELSE
        UPDATE supplier_application_attachment
        SET attachment_status = CASE p_verdict
                                    WHEN 'clean' THEN 'available'
                                    ELSE 'pending_validation'
                                END,
            scan_status = CASE p_verdict
                              WHEN 'clean' THEN 'clean'
                              ELSE 'error'
                          END,
            verified_at = CASE WHEN p_verdict = 'clean' THEN now() ELSE NULL END
        WHERE file_asset_version_id = v_job.file_asset_version_id
          AND deleted_at IS NULL
          AND attachment_status IN ('pending_validation', 'legacy_unverified');
    END IF;

    RETURN QUERY SELECT v_scan_status, v_availability;
END;
$$;

ALTER FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint, text)
    OWNER TO nomi_migration;
-- If an earlier draft signature (8 arguments, no nonce) was ever applied, the
-- implementation migration must DROP it explicitly; no draft has been executed,
-- so this document only defines the final signature.
REVOKE ALL ON FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint, text)
    FROM PUBLIC, nomi_runtime, nomi_maintenance;
GRANT EXECUTE ON FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint, text)
    TO nomi_scanner;

-- E.5a terminal-verdict guard. nomi_runtime has no UPDATE on the job table at
-- all (PART F); this trigger is defence in depth if a grant is ever restored by
-- mistake. Only the SECURITY DEFINER functions owned by nomi_migration may
-- write a terminal verdict or callback evidence. Dispatch claim/lease writes
-- also happen only inside those functions; there is no runtime path that can
-- set submitted/lease directly.
-- DEPLOYMENT GATE: enable this trigger only after the callback service calls
-- nomi_apply_scan_verdict (stage 3). The current legacy handler writes the job
-- directly and would fail closed with 500/42501 if the trigger ran first.
CREATE OR REPLACE FUNCTION nomi_guard_scan_job_terminal_state()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF current_user <> 'nomi_migration' THEN
        -- A previously terminal job is immutable for every non-owner writer.
        -- Checking only NEW would let a compromised writer downgrade
        -- clean/infected to error/queued/submitted.
        IF OLD.status IN ('clean', 'infected')
           OR OLD.verdict IN ('clean', 'malicious')
        THEN
            RAISE EXCEPTION
                'a terminal scan result cannot be changed by a non-owner role';
        END IF;
        IF NEW.status IN ('clean', 'infected')
           OR NEW.verdict IN ('clean', 'malicious')
        THEN
            RAISE EXCEPTION
                'terminal scan verdict may only be written by nomi_apply_scan_verdict';
        END IF;
        IF NEW.callback_event_id IS DISTINCT FROM OLD.callback_event_id
           OR NEW.callback_received_at IS DISTINCT FROM OLD.callback_received_at
           OR NEW.callback_timestamp IS DISTINCT FROM OLD.callback_timestamp
           OR NEW.callback_body_sha256 IS DISTINCT FROM OLD.callback_body_sha256
        THEN
            RAISE EXCEPTION
                'callback evidence may only be written by nomi_apply_scan_verdict';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_scan_job_terminal_state
    BEFORE UPDATE ON supplier_attachment_scan_job
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_scan_job_terminal_state();

-- E.5b job INSERT/DELETE guard. Jobs are created only by
-- nomi_complete_upload_session and nomi_enqueue_scan_job; both are owned by
-- nomi_migration. No application role may insert or delete a job, even if the
-- table grants are misconfigured again. Deletion conflicts with the audit
-- ledger and is not a supported lifecycle operation.
CREATE OR REPLACE FUNCTION nomi_guard_scan_job_insert_delete()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF current_user <> 'nomi_migration' THEN
        RAISE EXCEPTION
            'scan jobs may only be created or deleted through controlled functions'
            USING ERRCODE = '42501';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;

CREATE TRIGGER trg_guard_scan_job_insert_delete
    BEFORE INSERT OR DELETE ON supplier_attachment_scan_job
    FOR EACH ROW
    EXECUTE FUNCTION nomi_guard_scan_job_insert_delete();

-- E.5c controlled enqueue. The legacy attachment adapter and the session
-- completion path both create jobs through a definer function. Runtime keeps
-- EXECUTE on this function only: it can request a job for a version it can
-- already see, but cannot write a job row, choose a digest, or create a
-- terminal/lease state. Idempotency is version-scoped and excludes attachment
-- id, as in E.4.
--
-- TRUST BOUNDARY: p_asserted_actor_account_id is an APPLICATION-LAYER
-- assertion supplied by the trusted API after it has authenticated the HTTP
-- user. PostgreSQL only proves that the UUID belongs to some active writer of
-- the version owner/application enterprise; it cannot prove that the UUID is
-- the caller's authenticated principal, because the only database login here
-- is the shared nomi_runtime role. A compromised runtime credential can pass
-- any writer UUID it knows. This check limits accidental cross-tenant enqueue
-- by a correct caller; it is NOT database-level caller authentication and must
-- not be described as such. A DB-verified actor would require a separate
-- enqueue service identity (like nomi_scanner) or a runtime-unforgeable signed
-- assertion; that is out of scope for phase 1 and recorded as a residual.
CREATE OR REPLACE FUNCTION nomi_enqueue_scan_job(
    p_file_asset_version_id uuid,
    p_attachment_id uuid,
    p_provider_id text,
    p_asserted_actor_account_id uuid,
    p_attempt_number integer DEFAULT 1
) RETURNS TABLE (scan_job_id uuid, job_created boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_sha char(64);
    v_idempotency_key char(64);
    v_existing uuid;
    v_job uuid;
BEGIN
    IF session_user NOT IN ('nomi_runtime', 'nomi_migration') THEN
        RAISE EXCEPTION 'scan jobs may only be enqueued by the runtime adapter'
            USING ERRCODE = '42501';
    END IF;
    IF p_provider_id IS NULL OR btrim(p_provider_id) = '' THEN
        RAISE EXCEPTION 'provider id is required';
    END IF;
    IF p_asserted_actor_account_id IS NULL THEN
        RAISE EXCEPTION 'the acting account is required';
    END IF;
    IF p_attempt_number IS NULL OR p_attempt_number < 1 THEN
        RAISE EXCEPTION 'attempt number must be positive';
    END IF;

    SELECT sha256 INTO v_sha
    FROM file_asset_version
    WHERE id = p_file_asset_version_id;
    IF v_sha IS NULL THEN
        RAISE EXCEPTION 'file asset version % not found', p_file_asset_version_id;
    END IF;

    IF p_attachment_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM supplier_application_attachment a
        WHERE a.id = p_attachment_id
          AND a.file_asset_version_id = p_file_asset_version_id
          AND a.sha256 = v_sha
    ) THEN
        RAISE EXCEPTION 'attachment does not belong to the requested version';
    END IF;

    -- The asserted actor must be a writer either for the version owner (file
    -- center, product media) or for the application enterprise of a live
    -- attachment (legacy supplier path). This is a consistency check on a
    -- caller-supplied UUID, not proof that the HTTP principal is that account:
    -- the shared nomi_runtime login cannot attest it. API authorization remains
    -- the trust boundary for actor identity (see the comment above).
    IF NOT EXISTS (
        SELECT 1
        FROM file_asset_version v
        JOIN file_asset fa ON fa.id = v.file_asset_id
        JOIN enterprise_membership m
          ON m.enterprise_id = fa.owner_enterprise_id
         AND m.user_account_id = p_asserted_actor_account_id
         AND m.membership_status = 'active'
         AND m.membership_role IN ('owner', 'admin', 'editor')
        WHERE v.id = p_file_asset_version_id
    ) AND NOT EXISTS (
        SELECT 1
        FROM supplier_application_attachment a
        JOIN supplier_application sa ON sa.id = a.application_id
        JOIN enterprise_membership m
          ON m.enterprise_id = sa.enterprise_id
         AND m.user_account_id = p_asserted_actor_account_id
         AND m.membership_status = 'active'
         AND m.membership_role IN ('owner', 'admin', 'editor')
        WHERE a.file_asset_version_id = p_file_asset_version_id
          AND a.deleted_at IS NULL
    ) THEN
        RAISE EXCEPTION 'actor is not a writer for this version'
            USING ERRCODE = '42501';
    END IF;

    v_idempotency_key := encode(
        sha256(convert_to(
            p_provider_id || ':' || p_file_asset_version_id::text ||
            ':default_v1:' || p_attempt_number::text, 'UTF8')),
        'hex');

    SELECT id INTO v_existing
    FROM supplier_attachment_scan_job
    WHERE idempotency_key = v_idempotency_key;
    IF v_existing IS NOT NULL THEN
        RETURN QUERY SELECT v_existing, false;
        RETURN;
    END IF;

    -- Let the partial unique index arbitrate concurrent enqueues; this
    -- pre-check gives a stable message for the common case.
    IF EXISTS (
        SELECT 1 FROM supplier_attachment_scan_job
        WHERE file_asset_version_id = p_file_asset_version_id
          AND provider_id = p_provider_id
          AND status IN ('queued', 'submitted')
    ) THEN
        RAISE EXCEPTION 'an active scan job already exists for this version and provider'
            USING ERRCODE = '23505';
    END IF;

    INSERT INTO supplier_attachment_scan_job
        (id, attachment_id, file_asset_version_id, object_sha256, provider_id,
         status, attempt_number, idempotency_key, policy_code)
    VALUES
        (gen_random_uuid(), p_attachment_id, p_file_asset_version_id, v_sha,
         p_provider_id, 'queued', p_attempt_number, v_idempotency_key,
         'default_v1')
    RETURNING id INTO v_job;

    RETURN QUERY SELECT v_job, true;
END;
$$;

ALTER FUNCTION nomi_enqueue_scan_job(uuid, uuid, text, uuid, integer)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_enqueue_scan_job(uuid, uuid, text, uuid, integer)
    FROM PUBLIC, nomi_scanner, nomi_maintenance;
GRANT EXECUTE ON FUNCTION nomi_enqueue_scan_job(uuid, uuid, text, uuid, integer)
    TO nomi_runtime;

-- E.5d controlled claim/lease. Only nomi_scanner may claim. Each claim issues
-- one 64-hex nonce, stores its hash and invalidates any older active
-- proof for the job. The raw nonce is returned once to the scanner; the
-- verdict function requires it. A runtime-credential holder cannot execute
-- this function (explicit REVOKE plus the session_user check) and cannot read
-- the proof table, so it cannot fabricate a dispatch the callback service never
-- received.
CREATE OR REPLACE FUNCTION nomi_claim_scan_jobs(p_limit integer DEFAULT 1)
RETURNS TABLE (
    scan_job_id uuid,
    file_asset_version_id uuid,
    attachment_id uuid,
    object_sha256 text,
    provider_id text,
    attempt_number integer,
    dispatch_nonce text,
    lease_expires_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_job supplier_attachment_scan_job%ROWTYPE;
    v_nonce text;
    v_expires timestamptz;
BEGIN
    IF session_user <> 'nomi_scanner' THEN
        RAISE EXCEPTION 'only the nomi_scanner service may claim scan jobs'
            USING ERRCODE = '42501';
    END IF;
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 100 THEN
        RAISE EXCEPTION 'claim limit must be between 1 and 100';
    END IF;

    FOR v_job IN
        SELECT j.*
        FROM supplier_attachment_scan_job j
        WHERE j.status = 'queued'
           OR (j.status = 'error'
               AND j.callback_event_id IS NULL
               AND j.verdict IS NULL)
           OR (j.status = 'submitted'
               AND j.lease_expires_at IS NOT NULL
               AND j.lease_expires_at <= now())
        ORDER BY j.created_at
        FOR UPDATE SKIP LOCKED
        LIMIT p_limit
    LOOP
        UPDATE scan_job_dispatch_proof p
        SET invalidated_at = now()
        WHERE p.scan_job_id = v_job.id
          AND p.consumed_at IS NULL
          AND p.invalidated_at IS NULL;

        -- Core PostgreSQL only: two independent UUIDv4 values give a 64-hex
        -- nonce (~244 random bits). No extension is required, so a stock
        -- PG16 0024 baseline can claim without manual CREATE EXTENSION.
        v_nonce := replace(gen_random_uuid()::text, '-', '')
                || replace(gen_random_uuid()::text, '-', '');
        v_expires := now() + interval '15 minutes';

        INSERT INTO scan_job_dispatch_proof
            (scan_job_id, nonce_hash, issued_to, expires_at)
        VALUES
            (v_job.id,
             encode(sha256(convert_to(v_nonce, 'UTF8')), 'hex'),
             session_user, v_expires);

        UPDATE supplier_attachment_scan_job
        SET status = 'submitted',
            dispatch_attempts = dispatch_attempts + 1,
            lease_expires_at = v_expires,
            claimed_by = session_user,
            last_dispatch_error = NULL,
            failure_code = NULL,
            updated_at = now()
        WHERE id = v_job.id;

        scan_job_id := v_job.id;
        file_asset_version_id := v_job.file_asset_version_id;
        attachment_id := v_job.attachment_id;
        object_sha256 := v_job.object_sha256;
        provider_id := v_job.provider_id;
        attempt_number := v_job.attempt_number;
        dispatch_nonce := v_nonce;
        lease_expires_at := v_expires;
        RETURN NEXT;
    END LOOP;
END;
$$;

ALTER FUNCTION nomi_claim_scan_jobs(integer) OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_claim_scan_jobs(integer)
    FROM PUBLIC, nomi_runtime, nomi_maintenance;
GRANT EXECUTE ON FUNCTION nomi_claim_scan_jobs(integer) TO nomi_scanner;

-- E.5e controlled dispatch failure. A scanner that could not deliver the job
-- burns its nonce and moves the job to error; the next claim creates a new
-- attempt instead of leaving an abandoned submitted row.
CREATE OR REPLACE FUNCTION nomi_fail_scan_dispatch(
    p_job_id uuid,
    p_dispatch_nonce text,
    p_failure_code text
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_job supplier_attachment_scan_job%ROWTYPE;
    v_proof scan_job_dispatch_proof%ROWTYPE;
BEGIN
    IF session_user <> 'nomi_scanner' THEN
        RAISE EXCEPTION 'only the nomi_scanner service may report a dispatch failure'
            USING ERRCODE = '42501';
    END IF;
    IF p_failure_code IS NULL OR btrim(p_failure_code) = '' THEN
        RAISE EXCEPTION 'a failure code is required';
    END IF;

    SELECT * INTO v_job
    FROM supplier_attachment_scan_job j
    WHERE j.id = p_job_id
    FOR UPDATE;
    IF NOT FOUND OR v_job.status <> 'submitted' THEN
        RAISE EXCEPTION 'scan job is not in a submitted lease';
    END IF;

    SELECT * INTO v_proof
    FROM scan_job_dispatch_proof p
    WHERE p.scan_job_id = v_job.id
      AND p.consumed_at IS NULL
      AND p.invalidated_at IS NULL
    FOR UPDATE;
    IF NOT FOUND
       OR v_proof.nonce_hash <> encode(sha256(convert_to(p_dispatch_nonce, 'UTF8')), 'hex')
    THEN
        RAISE EXCEPTION 'dispatch proof does not match the failure report'
            USING ERRCODE = '42501';
    END IF;

    UPDATE scan_job_dispatch_proof
    SET consumed_at = now()
    WHERE id = v_proof.id;

    UPDATE supplier_attachment_scan_job
    SET status = 'error',
        failure_code = p_failure_code,
        lease_expires_at = NULL,
        last_dispatch_error = p_failure_code,
        updated_at = now()
    WHERE id = v_job.id;
END;
$$;

ALTER FUNCTION nomi_fail_scan_dispatch(uuid, text, text) OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_fail_scan_dispatch(uuid, text, text)
    FROM PUBLIC, nomi_runtime, nomi_maintenance;
GRANT EXECUTE ON FUNCTION nomi_fail_scan_dispatch(uuid, text, text) TO nomi_scanner;


-- E.6 product-image trigger validated against canonical owner/state, not an
-- attachment. STAGE 3 ONLY (see design §11.13): this CREATE OR REPLACE
-- replaces the body of the existing 0021 trigger function immediately. Its
-- canonical-owner + clean/available-canonical-state predicate would reject a
-- valid legacy product-image bind during stages 1-2 (legacy assets have a NULL
-- owner and no canonical state row), so it is deployed in the same release as
-- the product-media cutover, after D.1a. The trigger
-- also proves the product/model/variant target belongs to the same enterprise;
-- binding is therefore not the first time target ownership is checked.
-- detected_mime_type is nullable for legacy versions: the immutable version
-- value wins when present, otherwise the historical product_image snapshot is
-- the compatibility fallback. New sessions always carry the detected value.
CREATE OR REPLACE FUNCTION nomi_validate_product_image_asset()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM file_asset AS asset
        JOIN file_asset_version AS version
          ON version.id = NEW.file_asset_version_id
         AND version.file_asset_id = asset.id
         AND version.storage_key = NEW.storage_key
        JOIN file_asset_version_scan_state AS scan
          ON scan.file_asset_version_id = version.id
        JOIN product AS product_row
          ON product_row.id = NEW.product_id
         AND product_row.enterprise_id = NEW.enterprise_id
        LEFT JOIN product_model AS model_row
          ON model_row.id = NEW.model_id
         AND model_row.product_id = NEW.product_id
        LEFT JOIN product_variant AS variant_row
          ON variant_row.id = NEW.variant_id
         AND variant_row.model_id = NEW.model_id
        WHERE asset.id = NEW.file_asset_id
          AND asset.ownership_scope = 'enterprise_owned'
          AND asset.owner_enterprise_id = NEW.enterprise_id
          AND asset.archived_at IS NULL
          AND NEW.enterprise_id IS NOT NULL
          AND (NEW.model_id IS NULL OR model_row.id IS NOT NULL)
          AND (NEW.variant_id IS NULL OR variant_row.id IS NOT NULL)
          AND (NEW.variant_id IS NULL OR NEW.model_id IS NOT NULL)
          AND COALESCE(version.detected_mime_type, NEW.mime_type)
              IN ('image/jpeg', 'image/png')
          AND scan.scan_status = 'clean'
          AND scan.availability_status = 'available'
    ) THEN
        RAISE EXCEPTION
            'product image must reference a clean available version owned by the product enterprise';
    END IF;
    RETURN NEW;
END;
$$;

-- E.7 read-only reader contract.
CREATE VIEW v_file_asset_version_access AS
SELECT
    fa.id AS file_asset_id,
    fa.owner_enterprise_id,
    fa.visibility,
    fa.archived_at,
    fa.ownership_scope,
    fv.id AS file_asset_version_id,
    fv.version_no,
    fv.storage_key,
    fv.sha256,
    fv.byte_size,
    fv.original_name,
    fv.detected_mime_type,
    fv.created_at AS version_created_at,
    COALESCE(s.scan_status, 'not_scanned') AS scan_status,
    COALESCE(s.availability_status, 'unavailable') AS availability_status,
    s.provider_code,
    s.policy_code,
    s.verified_at
FROM file_asset fa
JOIN file_asset_version fv ON fv.file_asset_id = fa.id
LEFT JOIN file_asset_version_scan_state s ON s.file_asset_version_id = fv.id;

-- E.8 internal audit helper. This function is NOT callable by runtime,
-- maintenance or the operator: EXECUTE is revoked from PUBLIC and from every
-- application role, and only the SECURITY DEFINER repair functions below (all
-- owned by nomi_migration) call it. It records the real login (session_user),
-- the role in effect (current_user, always the function owner here), the
-- authorization window row and the ticket. A repair function cannot complete
-- without this insert succeeding; because the insert is in the same
-- transaction as the repair, an audit failure rolls the repair back.
CREATE OR REPLACE FUNCTION nomi_write_maintenance_audit(
    p_action text,
    p_resource_type text,
    p_resource_id uuid,
    p_outcome text,
    p_authorization_id uuid,
    p_exception_approval_id uuid,
    p_ticket_ref text,
    p_metadata jsonb
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_id uuid;
BEGIN
    IF p_action IS NULL OR btrim(p_action) = ''
       OR p_resource_type IS NULL OR btrim(p_resource_type) = ''
       OR p_ticket_ref IS NULL OR btrim(p_ticket_ref) = ''
       OR p_outcome NOT IN ('success', 'denied', 'failure')
    THEN
        RAISE EXCEPTION 'invalid maintenance audit payload';
    END IF;

    INSERT INTO platform_audit_event
        (actor_account_id, actor_type, action, resource_type, resource_id,
         outcome, request_id, metadata, actor_db_role, actor_db_session_user,
         authorization_id, exception_approval_id, ticket_ref)
    VALUES
        (NULL, 'maintenance_operator', p_action, p_resource_type, p_resource_id,
         p_outcome, p_ticket_ref,
         COALESCE(p_metadata, '{}'::jsonb),
         current_user, session_user, p_authorization_id,
         p_exception_approval_id, p_ticket_ref)
    RETURNING id INTO v_id;

    RETURN v_id;
END;
$$;

ALTER FUNCTION nomi_write_maintenance_audit(text, text, uuid, text, uuid, uuid, text, jsonb)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_write_maintenance_audit(text, text, uuid, text, uuid, uuid, text, jsonb)
    FROM PUBLIC, nomi_runtime, nomi_maintenance, nomi_operator, nomi_scanner;

-- E.9a shared authorization check. Every repair function requires an active
-- maintenance_authorization row for the real login (session_user), the ticket
-- it passes, and now() inside the granted window. Membership alone is not
-- enough; the window is the DB record of the administrator's temporary grant.
CREATE OR REPLACE FUNCTION nomi_require_maintenance_authorization(
    p_ticket_ref text,
    p_reason text
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_authorization uuid;
BEGIN
    IF session_user <> 'nomi_operator' THEN
        RAISE EXCEPTION 'maintenance repairs require the nomi_operator login'
            USING ERRCODE = '42501';
    END IF;
    -- The authorization row is not enough: the real login must still hold the
    -- SET ROLE right on nomi_maintenance. This closes the case where an
    -- administrator revokes membership but the operator's existing session still
    -- has SET ROLE active, and the case where an authorization row outlives the
    -- membership. It also requires the administrator to revoke both.
    IF NOT pg_has_role(session_user, 'nomi_maintenance', 'SET') THEN
        RAISE EXCEPTION
            'operator % no longer has SET ROLE on nomi_maintenance',
            session_user
            USING ERRCODE = '42501';
    END IF;
    IF p_ticket_ref IS NULL OR btrim(p_ticket_ref) = ''
       OR p_reason IS NULL OR btrim(p_reason) = ''
    THEN
        RAISE EXCEPTION 'a ticket reference and a reason are required';
    END IF;

    SELECT a.id INTO v_authorization
    FROM maintenance_authorization a
    WHERE a.operator_role = session_user
      AND a.ticket_ref = p_ticket_ref
      AND a.revoked_at IS NULL
      AND now() >= a.window_start
      AND now() < a.window_end
    ORDER BY a.window_end DESC
    LIMIT 1;

    IF v_authorization IS NULL THEN
        RAISE EXCEPTION
            'no active maintenance authorization for % / ticket %',
            session_user, p_ticket_ref
            USING ERRCODE = '42501';
    END IF;
    RETURN v_authorization;
END;
$$;

ALTER FUNCTION nomi_require_maintenance_authorization(text, text)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_require_maintenance_authorization(text, text)
    FROM PUBLIC, nomi_runtime, nomi_maintenance, nomi_operator, nomi_scanner;

-- E.9b repair the owner enterprise of an asset. The function proves the target
-- asset exists, is enterprise-owned, still has the owner the caller expected
-- (optimistic lock), and that the new enterprise is active. It then updates,
-- writes one audit row for old/new owner, and returns only after the audit
-- insert succeeded.
--
-- Business-relation gate (REV6): the default path requires a verifiable
-- relation between the old and new enterprise: an active cooperation, a shared
-- active factory relation, an existing asset relation to the new enterprise,
-- attachment evidence for the new enterprise's application, or product-image
-- evidence for the new enterprise's product. If none exists, the caller must
-- supply a pre-approved maintenance_exception_approval id that names two
-- distinct approvers, neither of them the operator. The exception is consumed
-- in this transaction and recorded in the audit row. The exception is NOT a
-- way to skip review; it is an explicit, two-person, ticket-bound override.
CREATE OR REPLACE FUNCTION nomi_repair_file_asset_owner(
    p_asset_id uuid,
    p_expected_owner uuid,
    p_new_owner uuid,
    p_ticket_ref text,
    p_reason text,
    p_exception_approval_id uuid DEFAULT NULL
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_asset file_asset%ROWTYPE;
    v_authorization uuid;
    v_has_relation boolean;
    v_exception maintenance_exception_approval%ROWTYPE;
    v_relation_evidence text;
    v_approved_by text;
    v_second_approver text;
    v_approved_subject text;
    v_second_subject text;
    v_approval_source text;
    v_approval_reference text;
    v_audit uuid;
BEGIN
    v_authorization := nomi_require_maintenance_authorization(p_ticket_ref, p_reason);

    SELECT * INTO v_asset
    FROM file_asset fa
    WHERE fa.id = p_asset_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'file asset % not found', p_asset_id;
    END IF;
    IF v_asset.ownership_scope <> 'enterprise_owned' THEN
        RAISE EXCEPTION 'asset % is not enterprise-owned', p_asset_id;
    END IF;
    IF v_asset.owner_enterprise_id IS DISTINCT FROM p_expected_owner THEN
        RAISE EXCEPTION
            'asset % owner changed since review (expected %, found %)',
            p_asset_id, p_expected_owner, v_asset.owner_enterprise_id;
    END IF;
    IF p_new_owner IS NULL OR p_new_owner = p_expected_owner THEN
        RAISE EXCEPTION 'new owner must be a different, non-null enterprise';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM enterprise e
        WHERE e.id = p_new_owner AND e.record_status = 'active'
    ) THEN
        RAISE EXCEPTION 'target enterprise % is missing or inactive', p_new_owner;
    END IF;

    -- Default evidence. Each branch is a real relation that makes the transfer
    -- reviewable without an exception.
    SELECT EXISTS (
        SELECT 1
        FROM enterprise_cooperation_relationship c
        WHERE c.relationship_status = 'active'
          AND ((c.initiator_enterprise_id = p_expected_owner
                AND c.recipient_enterprise_id = p_new_owner)
            OR (c.initiator_enterprise_id = p_new_owner
                AND c.recipient_enterprise_id = p_expected_owner))
        UNION ALL
        SELECT 1
        FROM enterprise_factory_relation f_old
        JOIN enterprise_factory_relation f_new
          ON f_new.factory_profile_id = f_old.factory_profile_id
         AND f_new.relation_status = 'active'
        WHERE f_old.enterprise_id = p_expected_owner
          AND f_old.relation_status = 'active'
          AND f_new.enterprise_id = p_new_owner
        UNION ALL
        SELECT 1
        FROM file_asset_relation r
        WHERE r.file_asset_id = p_asset_id
          AND r.enterprise_id = p_new_owner
        UNION ALL
        SELECT 1
        FROM supplier_application_attachment a
        JOIN supplier_application sa ON sa.id = a.application_id
        JOIN file_asset_version v ON v.id = a.file_asset_version_id
        WHERE v.file_asset_id = p_asset_id
          AND a.deleted_at IS NULL
          AND sa.enterprise_id = p_new_owner
        UNION ALL
        SELECT 1
        FROM product_image pi
        JOIN product p2 ON p2.id = pi.product_id
        WHERE pi.file_asset_id = p_asset_id
          AND p2.enterprise_id = p_new_owner
    ) INTO v_has_relation;

    IF v_has_relation THEN
        IF p_exception_approval_id IS NOT NULL THEN
            RAISE EXCEPTION
                'a verifiable business relation exists; exception approval is not applicable';
        END IF;
        v_relation_evidence := 'business_relation';
    ELSE
        IF p_exception_approval_id IS NULL THEN
            RAISE EXCEPTION
                'no verifiable business relation between old and new owner; an exception approval is required';
        END IF;

        SELECT * INTO v_exception
        FROM maintenance_exception_approval e
        WHERE e.id = p_exception_approval_id
          AND e.repair_action = 'file_asset.repair_owner'
          AND e.asset_id = p_asset_id
          AND e.from_enterprise_id = p_expected_owner
          AND e.to_enterprise_id = p_new_owner
          AND e.ticket_ref = p_ticket_ref
          AND e.consumed_at IS NULL
          AND e.expires_at > now()
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'exception approval is missing, expired, already used, or does not match this transfer';
        END IF;
        IF v_exception.requested_by_role <> session_user THEN
            RAISE EXCEPTION
                'exception approval was not requested by the current operator %',
                session_user;
        END IF;
        IF v_exception.approved_by_role = session_user
           OR v_exception.second_approver_role = session_user
        THEN
            RAISE EXCEPTION 'the operator cannot approve their own exception transfer';
        END IF;

        UPDATE maintenance_exception_approval
        SET consumed_at = now()
        WHERE id = v_exception.id;

        v_approved_by := v_exception.approved_by_role;
        v_second_approver := v_exception.second_approver_role;
        v_approved_subject := v_exception.approved_by_subject;
        v_second_subject := v_exception.second_approver_subject;
        v_approval_source := v_exception.approval_source;
        v_approval_reference := v_exception.approval_reference;
        v_relation_evidence := 'exception_approval';
    END IF;

    UPDATE file_asset
    SET owner_enterprise_id = p_new_owner
    WHERE id = p_asset_id;

    v_audit := nomi_write_maintenance_audit(
        'file_asset.repair_owner',
        'file_asset',
        p_asset_id,
        'success',
        v_authorization,
        p_exception_approval_id,
        p_ticket_ref,
        jsonb_build_object(
            'old_owner_enterprise_id', v_asset.owner_enterprise_id,
            'new_owner_enterprise_id', p_new_owner,
            'relation_evidence', v_relation_evidence,
            'exception_approval_id', p_exception_approval_id,
            'approved_by_role', v_approved_by,
            'second_approver_role', v_second_approver,
            'approved_by_subject', v_approved_subject,
            'second_approver_subject', v_second_subject,
            'approval_source', v_approval_source,
            'approval_reference', v_approval_reference,
            'reason', p_reason));

    RETURN v_audit;
END;
$$;

ALTER FUNCTION nomi_repair_file_asset_owner(uuid, uuid, uuid, text, text, uuid)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_repair_file_asset_owner(uuid, uuid, uuid, text, text, uuid)
    FROM PUBLIC, nomi_runtime, nomi_scanner;
GRANT EXECUTE ON FUNCTION nomi_repair_file_asset_owner(uuid, uuid, uuid, text, text, uuid)
    TO nomi_maintenance;

-- E.9c delete an unreferenced version. A version that is still referenced by
-- an attachment, a scan job or a product image is never deleted: the caller
-- gets a count and must resolve the business reference first. The function
-- also re-checks the expected asset and digest so a mis-targeted ticket fails
-- instead of deleting a different version.
CREATE OR REPLACE FUNCTION nomi_delete_file_asset_version(
    p_version_id uuid,
    p_expected_asset_id uuid,
    p_expected_sha256 text,
    p_ticket_ref text,
    p_reason text
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_version file_asset_version%ROWTYPE;
    v_authorization uuid;
    v_attachments integer;
    v_jobs integer;
    v_images integer;
    v_audit uuid;
BEGIN
    v_authorization := nomi_require_maintenance_authorization(p_ticket_ref, p_reason);

    SELECT * INTO v_version
    FROM file_asset_version v
    WHERE v.id = p_version_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'file asset version % not found', p_version_id;
    END IF;
    IF v_version.file_asset_id IS DISTINCT FROM p_expected_asset_id
       OR v_version.sha256 IS DISTINCT FROM p_expected_sha256
    THEN
        RAISE EXCEPTION 'version % does not match the reviewed asset/digest', p_version_id;
    END IF;

    SELECT count(*) INTO v_attachments
    FROM supplier_application_attachment a
    WHERE a.file_asset_version_id = p_version_id;
    SELECT count(*) INTO v_jobs
    FROM supplier_attachment_scan_job j
    WHERE j.file_asset_version_id = p_version_id;
    SELECT count(*) INTO v_images
    FROM product_image pi
    WHERE pi.file_asset_version_id = p_version_id;

    IF v_attachments > 0 OR v_jobs > 0 OR v_images > 0 THEN
        RAISE EXCEPTION
            'version % still referenced (attachments=%, jobs=%, product_images=%)',
            p_version_id, v_attachments, v_jobs, v_images;
    END IF;

    DELETE FROM file_asset_version_scan_state
    WHERE file_asset_version_id = p_version_id;

    DELETE FROM file_asset_version
    WHERE id = p_version_id;

    v_audit := nomi_write_maintenance_audit(
        'file_asset_version.delete',
        'file_asset_version',
        p_version_id,
        'success',
        v_authorization,
        NULL,
        p_ticket_ref,
        jsonb_build_object(
            'file_asset_id', v_version.file_asset_id,
            'version_no', v_version.version_no,
            'sha256', v_version.sha256,
            'reason', p_reason));

    RETURN v_audit;
END;
$$;

ALTER FUNCTION nomi_delete_file_asset_version(uuid, uuid, text, text, text)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_delete_file_asset_version(uuid, uuid, text, text, text)
    FROM PUBLIC, nomi_runtime, nomi_scanner;
GRANT EXECUTE ON FUNCTION nomi_delete_file_asset_version(uuid, uuid, text, text, text)
    TO nomi_maintenance;

-- E.9d repair canonical scan state. This is the only manual path, and it has
-- a narrow transition table:
--   * anything -> infected/quarantined (safe direction, audit only);
--   * unknown/error/not_scanned/pending -> not_scanned/unavailable;
--   * unknown/error/not_scanned -> pending/unavailable, only while a live job
--     (queued/submitted) exists for the version;
--   * infected -> clean/available only with p_evidence_job_id naming a terminal
--     clean job for this version whose digest equals the version digest.
-- A clean verdict cannot be manufactured by SQL alone: it requires a real job
-- produced by the scanner. Clearing a wrong infected verdict therefore means
-- enqueue + rescan first, then repair with that clean job as evidence.
CREATE OR REPLACE FUNCTION nomi_repair_scan_state(
    p_version_id uuid,
    p_expected_scan_status text,
    p_expected_availability text,
    p_new_scan_status text,
    p_new_availability text,
    p_evidence_job_id uuid,
    p_ticket_ref text,
    p_reason text
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_state file_asset_version_scan_state%ROWTYPE;
    v_version_sha char(64);
    v_evidence supplier_attachment_scan_job%ROWTYPE;
    v_authorization uuid;
    v_audit uuid;
BEGIN
    v_authorization := nomi_require_maintenance_authorization(p_ticket_ref, p_reason);

    IF p_new_scan_status NOT IN
        ('not_scanned', 'pending', 'clean', 'infected', 'error', 'unknown')
       OR p_new_availability NOT IN ('unavailable', 'available', 'quarantined')
    THEN
        RAISE EXCEPTION 'unsupported target scan state';
    END IF;

    SELECT * INTO v_state
    FROM file_asset_version_scan_state s
    WHERE s.file_asset_version_id = p_version_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no canonical scan state for version %', p_version_id;
    END IF;
    IF v_state.scan_status IS DISTINCT FROM p_expected_scan_status
       OR v_state.availability_status IS DISTINCT FROM p_expected_availability
    THEN
        RAISE EXCEPTION
            'scan state changed since review (expected %/%, found %/%)',
            p_expected_scan_status, p_expected_availability,
            v_state.scan_status, v_state.availability_status;
    END IF;

    SELECT sha256 INTO v_version_sha
    FROM file_asset_version
    WHERE id = p_version_id;
    IF v_version_sha IS NULL THEN
        RAISE EXCEPTION 'file asset version % not found', p_version_id;
    END IF;

    IF p_new_scan_status = 'clean' THEN
        IF p_new_availability <> 'available' OR p_evidence_job_id IS NULL THEN
            RAISE EXCEPTION
                'a clean repair requires availability=available and a clean evidence job';
        END IF;
        SELECT * INTO v_evidence
        FROM supplier_attachment_scan_job j
        WHERE j.id = p_evidence_job_id
          AND j.file_asset_version_id = p_version_id
        FOR SHARE;
        IF NOT FOUND
           OR v_evidence.status <> 'clean'
           OR v_evidence.verdict <> 'clean'
           OR v_evidence.object_sha256 IS DISTINCT FROM v_version_sha
        THEN
            RAISE EXCEPTION
                'evidence job % is not a clean terminal job for this version', p_evidence_job_id;
        END IF;
    ELSIF p_new_scan_status = 'infected' THEN
        IF p_new_availability <> 'quarantined' THEN
            RAISE EXCEPTION 'infected state requires availability=quarantined';
        END IF;
    ELSIF p_new_scan_status = 'pending' THEN
        IF p_new_availability <> 'unavailable' THEN
            RAISE EXCEPTION 'pending state requires availability=unavailable';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM supplier_attachment_scan_job j
            WHERE j.file_asset_version_id = p_version_id
              AND j.status IN ('queued', 'submitted')
        ) THEN
            RAISE EXCEPTION 'pending repair requires a live scan job';
        END IF;
    ELSE
        IF p_new_availability <> 'unavailable' THEN
            RAISE EXCEPTION '% state requires availability=unavailable', p_new_scan_status;
        END IF;
    END IF;

    IF p_new_scan_status = 'clean' THEN
        UPDATE file_asset_version_scan_state
        SET scan_status = 'clean',
            availability_status = 'available',
            verdict_at = now(),
            verified_at = now(),
            last_scan_job_id = p_evidence_job_id,
            updated_at = now()
        WHERE file_asset_version_id = p_version_id;
    ELSIF p_new_scan_status = 'infected' THEN
        UPDATE file_asset_version_scan_state
        SET scan_status = 'infected',
            availability_status = 'quarantined',
            verdict_at = now(),
            verified_at = NULL,
            updated_at = now()
        WHERE file_asset_version_id = p_version_id;
    ELSE
        UPDATE file_asset_version_scan_state
        SET scan_status = p_new_scan_status,
            availability_status = p_new_availability,
            verdict_at = NULL,
            verified_at = NULL,
            updated_at = now()
        WHERE file_asset_version_id = p_version_id;
    END IF;

    v_audit := nomi_write_maintenance_audit(
        'file_asset_version_scan_state.repair',
        'file_asset_version',
        p_version_id,
        'success',
        v_authorization,
        NULL,
        p_ticket_ref,
        jsonb_build_object(
            'old_scan_status', v_state.scan_status,
            'old_availability_status', v_state.availability_status,
            'new_scan_status', p_new_scan_status,
            'new_availability_status', p_new_availability,
            'evidence_job_id', p_evidence_job_id,
            'reason', p_reason));

    RETURN v_audit;
END;
$$;

ALTER FUNCTION nomi_repair_scan_state(uuid, text, text, text, text, uuid, text, text)
    OWNER TO nomi_migration;
REVOKE ALL ON FUNCTION nomi_repair_scan_state(uuid, text, text, text, text, uuid, text, text)
    FROM PUBLIC, nomi_runtime, nomi_scanner;
GRANT EXECUTE ON FUNCTION nomi_repair_scan_state(uuid, text, text, text, text, uuid, text, text)
    TO nomi_maintenance;

-- E.10 relation target guard. file_asset_relation is a shared-access path; an
-- insert must not silently hand an asset to a tenant that is not its owner.
-- The target enterprise is derived from the target row and compared with
-- file_asset.owner_enterprise_id:
--   * enterprise_document -> the relation enterprise;
--   * factory_document   -> the enterprise with an active
--                           enterprise_factory_relation to that factory;
--   * product_document / product_image -> the product enterprise.
-- App-level checks (workbench_files.py, workbench_product_media.py) already
-- enforce the same relation; this trigger makes it a database invariant.
CREATE OR REPLACE FUNCTION nomi_validate_file_asset_relation_target()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_owner uuid;
    v_target uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    SELECT fa.owner_enterprise_id INTO v_owner
    FROM file_asset fa
    WHERE fa.id = NEW.file_asset_id;
    IF NOT FOUND OR v_owner IS NULL THEN
        RAISE EXCEPTION
            'file_asset_relation requires a file_asset with a canonical owner';
    END IF;

    IF NEW.relation_type = 'enterprise_document' THEN
        v_target := NEW.enterprise_id;
    ELSIF NEW.relation_type = 'factory_document' THEN
        SELECT efr.enterprise_id INTO v_target
        FROM enterprise_factory_relation efr
        WHERE efr.enterprise_id = v_owner
          AND efr.factory_profile_id = NEW.factory_profile_id
          AND efr.relation_status = 'active'
        LIMIT 1;
    ELSIF NEW.relation_type IN ('product_document', 'product_image') THEN
        SELECT p.enterprise_id INTO v_target
        FROM product p
        WHERE p.id = NEW.product_id;
    ELSE
        RAISE EXCEPTION 'unsupported relation_type: %', NEW.relation_type;
    END IF;

    IF v_target IS DISTINCT FROM v_owner THEN
        RAISE EXCEPTION
            'file_asset_relation target does not belong to the asset owner enterprise';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_validate_file_asset_relation_target
    BEFORE INSERT OR UPDATE ON file_asset_relation
    FOR EACH ROW
    EXECUTE FUNCTION nomi_validate_file_asset_relation_target();

-- E.11 controlled enterprise-membership writers (OWN-024). Today the API
-- (backend/app/api/workbench_members.py) writes enterprise_membership and
-- enterprise_membership_event directly as nomi_runtime: invite (INSERT),
-- accept/decline (UPDATE), invitation revoke (UPDATE) and member update
-- (UPDATE). That makes the runtime principal able to change roles, statuses and
-- memberships without the authorization path the API implements, and it makes
-- the E.3a/E.4 FOR SHARE model unenforceable (a direct UPDATE bypasses every
-- rule). Once these functions exist, runtime keeps SELECT only and every write
-- goes through them in the same transaction as the audit event.
--
-- Actor boundary: p_actor_account_id is an application-layer assertion, not
-- database authentication (same boundary as E.4's p_account_id and §11.18).
-- These functions prove tenant binding, actor role, self-change restrictions
-- and the last-active-owner invariant; they do not prove that the HTTP caller
-- is that account.
--
-- Lock order: enterprise FOR UPDATE first, then membership rows. This matches
-- E.3a/E.4 (upload_session -> enterprise -> enterprise_membership ->
-- supplier_application -> file_asset) and the deferred
-- nomi_assert_enterprise_owner trigger, which also locks the enterprise row at
-- commit. A membership writer can therefore never hold a membership row while
-- waiting for the enterprise row that an upload completion holds FOR SHARE.
CREATE OR REPLACE FUNCTION nomi_invite_enterprise_member(
    p_enterprise_id uuid,
    p_actor_account_id uuid,
    p_invitee_account_id uuid,
    p_role varchar
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_actor_role text;
    v_membership_id uuid;
BEGIN
    IF p_role NOT IN ('admin', 'editor', 'viewer') THEN
        RAISE EXCEPTION 'invalid membership role: %', p_role;
    END IF;
    IF p_actor_account_id = p_invitee_account_id THEN
        RAISE EXCEPTION 'cannot invite the acting account';
    END IF;
    PERFORM 1 FROM enterprise WHERE id = p_enterprise_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'enterprise not found';
    END IF;
    SELECT m.membership_role INTO v_actor_role
    FROM enterprise_membership m
    WHERE m.user_account_id = p_actor_account_id
      AND m.enterprise_id = p_enterprise_id
      AND m.membership_status = 'active'
    FOR SHARE;
    IF v_actor_role IS NULL OR v_actor_role NOT IN ('owner', 'admin') THEN
        RAISE EXCEPTION 'enterprise owner or admin required';
    END IF;
    IF v_actor_role = 'admin' AND p_role = 'admin' THEN
        RAISE EXCEPTION 'only an owner may invite an admin';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM user_account
        WHERE id = p_invitee_account_id AND account_status = 'active'
    ) THEN
        RAISE EXCEPTION 'invitee must have an active account';
    END IF;
    IF EXISTS (
        SELECT 1 FROM enterprise_membership
        WHERE enterprise_id = p_enterprise_id
          AND user_account_id = p_invitee_account_id
          AND membership_status IN ('active', 'invited')
    ) THEN
        RAISE EXCEPTION 'membership is already active or invited';
    END IF;
    INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, invited_by)
    VALUES
        (p_invitee_account_id, p_enterprise_id, p_role, 'invited', p_actor_account_id)
    RETURNING id INTO v_membership_id;
    INSERT INTO enterprise_membership_event
        (enterprise_id, membership_id, target_account_id, actor_account_id,
         action, old_role, new_role, old_status, new_status)
    VALUES
        (p_enterprise_id, v_membership_id, p_invitee_account_id, p_actor_account_id,
         'invited', NULL, p_role, NULL, 'invited');
    RETURN v_membership_id;
END;
$$;

REVOKE ALL ON FUNCTION nomi_invite_enterprise_member(uuid, uuid, uuid, varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)
    TO nomi_runtime;

CREATE OR REPLACE FUNCTION nomi_respond_membership_invitation(
    p_membership_id uuid,
    p_account_id uuid,
    p_accept boolean
) RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_enterprise_id uuid;
    v_role text;
    v_status text;
BEGIN
    SELECT m.enterprise_id, m.membership_role, m.membership_status
    INTO v_enterprise_id, v_role, v_status
    FROM enterprise_membership m
    WHERE m.id = p_membership_id
      AND m.user_account_id = p_account_id;
    IF NOT FOUND OR v_status <> 'invited' THEN
        RAISE EXCEPTION 'pending invitation not found';
    END IF;
    PERFORM 1 FROM enterprise WHERE id = v_enterprise_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'enterprise not found';
    END IF;
    SELECT m.membership_role, m.membership_status
    INTO v_role, v_status
    FROM enterprise_membership m
    WHERE m.id = p_membership_id
      AND m.user_account_id = p_account_id
    FOR UPDATE;
    IF NOT FOUND OR v_status <> 'invited' THEN
        RAISE EXCEPTION 'pending invitation not found';
    END IF;
    IF p_accept THEN
        UPDATE enterprise_membership
        SET membership_status = 'active',
            joined_at = now(),
            ended_at = NULL,
            suspended_at = NULL,
            revoked_at = NULL
        WHERE id = p_membership_id;
        INSERT INTO enterprise_membership_event
            (enterprise_id, membership_id, target_account_id, actor_account_id,
             action, old_role, new_role, old_status, new_status)
        VALUES
            (v_enterprise_id, p_membership_id, p_account_id, p_account_id,
             'accepted', v_role, v_role, 'invited', 'active');
        RETURN 'active';
    END IF;
    UPDATE enterprise_membership
    SET membership_status = 'revoked',
        ended_at = now(),
        revoked_at = now()
    WHERE id = p_membership_id;
    INSERT INTO enterprise_membership_event
        (enterprise_id, membership_id, target_account_id, actor_account_id,
         action, old_role, new_role, old_status, new_status)
    VALUES
        (v_enterprise_id, p_membership_id, p_account_id, p_account_id,
         'declined', v_role, v_role, 'invited', 'revoked');
    RETURN 'revoked';
END;
$$;

REVOKE ALL ON FUNCTION nomi_respond_membership_invitation(uuid, uuid, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_respond_membership_invitation(uuid, uuid, boolean)
    TO nomi_runtime;

CREATE OR REPLACE FUNCTION nomi_revoke_membership_invitation(
    p_membership_id uuid,
    p_enterprise_id uuid,
    p_actor_account_id uuid
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_actor_role text;
    v_role text;
    v_status text;
BEGIN
    PERFORM 1 FROM enterprise WHERE id = p_enterprise_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'enterprise not found';
    END IF;
    SELECT m.membership_role INTO v_actor_role
    FROM enterprise_membership m
    WHERE m.user_account_id = p_actor_account_id
      AND m.enterprise_id = p_enterprise_id
      AND m.membership_status = 'active'
    FOR SHARE;
    IF v_actor_role IS NULL OR v_actor_role NOT IN ('owner', 'admin') THEN
        RAISE EXCEPTION 'enterprise owner or admin required';
    END IF;
    SELECT m.membership_role, m.membership_status
    INTO v_role, v_status
    FROM enterprise_membership m
    WHERE m.id = p_membership_id
      AND m.enterprise_id = p_enterprise_id
    FOR UPDATE;
    IF NOT FOUND OR v_status <> 'invited' THEN
        RAISE EXCEPTION 'pending invitation not found';
    END IF;
    IF v_actor_role = 'admin' AND v_role IN ('owner', 'admin') THEN
        RAISE EXCEPTION 'only an owner may revoke an admin invitation';
    END IF;
    UPDATE enterprise_membership
    SET membership_status = 'revoked',
        ended_at = now(),
        revoked_at = now()
    WHERE id = p_membership_id;
    INSERT INTO enterprise_membership_event
        (enterprise_id, membership_id, target_account_id, actor_account_id,
         action, old_role, new_role, old_status, new_status)
    SELECT p_enterprise_id, p_membership_id, m.user_account_id, p_actor_account_id,
           'revoked', v_role, v_role, 'invited', 'revoked'
    FROM enterprise_membership m
    WHERE m.id = p_membership_id;
    RETURN p_membership_id;
END;
$$;

REVOKE ALL ON FUNCTION nomi_revoke_membership_invitation(uuid, uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_revoke_membership_invitation(uuid, uuid, uuid)
    TO nomi_runtime;

CREATE OR REPLACE FUNCTION nomi_update_enterprise_member(
    p_membership_id uuid,
    p_enterprise_id uuid,
    p_actor_account_id uuid,
    p_role varchar DEFAULT NULL,
    p_status varchar DEFAULT NULL
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_actor_role text;
    v_target_account uuid;
    v_old_role text;
    v_old_status text;
    v_role text;
    v_status text;
    v_other_owners integer;
BEGIN
    PERFORM 1 FROM enterprise WHERE id = p_enterprise_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'enterprise not found';
    END IF;
    SELECT m.membership_role INTO v_actor_role
    FROM enterprise_membership m
    WHERE m.user_account_id = p_actor_account_id
      AND m.enterprise_id = p_enterprise_id
      AND m.membership_status = 'active'
    FOR SHARE;
    IF v_actor_role IS NULL OR v_actor_role NOT IN ('owner', 'admin') THEN
        RAISE EXCEPTION 'enterprise owner or admin required';
    END IF;
    SELECT m.user_account_id, m.membership_role, m.membership_status
    INTO v_target_account, v_old_role, v_old_status
    FROM enterprise_membership m
    WHERE m.id = p_membership_id
      AND m.enterprise_id = p_enterprise_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'enterprise member not found';
    END IF;
    v_role := COALESCE(p_role, v_old_role);
    v_status := COALESCE(p_status, v_old_status);
    IF v_role NOT IN ('owner', 'admin', 'editor', 'viewer') THEN
        RAISE EXCEPTION 'invalid membership role: %', v_role;
    END IF;
    IF v_status NOT IN ('active', 'suspended', 'revoked') THEN
        RAISE EXCEPTION 'invalid membership status: %', v_status;
    END IF;
    IF v_target_account = p_actor_account_id AND v_actor_role <> 'owner' THEN
        RAISE EXCEPTION 'admins cannot change their own membership';
    END IF;
    IF v_actor_role = 'admin'
       AND (v_old_role IN ('owner', 'admin') OR v_role IN ('owner', 'admin'))
    THEN
        RAISE EXCEPTION 'only an owner may manage owner/admin members';
    END IF;
    IF v_role = 'owner' AND v_actor_role <> 'owner' THEN
        RAISE EXCEPTION 'only an owner may assign the owner role';
    END IF;
    IF v_old_status = 'invited' THEN
        RAISE EXCEPTION 'pending invitations must be accepted or declined';
    END IF;
    IF v_old_status = 'revoked' AND v_status <> 'revoked' THEN
        RAISE EXCEPTION 'revoked members must be invited again';
    END IF;
    IF v_old_role = 'owner'
       AND (v_role <> 'owner' OR v_status <> 'active')
    THEN
        SELECT count(*) INTO v_other_owners
        FROM enterprise_membership m
        WHERE m.enterprise_id = p_enterprise_id
          AND m.membership_role = 'owner'
          AND m.membership_status = 'active'
          AND m.id <> p_membership_id;
        IF v_other_owners = 0 THEN
            RAISE EXCEPTION 'the last active owner cannot be removed or demoted';
        END IF;
    END IF;
    UPDATE enterprise_membership
    SET membership_role = v_role,
        membership_status = v_status,
        joined_at = CASE
            WHEN v_status = 'active' THEN COALESCE(joined_at, now())
            ELSE joined_at
        END,
        ended_at = CASE
            WHEN v_status IN ('active', 'suspended') THEN NULL
            WHEN v_status = 'revoked' THEN COALESCE(ended_at, now())
            ELSE ended_at
        END,
        suspended_at = CASE
            WHEN v_status = 'active' THEN NULL
            WHEN v_status = 'suspended' THEN COALESCE(suspended_at, now())
            ELSE suspended_at
        END,
        revoked_at = CASE
            WHEN v_status IN ('active', 'suspended') THEN NULL
            WHEN v_status = 'revoked' THEN COALESCE(revoked_at, now())
            ELSE revoked_at
        END
    WHERE id = p_membership_id;
    IF v_role <> v_old_role THEN
        INSERT INTO enterprise_membership_event
            (enterprise_id, membership_id, target_account_id, actor_account_id,
             action, old_role, new_role, old_status, new_status)
        VALUES
            (p_enterprise_id, p_membership_id, v_target_account, p_actor_account_id,
             'role_changed', v_old_role, v_role, v_old_status, v_status);
    END IF;
    IF v_status <> v_old_status THEN
        INSERT INTO enterprise_membership_event
            (enterprise_id, membership_id, target_account_id, actor_account_id,
             action, old_role, new_role, old_status, new_status)
        VALUES
            (p_enterprise_id, p_membership_id, v_target_account, p_actor_account_id,
             'status_changed', v_old_role, v_role, v_old_status, v_status);
    END IF;
    RETURN p_membership_id;
END;
$$;

REVOKE ALL ON FUNCTION nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)
    TO nomi_runtime;

-- ===========================================================================
-- PART F — Privileges and rollout ordering
-- ===========================================================================
-- Every new object is revoked explicitly and then granted the minimum set. The
-- bootstrap's default ACL is SELECT-only after PR #6 93bf5e6; F.3b re-asserts
-- that at the database level instead of relying on the deployment script.

REVOKE ALL ON upload_session FROM nomi_runtime;
GRANT SELECT, INSERT ON upload_session TO nomi_runtime;
GRANT UPDATE (revoked_at) ON upload_session TO nomi_runtime;

-- F.1a Legacy attachment projection. Attachment creation now happens inside
-- nomi_complete_upload_session (E.4) and scan columns inside
-- nomi_apply_scan_verdict (E.5). After the stage-3 cutover runtime may only
-- bind the immutable revision; INSERT/DELETE and every other UPDATE are
-- revoked. Until the API and callback cutover, the legacy grants stay in place
-- (stage 1), which is why this block belongs to the stage-3 migration. The 0019
-- composite FK and E.4b keep the revision binding same-application, one-way and
-- impossible to forge by rebinding. Any API path that still needs to change
-- attachment_status/deleted_at must be moved into a controlled function before
-- this block ships.
REVOKE INSERT, DELETE ON supplier_application_attachment FROM nomi_runtime;
REVOKE UPDATE ON supplier_application_attachment FROM nomi_runtime;
GRANT SELECT ON supplier_application_attachment TO nomi_runtime;
GRANT UPDATE (revision_id) ON supplier_application_attachment TO nomi_runtime;

REVOKE INSERT, UPDATE, DELETE ON file_asset FROM nomi_runtime;
GRANT UPDATE (visibility) ON file_asset TO nomi_runtime;

REVOKE INSERT, UPDATE, DELETE ON file_asset_version FROM nomi_runtime;

REVOKE INSERT, UPDATE, DELETE ON file_asset_version_scan_state FROM nomi_runtime;
GRANT SELECT ON file_asset_version_scan_state TO nomi_runtime;

-- F.1 Scan jobs are read-only to runtime. INSERT, UPDATE and DELETE are all
-- revoked; creation, claim/lease and verdict writes exist only inside the
-- SECURITY DEFINER functions owned by nomi_migration (E.4, E.5, E.5c-e).
-- This is an explicit revoke, not a column grant: there is no runtime UPDATE
-- that could move a job to submitted or write a lease/verdict. The E.5a/E.5b
-- triggers repeat the denial if a grant is ever restored.
REVOKE ALL ON supplier_attachment_scan_job FROM nomi_runtime;
GRANT SELECT ON supplier_attachment_scan_job TO nomi_runtime;

-- F.1b Enterprise membership tables are writer-function-only (OWN-024). The
-- API's current direct INSERT/UPDATE calls move to the E.11 SECURITY DEFINER
-- functions in the same stage-3 release, so this revoke is safe only with that
-- cutover (same staging rule as F.1a). Table REVOKE does not clear column ACLs,
-- hence the explicit per-column revoke. Maintenance keeps its documented
-- DELETE cleanup grant and is not touched here. Runtime keeps SELECT for
-- membership/role checks.
DO $$
DECLARE
    protected_table text;
    protected_column text;
BEGIN
    FOREACH protected_table IN ARRAY ARRAY[
        'enterprise_membership',
        'enterprise_membership_event'
    ]
    LOOP
        -- 0018 creates both membership tables; a missing one means the
        -- migration base is wrong. Do not skip the revoke silently.
        IF to_regclass('public.' || protected_table) IS NULL THEN
            RAISE EXCEPTION 'F.1b: required membership table % is missing', protected_table;
        END IF;
        EXECUTE format(
            'REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER '
            'ON TABLE public.%I FROM nomi_runtime, nomi_scanner, nomi_operator',
            protected_table);
        FOR protected_column IN
            SELECT c.column_name
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
              AND c.table_name = protected_table
        LOOP
            EXECUTE format(
                'REVOKE SELECT (%1$I), INSERT (%1$I), UPDATE (%1$I), '
                'REFERENCES (%1$I) ON TABLE public.%2$I '
                'FROM nomi_runtime, nomi_scanner, nomi_operator',
                protected_column, protected_table);
        END LOOP;
        EXECUTE format(
            'GRANT SELECT ON TABLE public.%I TO nomi_runtime',
            protected_table);
    END LOOP;
END;
$$;

-- Proof material is never readable by runtime. Only the definer claim/verdict
-- functions touch it.
REVOKE ALL ON scan_job_dispatch_proof FROM nomi_runtime, nomi_scanner,
    nomi_maintenance, nomi_operator;

REVOKE ALL ON maintenance_authorization FROM nomi_runtime, nomi_scanner,
    nomi_maintenance, nomi_operator;

REVOKE ALL ON maintenance_exception_approval FROM nomi_runtime, nomi_scanner,
    nomi_maintenance, nomi_operator;

-- F.2 Maintenance has NO direct DML on owner/version/scan-state. It may only
-- execute the three repair functions, each of which validates the target and
-- state and writes the audit row in the same transaction. The SELECT grants
-- exist so an operator can inspect before calling a repair; they confer no
-- write path.
REVOKE ALL ON file_asset, file_asset_version, file_asset_version_scan_state
    FROM nomi_maintenance;
GRANT USAGE ON SCHEMA public TO nomi_maintenance;
GRANT SELECT ON file_asset, file_asset_version, file_asset_version_scan_state
    TO nomi_maintenance;
REVOKE INSERT, UPDATE, DELETE ON supplier_application_attachment
    FROM nomi_maintenance;
GRANT SELECT ON supplier_application_attachment TO nomi_maintenance;

-- F.3 Scanner has no table privileges of any kind. It may execute exactly
-- three functions: claim, verdict and dispatch failure. The claim/verdict
-- functions also require session_user = nomi_scanner, so an accidental grant
-- to another role still fails closed.
REVOKE ALL ON upload_session, file_asset, file_asset_version,
    file_asset_version_scan_state, supplier_attachment_scan_job,
    supplier_application_attachment, platform_audit_event
    FROM nomi_scanner;
GRANT USAGE ON SCHEMA public TO nomi_scanner;

-- Audit is append-only for application roles. Runtime still inserts its own
-- events; maintenance and scanner cannot write it directly at all. Maintenance
-- repairs write through the internal helper (E.8) called by the definer repair
-- functions, never by the operator.
REVOKE UPDATE, DELETE ON platform_audit_event FROM nomi_runtime;
REVOKE ALL ON platform_audit_event FROM nomi_maintenance, nomi_scanner;
REVOKE INSERT ON platform_audit_event FROM nomi_maintenance;

-- F.3a PUBLIC never executes a nomi_* function (trigger functions, audit
-- helper and repair helpers included). Role-specific EXECUTE grants issued
-- above and below are unaffected.
DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT p.oid::regprocedure AS signature
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        JOIN pg_roles owner ON owner.oid = p.proowner
        WHERE n.nspname = 'public'
          AND p.proname LIKE 'nomi\_%'
          AND owner.rolname = 'nomi_migration'
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', r.signature);
    END LOOP;
END;
$$;

GRANT EXECUTE ON FUNCTION nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)
    TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_enqueue_scan_job(uuid, uuid, text, uuid, integer)
    TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)
    TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_respond_membership_invitation(uuid, uuid, boolean)
    TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_revoke_membership_invitation(uuid, uuid, uuid)
    TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)
    TO nomi_runtime;
-- The deferred owner-guard constraint trigger on enterprise_membership runs at
-- COMMIT as the session user (nomi_runtime), even when the row was written
-- inside a SECURITY DEFINER function. F.3a revoked PUBLIC EXECUTE from every
-- nomi_* function, so the pair must be granted explicitly or every membership
-- write fails with "permission denied for function". Trigger functions cannot
-- be invoked as ordinary functions, so EXECUTE confers no callable capability.
GRANT EXECUTE ON FUNCTION nomi_guard_enterprise_owner() TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_assert_enterprise_owner(uuid) TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint, text)
    TO nomi_scanner;
GRANT EXECUTE ON FUNCTION nomi_claim_scan_jobs(integer) TO nomi_scanner;
GRANT EXECUTE ON FUNCTION nomi_fail_scan_dispatch(uuid, text, text) TO nomi_scanner;
GRANT EXECUTE ON FUNCTION nomi_repair_file_asset_owner(uuid, uuid, uuid, text, text, uuid)
    TO nomi_maintenance;
GRANT EXECUTE ON FUNCTION nomi_delete_file_asset_version(uuid, uuid, text, text, text)
    TO nomi_maintenance;
GRANT EXECUTE ON FUNCTION nomi_repair_scan_state(uuid, text, text, text, text, uuid, text, text)
    TO nomi_maintenance;

-- F.3b Stop the default-privilege flow-back (REV6 P2-1). At the 569ea27 base
-- the bootstrap granted runtime SELECT, INSERT, UPDATE, DELETE on every future
-- table created by nomi_migration, and grant_runtime_role.sql repeated a blanket
-- DML grant. PR #6 93bf5e6 (CLAUDE-PR6-RUNTIME-ACL-HARDENING-001) already
-- changed the init default ACL to SELECT only and replaced the grant script
-- with an object allowlist. F.3b remains as an idempotent database-side
-- backstop: it removes table DML/TRUNCATE from the default and leaves SELECT
-- only, so even an older or misapplied bootstrap cannot restore runtime writes
-- on tables created after this migration. F.5 is the post-deploy re-check.
ALTER DEFAULT PRIVILEGES FOR ROLE nomi_migration IN SCHEMA public
    REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES FROM nomi_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE nomi_migration IN SCHEMA public
    GRANT SELECT ON TABLES TO nomi_runtime;

-- F.4 effective-privilege assertions. These fail the migration if any grant,
-- role inheritance, column grant or default-ACL path gives an application role
-- a capability the design forbids. has_table_privilege and has_function_privilege
-- include privileges inherited through role membership and applied default
-- ACLs, so they prove the explicit revokes above did not "flow back".
DO $$
DECLARE
    v_schema record;
BEGIN
    -- OWN-045: schema CREATE is a separate privilege boundary from table ACLs.
    -- Runtime must not be able to create objects in any non-system schema,
    -- including through a historical CREATE on public granted to PUBLIC. The
    -- deploy step (latest PR #6 OWN-044 bootstrap) converges public; a CREATE
    -- on any other business schema fails closed until an operator removes it.
    FOR v_schema IN
        SELECT n.oid, n.nspname FROM pg_namespace n
        WHERE n.nspname <> 'information_schema'
          AND n.nspname NOT LIKE 'pg\_%'
    LOOP
        IF has_schema_privilege('nomi_runtime', v_schema.oid, 'CREATE') THEN
            RAISE EXCEPTION
                'runtime has CREATE on schema % (direct or PUBLIC); converge before migration',
                v_schema.nspname;
        END IF;
    END LOOP;
    IF NOT has_schema_privilege('nomi_migration', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'migration lost CREATE on schema public';
    END IF;

    -- Runtime: read jobs, never write them.
    IF NOT has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'SELECT') THEN
        RAISE EXCEPTION 'runtime lost the job SELECT it needs';
    END IF;
    IF has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'TRUNCATE')
    THEN
        RAISE EXCEPTION 'runtime still has job DML (INSERT/UPDATE/DELETE/TRUNCATE)';
    END IF;
    IF has_any_column_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'UPDATE') THEN
        RAISE EXCEPTION 'runtime still has a column-level job UPDATE';
    END IF;

    -- Runtime cannot reach the scanner API or inherit the scanner role.
    IF has_function_privilege(
           'nomi_runtime',
           'nomi_claim_scan_jobs(integer)', 'EXECUTE')
       OR has_function_privilege(
           'nomi_runtime',
           'nomi_apply_scan_verdict(uuid,text,text,text,text,text,text,bigint,text)',
           'EXECUTE')
       OR has_function_privilege(
           'nomi_runtime', 'nomi_fail_scan_dispatch(uuid,text,text)', 'EXECUTE')
    THEN
        RAISE EXCEPTION 'runtime still has EXECUTE on a scanner-only function';
    END IF;
    IF pg_has_role('nomi_runtime', 'nomi_scanner', 'MEMBER')
       OR pg_has_role('nomi_runtime', 'nomi_maintenance', 'MEMBER')
    THEN
        RAISE EXCEPTION 'runtime inherits scanner or maintenance membership';
    END IF;

    -- Scanner: exactly the three EXECUTE grants, no table write.
    IF NOT has_function_privilege(
           'nomi_scanner',
           'nomi_apply_scan_verdict(uuid,text,text,text,text,text,text,bigint,text)',
           'EXECUTE')
    THEN
        RAISE EXCEPTION 'scanner cannot execute the verdict function';
    END IF;
    IF NOT has_function_privilege('nomi_scanner', 'nomi_claim_scan_jobs(integer)', 'EXECUTE') THEN
        RAISE EXCEPTION 'scanner cannot execute the claim function';
    END IF;
    IF has_table_privilege('nomi_scanner', 'supplier_attachment_scan_job', 'UPDATE')
       OR has_table_privilege('nomi_scanner', 'supplier_attachment_scan_job', 'INSERT')
       OR has_table_privilege('nomi_scanner', 'supplier_attachment_scan_job', 'DELETE')
    THEN
        RAISE EXCEPTION 'scanner still has direct job DML';
    END IF;

    -- Maintenance: no direct owner/version/scan-state DML, only repair EXECUTE.
    IF has_table_privilege('nomi_maintenance', 'file_asset', 'UPDATE')
       OR has_any_column_privilege('nomi_maintenance', 'file_asset', 'UPDATE')
    THEN
        RAISE EXCEPTION 'maintenance still has direct file_asset UPDATE';
    END IF;
    IF has_table_privilege('nomi_maintenance', 'file_asset_version', 'DELETE')
       OR has_table_privilege('nomi_maintenance', 'file_asset_version', 'INSERT')
       OR has_table_privilege('nomi_maintenance', 'file_asset_version', 'UPDATE')
    THEN
        RAISE EXCEPTION 'maintenance still has direct file_asset_version DML';
    END IF;
    IF has_table_privilege('nomi_maintenance', 'file_asset_version_scan_state', 'UPDATE')
       OR has_any_column_privilege('nomi_maintenance', 'file_asset_version_scan_state', 'UPDATE')
    THEN
        RAISE EXCEPTION 'maintenance still has direct scan-state UPDATE';
    END IF;
    IF has_table_privilege('nomi_maintenance', 'platform_audit_event', 'INSERT')
       OR has_table_privilege('nomi_maintenance', 'platform_audit_event', 'UPDATE')
       OR has_table_privilege('nomi_maintenance', 'platform_audit_event', 'DELETE')
    THEN
        RAISE EXCEPTION 'maintenance can still write the audit table directly';
    END IF;
    IF has_function_privilege(
           'nomi_maintenance',
           'nomi_write_maintenance_audit(text,text,uuid,text,uuid,uuid,text,jsonb)',
           'EXECUTE')
    THEN
        RAISE EXCEPTION 'maintenance can call the audit helper directly';
    END IF;
    IF NOT has_function_privilege(
           'nomi_maintenance',
           'nomi_repair_scan_state(uuid,text,text,text,text,uuid,text,text)',
           'EXECUTE')
    THEN
        RAISE EXCEPTION 'maintenance cannot execute the scan-state repair';
    END IF;
    IF NOT has_function_privilege(
           'nomi_maintenance',
           'nomi_repair_file_asset_owner(uuid,uuid,uuid,text,text,uuid)',
           'EXECUTE')
       OR NOT has_function_privilege(
           'nomi_maintenance',
           'nomi_delete_file_asset_version(uuid,uuid,text,text,text)',
           'EXECUTE')
    THEN
        RAISE EXCEPTION 'maintenance cannot execute an owner/version repair';
    END IF;
    IF has_table_privilege('nomi_maintenance', 'file_asset', 'TRUNCATE')
       OR has_table_privilege('nomi_maintenance', 'file_asset_version', 'TRUNCATE')
       OR has_table_privilege('nomi_maintenance', 'file_asset_version_scan_state', 'TRUNCATE')
       OR has_table_privilege('nomi_maintenance', 'supplier_attachment_scan_job', 'TRUNCATE')
    THEN
        RAISE EXCEPTION 'maintenance still has TRUNCATE on a guarded table';
    END IF;

    -- Runtime keeps SELECT on jobs but no write anywhere in the asset/version/
    -- scan-state surface (visibility UPDATE is the one deliberate column).
    IF has_table_privilege('nomi_runtime', 'file_asset', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'file_asset', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'file_asset', 'TRUNCATE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'TRUNCATE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'TRUNCATE')
    THEN
        RAISE EXCEPTION 'runtime still has write privileges on asset/version/scan-state';
    END IF;

    -- Proof and authorization tables are invisible to every application role.
    IF has_table_privilege('nomi_runtime', 'scan_job_dispatch_proof', 'SELECT')
       OR has_table_privilege('nomi_runtime', 'maintenance_authorization', 'SELECT')
       OR has_table_privilege('nomi_runtime', 'maintenance_exception_approval', 'SELECT')
       OR has_table_privilege('nomi_scanner', 'scan_job_dispatch_proof', 'SELECT')
       OR has_table_privilege('nomi_scanner', 'maintenance_authorization', 'SELECT')
       OR has_table_privilege('nomi_scanner', 'maintenance_exception_approval', 'SELECT')
    THEN
        RAISE EXCEPTION 'an application role can read proof or authorization tables';
    END IF;
    IF has_table_privilege('nomi_scanner', 'supplier_attachment_scan_job', 'TRUNCATE')
       OR has_table_privilege('nomi_scanner', 'supplier_attachment_scan_job', 'SELECT')
    THEN
        RAISE EXCEPTION 'scanner still has direct job table privileges';
    END IF;

    -- Operator owns/reads nothing directly; its only path is time-bound
    -- SET ROLE + repair EXECUTE. Run stage 3 outside an authorization window,
    -- otherwise inherited maintenance privileges make these assertions fail.
    IF has_table_privilege('nomi_operator', 'file_asset', 'SELECT')
       OR has_table_privilege('nomi_operator', 'file_asset_version', 'SELECT')
       OR has_table_privilege('nomi_operator', 'file_asset_version_scan_state', 'SELECT')
       OR has_table_privilege('nomi_operator', 'supplier_attachment_scan_job', 'SELECT')
       OR has_table_privilege('nomi_operator', 'platform_audit_event', 'SELECT')
       OR has_table_privilege('nomi_operator', 'scan_job_dispatch_proof', 'SELECT')
       OR has_table_privilege('nomi_operator', 'maintenance_authorization', 'SELECT')
       OR has_table_privilege('nomi_operator', 'maintenance_exception_approval', 'SELECT')
    THEN
        RAISE EXCEPTION 'operator has direct table privileges; use time-bound SET ROLE only';
    END IF;

    -- Default ACL must not re-grant table DML to runtime on future objects.
    IF EXISTS (
        SELECT 1
        FROM pg_default_acl d
        JOIN pg_roles owner ON owner.oid = d.defaclrole
        LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
        CROSS JOIN LATERAL aclexplode(d.defaclacl) a
        JOIN pg_roles grantee ON grantee.oid = a.grantee
        WHERE owner.rolname = 'nomi_migration'
          AND (n.nspname = 'public' OR d.defaclnamespace = 0)
          AND d.defaclobjtype = 'r'
          AND grantee.rolname = 'nomi_runtime'
          AND a.privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')
    ) THEN
        RAISE EXCEPTION 'default ACL still grants runtime table DML';
    END IF;

    -- Owner / trigger-bypass surface. Only the migration role may own the
    -- guarded tables; table owners can disable triggers, so an application
    -- role must never be one.
    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_roles r ON r.oid = c.relowner
        WHERE n.nspname = 'public'
          AND c.relname IN ('supplier_attachment_scan_job', 'file_asset',
                            'file_asset_version', 'file_asset_version_scan_state',
                            'scan_job_dispatch_proof', 'platform_audit_event',
                            'maintenance_authorization',
                            'maintenance_exception_approval')
          AND r.rolname <> 'nomi_migration'
    ) THEN
        RAISE EXCEPTION 'a guarded table is owned by a role other than nomi_migration';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        JOIN pg_roles r ON r.oid = p.proowner
        WHERE n.nspname = 'public'
          AND p.proname LIKE 'nomi\_%'
          AND p.prosecdef
          AND r.rolname <> 'nomi_migration'
    ) THEN
        RAISE EXCEPTION 'a SECURITY DEFINER function is not owned by nomi_migration';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname IN ('nomi_complete_upload_session', 'nomi_apply_scan_verdict',
                            'nomi_enqueue_scan_job', 'nomi_claim_scan_jobs',
                            'nomi_fail_scan_dispatch', 'nomi_write_maintenance_audit',
                            'nomi_require_maintenance_authorization',
                            'nomi_repair_file_asset_owner',
                            'nomi_delete_file_asset_version', 'nomi_repair_scan_state')
          AND NOT EXISTS (
              SELECT 1 FROM unnest(COALESCE(p.proconfig, ARRAY[]::text[])) cfg
              WHERE cfg LIKE 'search_path=%'
          )
    ) THEN
        RAISE EXCEPTION 'a SECURITY DEFINER function lacks a fixed search_path';
    END IF;
END;
$$;

-- F.4b protected-object matrix. Coverage is explicit so a future revision can
-- extend it rather than claim a broader guarantee:
--   * every protected table × every application role ×
--     {SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER};
--   * every table column × every application role ×
--     {SELECT, INSERT, UPDATE, REFERENCES} (the column-level privilege set);
--   * every nomi_* function × every application role EXECUTE;
--   * PUBLIC table ACLs and PUBLIC column ACLs on every protected table
--     (grantee 0 in relacl/attacl), plus PUBLIC EXECUTE on every nomi_* function.
-- has_*_privilege reports effective privileges, including inheritance and
-- default-ACL flow-back. This is the machine form of §11.17. It does not
-- enumerate owner-implicit rights (the owner is not an application role), and
-- it cannot detect a grant held through a role that is not in `roles`; adding
-- an application role requires adding it here.
DO $$
DECLARE
    protected_table text;
    role_name text;
    privilege_name text;
    column_name text;
    privilege_index integer;
    fn record;
    expected boolean;
    table_expected boolean[] := ARRAY[]::boolean[];
    e11_signature text;
    e11_oid oid;
    roles text[] := ARRAY['nomi_runtime', 'nomi_scanner', 'nomi_maintenance', 'nomi_operator'];
    tables text[] := ARRAY[
        'file_asset',
        'file_asset_version',
        'file_asset_version_scan_state',
        'supplier_attachment_scan_job',
        'supplier_application_attachment',
        'platform_audit_event',
        'upload_session',
        'enterprise_membership',
        'enterprise_membership_event',
        'scan_job_dispatch_proof',
        'maintenance_authorization',
        'maintenance_exception_approval'
    ];
    privileges text[] := ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'];
    column_privileges text[] := ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES'];
BEGIN
    -- E.11 completeness contract (OWN-029). Checking only the invite function
    -- lets a deployment claim the hardened membership ACL with accept/decline,
    -- invitation-revoke or member-update missing or drifted; the runtime then
    -- has no direct DML and no working writer. Require all four exact
    -- signatures before the rest of the matrix runs (fail closed).
    FOREACH e11_signature IN ARRAY ARRAY[
        'public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)',
        'public.nomi_respond_membership_invitation(uuid, uuid, boolean)',
        'public.nomi_revoke_membership_invitation(uuid, uuid, uuid)',
        'public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'
    ] LOOP
        e11_oid := to_regprocedure(e11_signature);
        IF e11_oid IS NULL THEN
            RAISE EXCEPTION 'E.11 writer set incomplete: % is missing', e11_signature;
        END IF;
        IF NOT (SELECT p.prosecdef FROM pg_proc p WHERE p.oid = e11_oid) THEN
            RAISE EXCEPTION 'E.11 writer is not SECURITY DEFINER: %', e11_signature;
        END IF;
        IF (SELECT r.rolname
            FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner
            WHERE p.oid = e11_oid) <> 'nomi_migration' THEN
            RAISE EXCEPTION 'E.11 writer is not owned by nomi_migration: %', e11_signature;
        END IF;
        IF NOT EXISTS (
            SELECT 1
            FROM pg_proc p
            CROSS JOIN LATERAL unnest(COALESCE(p.proconfig, ARRAY[]::text[])) cfg
            WHERE p.oid = e11_oid
              AND regexp_replace(cfg, '\s*,\s*', ', ', 'g') =
                  'search_path=pg_catalog, public'
        ) THEN
            RAISE EXCEPTION 'E.11 writer lacks the fixed search_path: %', e11_signature;
        END IF;
        IF NOT has_function_privilege('nomi_runtime', e11_oid, 'EXECUTE') THEN
            RAISE EXCEPTION 'runtime cannot EXECUTE E.11 writer: %', e11_signature;
        END IF;
        IF EXISTS (
            SELECT 1
            FROM pg_proc p
            CROSS JOIN LATERAL aclexplode(
                COALESCE(p.proacl, acldefault('f', p.proowner))) a
            WHERE p.oid = e11_oid
              AND a.grantee = 0
              AND a.privilege_type = 'EXECUTE'
        ) THEN
            RAISE EXCEPTION 'PUBLIC can EXECUTE E.11 writer: %', e11_signature;
        END IF;
    END LOOP;

    -- No extra overload of an E.11 name may exist: a drifting signature (for
    -- example a three-argument invite) must not be mistaken for a writer.
    IF EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname IN (
              'nomi_invite_enterprise_member',
              'nomi_respond_membership_invitation',
              'nomi_revoke_membership_invitation',
              'nomi_update_enterprise_member')
          AND NOT (p.oid = ANY (ARRAY[
              to_regprocedure('public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)')::oid,
              to_regprocedure('public.nomi_respond_membership_invitation(uuid, uuid, boolean)')::oid,
              to_regprocedure('public.nomi_revoke_membership_invitation(uuid, uuid, uuid)')::oid,
              to_regprocedure('public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)')::oid
          ]))
    ) THEN
        RAISE EXCEPTION 'E.11 writer signature drift: unexpected overload';
    END IF;

    -- Stage 3 requires EVERY protected object to exist. A missing table is a
    -- failed migration, not a table to skip: silently skipping would let a
    -- deployment pass the matrix with an object (and its ACL) absent.
    FOREACH protected_table IN ARRAY tables LOOP
        IF to_regclass('public.' || protected_table) IS NULL THEN
            RAISE EXCEPTION 'F.4b: required protected table % is missing', protected_table;
        END IF;
        FOREACH role_name IN ARRAY roles LOOP
            table_expected := ARRAY[]::boolean[];
            FOREACH privilege_name IN ARRAY privileges LOOP
                expected :=
                    (role_name = 'nomi_runtime'
                     AND privilege_name = 'SELECT'
                     AND protected_table IN (
                         'file_asset', 'file_asset_version',
                         'file_asset_version_scan_state',
                         'supplier_attachment_scan_job',
                         'supplier_application_attachment',
                         'platform_audit_event',
                         'upload_session',
                         'enterprise_membership',
                         'enterprise_membership_event'))
                    OR (role_name = 'nomi_runtime'
                        AND privilege_name = 'INSERT'
                        AND protected_table IN (
                            'platform_audit_event', 'upload_session'))
                    OR (role_name = 'nomi_maintenance'
                        AND privilege_name = 'SELECT'
                        AND protected_table IN (
                            'file_asset', 'file_asset_version',
                            'file_asset_version_scan_state',
                            'supplier_application_attachment'))
                    OR (role_name = 'nomi_maintenance'
                        AND privilege_name = 'DELETE'
                        AND protected_table IN (
                            'enterprise_membership',
                            'enterprise_membership_event'));
                table_expected := table_expected || expected;

                IF has_table_privilege(
                       role_name, 'public.' || protected_table, privilege_name
                   ) <> expected
                THEN
                    RAISE EXCEPTION
                        'ACL matrix mismatch: role=% table=% privilege=% expected=%',
                        role_name, protected_table, privilege_name, expected;
                END IF;
            END LOOP;

            FOR column_name IN
                SELECT c.column_name
                FROM information_schema.columns c
                WHERE c.table_schema = 'public'
                  AND c.table_name = protected_table
            LOOP
                FOR privilege_index IN 1..array_length(column_privileges, 1) LOOP
                    privilege_name := column_privileges[privilege_index];
                    expected := table_expected[array_position(privileges, privilege_name)]
                        OR (role_name = 'nomi_runtime'
                            AND privilege_name = 'UPDATE'
                            AND ((protected_table = 'file_asset'
                                  AND column_name = 'visibility')
                                 OR (protected_table = 'upload_session'
                                     AND column_name = 'revoked_at')
                                 OR (protected_table = 'supplier_application_attachment'
                                     AND column_name = 'revision_id')));
                    IF has_column_privilege(
                           role_name, 'public.' || protected_table,
                           column_name, privilege_name
                       ) <> expected
                    THEN
                        RAISE EXCEPTION
                            'ACL column mismatch: role=% table=%.% privilege=% expected=%',
                            role_name, protected_table, column_name,
                            privilege_name, expected;
                    END IF;
                END LOOP;
            END LOOP;
        END LOOP;
    END LOOP;

    -- Function EXECUTE matrix. Trigger and helper functions are executable by
    -- no application role, except the owner-guard trigger pair: the deferred
    -- constraint trigger runs at COMMIT as the session user, so runtime needs
    -- EXECUTE on nomi_guard_enterprise_owner/nomi_assert_enterprise_owner.
    -- Trigger functions cannot be called as ordinary functions. Only the
    -- listed controlled functions are granted.
    FOR fn IN
        SELECT p.oid, p.proname
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname LIKE 'nomi\_%'
    LOOP
        FOREACH role_name IN ARRAY roles LOOP
            expected :=
                (fn.proname IN ('nomi_complete_upload_session', 'nomi_enqueue_scan_job',
                                'nomi_invite_enterprise_member',
                                'nomi_respond_membership_invitation',
                                'nomi_revoke_membership_invitation',
                                'nomi_update_enterprise_member',
                                'nomi_guard_enterprise_owner',
                                'nomi_assert_enterprise_owner')
                 AND role_name = 'nomi_runtime')
                OR (fn.proname IN ('nomi_claim_scan_jobs', 'nomi_apply_scan_verdict',
                                   'nomi_fail_scan_dispatch')
                    AND role_name = 'nomi_scanner')
                OR (fn.proname IN ('nomi_repair_file_asset_owner',
                                   'nomi_delete_file_asset_version',
                                   'nomi_repair_scan_state')
                    AND role_name = 'nomi_maintenance');
            IF has_function_privilege(role_name, fn.oid, 'EXECUTE') <> expected THEN
                RAISE EXCEPTION
                    'ACL function mismatch: role=% function=%(%) expected=%',
                    role_name, fn.proname, fn.oid, expected;
            END IF;
        END LOOP;
    END LOOP;

    IF EXISTS (
        SELECT 1
        FROM pg_proc p
        CROSS JOIN LATERAL aclexplode(
            COALESCE(p.proacl, acldefault('f', p.proowner))) a
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname LIKE 'nomi\_%'
          AND a.grantee = 0
          AND a.privilege_type = 'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PUBLIC can execute a nomi_* function';
    END IF;

    -- PUBLIC must hold no table or column privilege on a protected object.
    -- Table ACLs live in pg_class.relacl; column ACLs live in
    -- pg_attribute.attacl and are not visible through relacl. Checking both
    -- prevents a legacy `GRANT ... TO PUBLIC` from surviving a table-level
    -- REVOKE that never touched the column ACL.
    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL aclexplode(
            COALESCE(c.relacl, acldefault('r', c.relowner))) a
        WHERE n.nspname = 'public'
          AND c.relname = ANY (tables)
          AND a.grantee = 0
          AND a.privilege_type IN (
              'SELECT', 'INSERT', 'UPDATE', 'DELETE',
              'TRUNCATE', 'REFERENCES', 'TRIGGER')
    ) THEN
        RAISE EXCEPTION 'PUBLIC holds a protected table privilege';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_attribute att
        JOIN pg_class c ON c.oid = att.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL aclexplode(att.attacl) a
        WHERE n.nspname = 'public'
          AND c.relname = ANY (tables)
          AND att.attnum > 0
          AND NOT att.attisdropped
          AND a.grantee = 0
    ) THEN
        RAISE EXCEPTION 'PUBLIC holds a protected column privilege';
    END IF;
END;
$$;

-- F.5 deployment re-check (REV6 P2-1, extended by REV7 OWN-017). Run this block
-- as a deployment gate after the migration AND after every execution of a
-- role/grant script (including grant_runtime_role.sql, which PR #6 67a7c51
-- hardened to an object allowlist). The compose order is migrate -> db-grants
-- (this script and F.5) -> api; a failure here aborts db-grants, so the API
-- never starts with re-opened privileges. Re-run after any grant/role change.
-- STAGE GATE: this is the STAGE 3 block (design §11.13). Stages 1-2 run only
-- the new-object subset, because the legacy asset/version/job grants are
-- intentionally still present until the cutover; running the full block
-- against a stage-1 schema reports a false failure. The required-object
-- preflight below is still stage-3 mandatory and never skips an absent object.
DO $$
DECLARE
    e11_signature text;
    e11_oid oid;
    required_table text;
    required_function text;
    v_schema record;
BEGIN
    -- Stage-3 required-object preflight (PR8-STAGE-COMPATIBILITY-REPAIR-001).
    -- F.5 is the deployment gate for the COMPLETE stage-3 schema. It must not
    -- pass by skipping an object that is absent or renamed: a missing required
    -- table or function aborts before any privilege is re-checked. The old
    -- `IF to_regclass(...) IS NOT NULL` guards turned a dropped upload_session
    -- or membership writer into a silent pass; they are removed.
    FOREACH required_table IN ARRAY ARRAY[
        'public.file_asset',
        'public.file_asset_version',
        'public.file_asset_version_scan_state',
        'public.supplier_attachment_scan_job',
        'public.supplier_application_attachment',
        'public.platform_audit_event',
        'public.upload_session',
        'public.enterprise_membership',
        'public.enterprise_membership_event',
        'public.scan_job_dispatch_proof',
        'public.maintenance_authorization',
        'public.maintenance_exception_approval'
    ] LOOP
        IF to_regclass(required_table) IS NULL THEN
            RAISE EXCEPTION 'F.5: required table % is missing', required_table;
        END IF;
    END LOOP;

    FOREACH required_function IN ARRAY ARRAY[
        'public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)',
        'public.nomi_enqueue_scan_job(uuid, uuid, text, uuid, integer)',
        'public.nomi_apply_scan_verdict(uuid, text, text, text, text, text, text, bigint, text)',
        'public.nomi_claim_scan_jobs(integer)',
        'public.nomi_fail_scan_dispatch(uuid, text, text)',
        'public.nomi_repair_file_asset_owner(uuid, uuid, uuid, text, text, uuid)',
        'public.nomi_delete_file_asset_version(uuid, uuid, text, text, text)',
        'public.nomi_repair_scan_state(uuid, text, text, text, text, uuid, text, text)',
        'public.nomi_write_maintenance_audit(text, text, uuid, text, uuid, uuid, text, jsonb)',
        'public.nomi_require_maintenance_authorization(text, text)',
        'public.nomi_guard_enterprise_owner()',
        'public.nomi_assert_enterprise_owner(uuid)'
    ] LOOP
        IF to_regprocedure(required_function) IS NULL THEN
            RAISE EXCEPTION 'F.5: required function % is missing', required_function;
        END IF;
    END LOOP;

    -- OWN-045: re-check the schema CREATE boundary after the grant/role script.
    FOR v_schema IN
        SELECT n.oid, n.nspname FROM pg_namespace n
        WHERE n.nspname <> 'information_schema'
          AND n.nspname NOT LIKE 'pg\_%'
    LOOP
        IF has_schema_privilege('nomi_runtime', v_schema.oid, 'CREATE') THEN
            RAISE EXCEPTION
                'F.5: runtime has CREATE on schema % (direct or PUBLIC)',
                v_schema.nspname;
        END IF;
    END LOOP;
    IF NOT has_schema_privilege('nomi_migration', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'F.5: migration lost CREATE on schema public';
    END IF;
    IF has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'TRUNCATE')
       OR has_any_column_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'UPDATE')
    THEN
        RAISE EXCEPTION 'F.5: runtime regained scan-job write privileges';
    END IF;
    IF has_table_privilege('nomi_runtime', 'file_asset', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'file_asset', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'DELETE')
    THEN
        RAISE EXCEPTION 'F.5: runtime regained asset/version/scan-state write privileges';
    END IF;
    IF has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'INSERT')
       OR has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'TRUNCATE')
    THEN
        RAISE EXCEPTION 'F.5: runtime regained direct attachment creation/update privileges';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
          AND c.table_name = 'supplier_application_attachment'
          AND c.column_name <> 'revision_id'
          AND has_column_privilege(
                  'nomi_runtime', 'supplier_application_attachment',
                  c.column_name, 'UPDATE')
    ) THEN
        RAISE EXCEPTION 'F.5: runtime regained an attachment UPDATE column beyond revision_id';
    END IF;
    -- F.5a shared upload session. The runtime contract is SELECT + INSERT and
    -- the one-way revocation column only. A legacy grant script or a manual
    -- GRANT can restore table UPDATE/DELETE or an arbitrary column UPDATE;
    -- this block is the post-script gate that must fail closed. It runs as the
    -- db-grants step, and compose makes api depend on db-grants, so a failure
    -- blocks API startup. Run it again after every role/grant script change.
    -- Existence is asserted by the preflight above. The old
    -- `IF to_regclass('public.upload_session') IS NOT NULL` wrapper is removed:
    -- it turned a dropped/renamed session table into a passing deployment.
    IF NOT has_table_privilege('nomi_runtime', 'upload_session', 'SELECT')
       OR NOT has_table_privilege('nomi_runtime', 'upload_session', 'INSERT')
       OR NOT has_column_privilege('nomi_runtime', 'upload_session', 'revoked_at', 'UPDATE')
    THEN
        RAISE EXCEPTION 'F.5: runtime lost the upload_session minimum grants';
    END IF;
    IF has_table_privilege('nomi_runtime', 'upload_session', 'UPDATE')
       OR has_table_privilege('nomi_runtime', 'upload_session', 'DELETE')
       OR has_table_privilege('nomi_runtime', 'upload_session', 'TRUNCATE')
    THEN
        RAISE EXCEPTION 'F.5: runtime has a forbidden upload_session table privilege';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
          AND c.table_name = 'upload_session'
          AND c.column_name <> 'revoked_at'
          AND has_column_privilege(
                  'nomi_runtime', 'upload_session', c.column_name, 'UPDATE')
    ) THEN
        RAISE EXCEPTION 'F.5: runtime regained an upload_session UPDATE column';
    END IF;
    IF has_table_privilege('nomi_maintenance', 'file_asset', 'UPDATE')
       OR has_any_column_privilege('nomi_maintenance', 'file_asset', 'UPDATE')
       OR has_table_privilege('nomi_maintenance', 'file_asset_version', 'DELETE')
       OR has_table_privilege('nomi_maintenance', 'file_asset_version_scan_state', 'UPDATE')
       OR has_any_column_privilege('nomi_maintenance', 'file_asset_version_scan_state', 'UPDATE')
    THEN
        RAISE EXCEPTION 'F.5: maintenance regained direct repair DML';
    END IF;
    -- F.5b enterprise membership (OWN-024/OWN-029). Once the controlled
    -- writers E.11 exist, runtime must not hold INSERT/UPDATE/DELETE/TRUNCATE
    -- or any column INSERT/UPDATE on the membership tables; every write must
    -- pass the actor, tenant and last-owner checks in those SECURITY DEFINER
    -- functions, in the same transaction as the audit event. A legacy grant
    -- script that keeps enterprise_membership in its business-DML loop
    -- re-opens the table and this gate fails. Maintenance keeps its explicit
    -- DELETE repair privilege; scanner/operator/PUBLIC hold nothing (F.4b
    -- checks the full matrix).
    --
    -- The gate requires the COMPLETE four-function set with exact signatures:
    -- checking only the invite function would accept a deployment where
    -- accept/decline, invitation-revoke or member-update are missing or
    -- drifted, while runtime has already lost direct DML (fail closed).
    -- Existence is asserted by the preflight. The old
    -- `IF to_regclass('public.enterprise_membership') IS NOT NULL` wrapper is
    -- removed: a dropped/renamed membership table must fail the gate, not skip
    -- the writer-set check.
    FOREACH e11_signature IN ARRAY ARRAY[
            'public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)',
            'public.nomi_respond_membership_invitation(uuid, uuid, boolean)',
            'public.nomi_revoke_membership_invitation(uuid, uuid, uuid)',
            'public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'
        ] LOOP
            e11_oid := to_regprocedure(e11_signature);
            IF e11_oid IS NULL THEN
                RAISE EXCEPTION 'F.5: E.11 writer set incomplete: % is missing', e11_signature;
            END IF;
            IF NOT (SELECT p.prosecdef FROM pg_proc p WHERE p.oid = e11_oid) THEN
                RAISE EXCEPTION 'F.5: E.11 writer is not SECURITY DEFINER: %', e11_signature;
            END IF;
            IF (SELECT r.rolname
                FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner
                WHERE p.oid = e11_oid) <> 'nomi_migration' THEN
                RAISE EXCEPTION 'F.5: E.11 writer is not owned by nomi_migration: %', e11_signature;
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM pg_proc p
                CROSS JOIN LATERAL unnest(COALESCE(p.proconfig, ARRAY[]::text[])) cfg
                WHERE p.oid = e11_oid
                  AND regexp_replace(cfg, '\s*,\s*', ', ', 'g') =
                      'search_path=pg_catalog, public'
            ) THEN
                RAISE EXCEPTION 'F.5: E.11 writer lacks the fixed search_path: %', e11_signature;
            END IF;
            IF NOT has_function_privilege('nomi_runtime', e11_oid, 'EXECUTE') THEN
                RAISE EXCEPTION 'F.5: runtime cannot EXECUTE E.11 writer: %', e11_signature;
            END IF;
            IF EXISTS (
                SELECT 1
                FROM pg_proc p
                CROSS JOIN LATERAL aclexplode(
                    COALESCE(p.proacl, acldefault('f', p.proowner))) a
                WHERE p.oid = e11_oid
                  AND a.grantee = 0
                  AND a.privilege_type = 'EXECUTE'
            ) THEN
                RAISE EXCEPTION 'F.5: PUBLIC can EXECUTE E.11 writer: %', e11_signature;
            END IF;
        END LOOP;
        IF EXISTS (
            SELECT 1
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public'
              AND p.proname IN (
                  'nomi_invite_enterprise_member',
                  'nomi_respond_membership_invitation',
                  'nomi_revoke_membership_invitation',
                  'nomi_update_enterprise_member')
              AND NOT (p.oid = ANY (ARRAY[
                  to_regprocedure('public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)')::oid,
                  to_regprocedure('public.nomi_respond_membership_invitation(uuid, uuid, boolean)')::oid,
                  to_regprocedure('public.nomi_revoke_membership_invitation(uuid, uuid, uuid)')::oid,
                  to_regprocedure('public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)')::oid
              ]))
        ) THEN
            RAISE EXCEPTION 'F.5: E.11 writer signature drift: unexpected overload';
        END IF;

        IF NOT has_table_privilege('nomi_runtime', 'enterprise_membership', 'SELECT')
        THEN
            RAISE EXCEPTION 'F.5: runtime lost enterprise_membership SELECT';
        END IF;
        IF has_table_privilege('nomi_runtime', 'enterprise_membership', 'INSERT')
           OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
           OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'DELETE')
           OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'TRUNCATE')
           OR has_any_column_privilege('nomi_runtime', 'enterprise_membership', 'INSERT')
           OR has_any_column_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
        THEN
            RAISE EXCEPTION 'F.5: runtime regained direct enterprise_membership DML';
        END IF;
        IF has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
           OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'UPDATE')
           OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'DELETE')
           OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'TRUNCATE')
           OR has_any_column_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
           OR has_any_column_privilege('nomi_runtime', 'enterprise_membership_event', 'UPDATE')
        THEN
            RAISE EXCEPTION 'F.5: runtime can forge enterprise_membership_event rows';
        END IF;
        IF EXISTS (
            SELECT 1
            FROM pg_class t
            CROSS JOIN LATERAL aclexplode(t.relacl) a
            WHERE t.oid = 'public.enterprise_membership'::regclass
              AND a.grantee = 0
              AND a.privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')
        ) OR EXISTS (
            SELECT 1
            FROM pg_attribute c
            CROSS JOIN LATERAL aclexplode(c.attacl) a
            WHERE c.attrelid = 'public.enterprise_membership'::regclass
              AND c.attnum > 0
              AND NOT c.attisdropped
              AND a.grantee = 0
              AND a.privilege_type IN ('INSERT', 'UPDATE')
        )
        THEN
            RAISE EXCEPTION 'F.5: PUBLIC can write enterprise_membership';
        END IF;
    -- (outer enterprise_membership IF removed; existence is asserted above)
    IF EXISTS (
        SELECT 1
        FROM pg_default_acl d
        JOIN pg_roles owner ON owner.oid = d.defaclrole
        CROSS JOIN LATERAL aclexplode(d.defaclacl) a
        JOIN pg_roles grantee ON grantee.oid = a.grantee
        WHERE owner.rolname = 'nomi_migration'
          AND (d.defaclnamespace = 0 OR d.defaclnamespace =
               (SELECT oid FROM pg_namespace WHERE nspname = 'public'))
          AND d.defaclobjtype = 'r'
          AND grantee.rolname = 'nomi_runtime'
          AND a.privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')
    ) THEN
        RAISE EXCEPTION 'F.5: default ACL still grants runtime table DML';
    END IF;
END;
$$;

-- Rollout ordering (hard gate; see §11.13). A single migration cannot both add
-- the guard/revokes and keep the legacy runtime path alive:
--   stage 1 (this file's additive schema, D.1-D.3 and the PART E objects that
--     do not replace an existing trigger body; NOT E.1/E.2/E.3 digest
--     triggers/E.4b/E.5a/E.5b/E.6/E.10 trigger, NOT D.1a plus the owner CHECK,
--     NOT the F.1/F.1a/F.1b revokes on pre-existing tables):
--     create the upload session table, canonical state, dispatch proof,
--     authorization tables, completion/enqueue/claim/verdict/repair functions,
--     and grants for new objects; legacy upload and callback paths continue to
--     run.
--   stage 2 (application/services release; no DDL):
--     the supplier attachment upload calls nomi_complete_upload_session with
--     purpose supplier_application_attachment; product media creates sessions
--     and binds the returned target; the trusted scanner service uses its own
--     nomi_scanner credential to claim and apply verdicts. Product/library
--     readers move to the canonical join (E.7).
--   stage 3 (forward migration; same release as the cutover):
--     run D.1a interim owner re-backfill and fail-closed preflight, then add
--     and validate ck_file_asset_owner_required; create
--     trg_guard_file_asset_owner, trg_file_asset_version_immutable, the E.3
--     digest triggers, trg_guard_scan_job_terminal_state,
--     trg_guard_scan_job_insert_delete, trg_guard_attachment_revision_binding
--     and trg_validate_file_asset_relation_target; replace the E.6 function
--     body; apply the attachment projection revokes (F.1a), the remaining
--     revokes, the default-ACL tightening (F.3b) and the F.4 assertions.
--     F.5 is re-run after migration and after any grant/role script and
--     asserts every required table/function exists (it no longer skips a
--     missing object).
-- Enabling E.1/E.2/E.4b/E.5a/E.5b/E.6/E.10 before the code cutover makes the
-- legacy path fail closed with 500/42501; adding the owner CHECK before D.1a
-- rejects valid interim assets; revoking before the cutover makes it fail
-- with 42501. Every existing writer must have a controlled entry point before
-- stage 3: asset/version INSERT and scan-job INSERT/DELETE exist only in
-- nomi_complete_upload_session / nomi_enqueue_scan_job; attachment INSERT only
-- in the completion function; attachment UPDATE only revision_id outside the
-- verdict function. There is no "old API disabled, new path only handles
-- product images" gap: both purposes share the same completion function.
-- nomi_runtime never receives INSERT/UPDATE/DELETE on the job table, INSERT on
-- file_asset/version, or UPDATE on the canonical state. Its only job write path
-- is EXECUTE on nomi_enqueue_scan_job; its only verdict path is none — the
-- callback service, not the API, holds the scanner credential. The E.1/E.2/
-- E.5a/E.5b triggers repeat each denial if a grant is restored by mistake.

-- ===========================================================================
-- PART G — Reconciliation queries (read-only; run before enabling readers)
-- ===========================================================================

-- G.1 canonical state versus the legacy attachment projection.
SELECT
    v.id AS file_asset_version_id,
    s.scan_status AS canonical_scan_status,
    s.availability_status AS canonical_availability,
    array_agg(DISTINCT a.scan_status) FILTER (WHERE a.id IS NOT NULL) AS attachment_scan_status,
    array_agg(DISTINCT a.attachment_status) FILTER (WHERE a.id IS NOT NULL) AS attachment_status,
    count(a.id) AS attachment_rows
FROM file_asset_version v
LEFT JOIN file_asset_version_scan_state s ON s.file_asset_version_id = v.id
LEFT JOIN supplier_application_attachment a
  ON a.file_asset_version_id = v.id
 AND a.deleted_at IS NULL
GROUP BY v.id, s.scan_status, s.availability_status
HAVING s.scan_status IS NULL
    OR (s.scan_status = 'clean' AND s.availability_status = 'available'
        AND NOT (array_agg(DISTINCT a.scan_status) FILTER (WHERE a.id IS NOT NULL) = ARRAY['clean']::varchar[]))
    OR (s.scan_status = 'infected'
        AND NOT (array_agg(DISTINCT a.attachment_status) FILTER (WHERE a.id IS NOT NULL) = ARRAY['quarantined']::varchar[]))
    -- Fail-closed rows: a version with attachments but an unknown canonical
    -- scan state came from an unrecognized or conflicting pair in D.3 and must
    -- be reviewed before readers are enabled.
    OR (s.scan_status = 'unknown' AND count(a.id) > 0)
    -- More than one distinct projection pair means a conflicting legacy row.
    OR (count(DISTINCT (a.scan_status, a.attachment_status))
        FILTER (WHERE a.id IS NOT NULL) > 1)
    -- NULL statuses are impossible after B.10 but remain a reconciliation row.
    OR (count(*) FILTER (
            WHERE a.id IS NOT NULL
              AND (a.scan_status IS NULL OR a.attachment_status IS NULL)) > 0)
    -- No attachment but a live job must be canonical pending.
    OR (count(a.id) = 0
        AND EXISTS (
            SELECT 1 FROM supplier_attachment_scan_job j
            WHERE j.file_asset_version_id = v.id
              AND j.status IN ('queued', 'submitted'))
        AND s.scan_status IS DISTINCT FROM 'pending')
    -- No attachment and no live job must be canonical not_scanned.
    OR (count(a.id) = 0
        AND NOT EXISTS (
            SELECT 1 FROM supplier_attachment_scan_job j
            WHERE j.file_asset_version_id = v.id
              AND j.status IN ('queued', 'submitted'))
        AND s.scan_status IS DISTINCT FROM 'not_scanned')
ORDER BY v.id;

-- G.2 product images whose canonical binding no longer validates.
SELECT pi.id AS product_image_id, pi.file_asset_id, pi.file_asset_version_id
FROM product_image pi
LEFT JOIN v_file_asset_version_access v
  ON v.file_asset_id = pi.file_asset_id
 AND v.file_asset_version_id = pi.file_asset_version_id
WHERE v.file_asset_id IS NULL
   OR v.owner_enterprise_id IS DISTINCT FROM pi.enterprise_id
   OR v.storage_key IS DISTINCT FROM pi.storage_key
   OR v.scan_status <> 'clean'
   OR v.availability_status <> 'available'
   OR v.archived_at IS NOT NULL;

-- G.3 jobs whose terminal verdict disagrees with canonical state.
SELECT j.id AS scan_job_id, j.status AS job_status, j.verdict,
       s.scan_status AS canonical_scan_status
FROM supplier_attachment_scan_job j
LEFT JOIN file_asset_version_scan_state s
  ON s.file_asset_version_id = j.file_asset_version_id
WHERE j.status IN ('clean', 'infected', 'error')
  AND (
      s.file_asset_version_id IS NULL
      OR (j.status = 'clean' AND s.scan_status <> 'clean')
      OR (j.status = 'infected' AND s.scan_status <> 'infected')
      OR (j.status = 'error' AND s.scan_status <> 'error')
  );

-- G.4 dispatch-proof and lease drift. A submitted job must have exactly one
-- active proof and a future lease; an expired lease with no active proof means
-- the dispatch was abandoned; a consumed proof on a non-terminal job means the
-- verdict transaction did not commit (the callback must be retried with a new
-- claim). Read-only; each row needs a reviewed decision, not automatic repair.
SELECT j.id AS scan_job_id, j.status, j.lease_expires_at,
       p.id AS proof_id, p.issued_at, p.expires_at, p.consumed_at, p.invalidated_at
FROM supplier_attachment_scan_job j
LEFT JOIN scan_job_dispatch_proof p
  ON p.scan_job_id = j.id
 AND p.consumed_at IS NULL
 AND p.invalidated_at IS NULL
WHERE (j.status = 'submitted' AND p.id IS NULL)
   OR (j.status = 'submitted' AND j.lease_expires_at <= now())
   OR (j.status IN ('queued', 'error') AND j.lease_expires_at IS NOT NULL)
   OR (j.status NOT IN ('clean', 'infected', 'error', 'cancelled')
       AND EXISTS (
           SELECT 1 FROM scan_job_dispatch_proof pc
           WHERE pc.scan_job_id = j.id
             AND pc.consumed_at IS NOT NULL))
ORDER BY j.created_at;

-- G.5 relation targets that do not belong to the asset owner. Run before E.10
-- is created (and as a periodic consistency check). Existing rows are not
-- rewritten by the migration; each mismatch needs a reviewed decision. Product
-- fields are shown for product_document/product_image; the factory column
-- carries the active enterprise_factory_relation target.
SELECT r.id AS relation_id, r.file_asset_id, r.relation_type,
       r.enterprise_id, r.factory_profile_id, r.product_id,
       fa.owner_enterprise_id,
       CASE
           WHEN r.relation_type = 'enterprise_document' THEN r.enterprise_id
           WHEN r.relation_type = 'factory_document' THEN (
               SELECT efr.enterprise_id
               FROM enterprise_factory_relation efr
               WHERE efr.factory_profile_id = r.factory_profile_id
                 AND efr.enterprise_id = fa.owner_enterprise_id
                 AND efr.relation_status = 'active'
               LIMIT 1)
           WHEN r.relation_type IN ('product_document', 'product_image') THEN (
               SELECT p.enterprise_id FROM product p WHERE p.id = r.product_id)
       END AS target_enterprise_id
FROM file_asset_relation r
JOIN file_asset fa ON fa.id = r.file_asset_id
WHERE fa.owner_enterprise_id IS NULL
   OR CASE
          WHEN r.relation_type = 'enterprise_document' THEN r.enterprise_id
          WHEN r.relation_type = 'factory_document' THEN (
              SELECT efr.enterprise_id
              FROM enterprise_factory_relation efr
              WHERE efr.factory_profile_id = r.factory_profile_id
                AND efr.enterprise_id = fa.owner_enterprise_id
                AND efr.relation_status = 'active'
              LIMIT 1)
          WHEN r.relation_type IN ('product_document', 'product_image') THEN (
              SELECT p.enterprise_id FROM product p WHERE p.id = r.product_id)
      END IS DISTINCT FROM fa.owner_enterprise_id
ORDER BY r.file_asset_id, r.relation_type;

-- ===========================================================================
-- PART H — Forward-only policy and test mapping
-- ===========================================================================
-- Every migration produced from this draft is forward-only. Downgrades raise
-- and instruct a reviewed forward repair; no destructive rollback deletes rows.
--
-- OWN-045 schema CREATE matrix (DESIGN ONLY, NOT RUN). F.4 and F.5 check the
-- effective CREATE privilege for nomi_runtime on every non-system schema, so
-- both direct and PUBLIC-derived grants are covered:
--   * GRANT CREATE ON SCHEMA public TO nomi_runtime      -> F.4 and F.5 raise;
--   * GRANT CREATE ON SCHEMA public TO PUBLIC            -> F.4 and F.5 raise;
--   * GRANT CREATE ON SCHEMA <business> TO nomi_runtime  -> F.4 and F.5 raise;
--   * latest PR #6 OWN-044 bootstrap converges public    -> F.4 and F.5 pass;
--   * REVOKE the injected grant                         -> F.4 and F.5 pass.
-- Record the PG16 version, exact commands and exit codes in the submitter
-- report. The deploy order must run the latest PR #6 role/grant gate before
-- this migration; PR #6 fresh-stack CI alone does not prove a historical
-- PUBLIC CREATE was converged (OWN-044 adds the hostile ACL case there).
--
-- The required PG16 tests are listed in the design document §11.10, §11.19
-- and §11.21. Except for the submitter-reported checks noted at the end of this
-- section, they are NOT RUN. In particular:
--   * raw, unmodified DDL on the real 0024 / 104-table baseline runs with
--     ON_ERROR_STOP=1; C.5a must not re-add the 0008 columns or CHECKs;
--   * claim works on stock PG16 without pgcrypto (core UUID nonce);
--   * runtime direct INSERT on file_asset/file_asset_version is denied AND the
--     INSERT trigger blocks it even if the grant is restored;
--   * the completion function rejects missing/expired/revoked/consumed tokens,
--     foreign memberships and intent mismatches;
--   * conflicting prechecks raise and abort;
--   * the backfill is deterministic and rerunnable with stable counts;
--   * duplicate active jobs per (version, provider) are rejected;
--   * repeated callbacks are idempotent, changed evidence conflicts, and an
--     event id reused by another job returns a stable 409/23505;
--   * relation exactly-one-target and unique keys are enforced;
--   * PART A passes as nomi_migration without CREATEROLE/ADMIN OPTION, and
--     raises for a wrong membership instead of attempting a REVOKE;
--   * session creation rejects a foreign membership/product/model/variant and
--     the intent cannot be retargeted; completion re-validates the target;
--   * runtime INSERT/UPDATE/DELETE/TRUNCATE on supplier_attachment_scan_job is
--     denied by privilege, by E.5b for INSERT/DELETE and by E.5a for terminal
--     UPDATE; F.4 aborts if any grant, column grant or inherited/default-ACL
--     path restores it; F.5 catches a later grant-script replay;
--   * schema CREATE: a direct runtime grant, PUBLIC on public, or an extra
--     business schema makes F.4/F.5 raise; convergence plus revoke passes and
--     migration keeps CREATE (OWN-045);
--   * only nomi_scanner can claim; a verdict without the current nonce, with a
--     stale/consumed/invalidated proof or after the proof window fails 42501;
--     a runtime credential cannot execute claim/verdict or read the proof table;
--   * maintenance direct owner/version/scan-state DML is denied (no grant and
--     no trigger allowance); each repair function rejects a missing/expired/
--     revoked authorization window, revoked membership, a wrong ticket, a
--     stale expected state and an ineligible transition, and rolls back if the
--     audit insert fails;
--   * owner transfer without a business relation requires a valid two-person
--     exception approval; relation transfers reject an exception id.
--   * C.6 accepts product_image with product_id and rejects every other type
--     shape; E.10 rejects a relation whose target enterprise differs from the
--     asset owner for enterprise/factory/product targets (test #38-#40);
--   * upload_session CHECK/E.3a accept exactly the two documented purpose
--     shapes; applicant-owned application sessions require the applicant
--     account, enterprise sessions require a live writer membership (#41-#44,
--     #52);
--   * E.4 completes both purposes atomically (asset, version, canonical
--     pending, attachment projection, job, consumption); an application
--     submitted between create and consume fails closed with no rows (#42-#45,
--     #50); exact replay returns the same ids (#46-#47);
--   * E.4b/0019 allow only NULL -> same-application revision and reject clear,
--     rebind and cross-application binding (#49); stage-3 grants deny runtime
--     attachment INSERT/DELETE and every UPDATE column except revision_id
--     (#48);
--   * after cutover the product detail image exists without any attachment row
--     (#51);
--   * the completion function accepts only the raw client token: presenting the
--     stored token_hash (which runtime can SELECT) does not match, so reading
--     the table cannot consume another account's session (#53-#55);
--   * exact replay after success returns the same asset/version/job/attachment
--     ids, including a non-NULL scan_job_id from consumed_scan_job_id (#56),
--     and concurrent completions create at most one row set (#58);
--   * the raw token does not appear in database logs under the deployment's
--     log configuration (#59);
--   * F.5a fails closed when runtime is granted upload_session DELETE,
--     TRUNCATE, table UPDATE or a non-revoked_at column UPDATE, and passes
--     again after the grant script restores the allowlist (#60);
--   * F.4b covers column SELECT/INSERT/UPDATE/REFERENCES, PUBLIC table ACLs
--     and PUBLIC column ACLs, not only table-level grants (#36 extended);
--   * membership revocation/downgrade and enterprise suspension committed
--     before completion are visible to the locked re-read and reject the call
--     with no rows created (#61-#62, #69);
--   * completion and revocation serialize on the membership row: if
--     completion holds the share lock, a concurrent revocation UPDATE blocks
--     until completion commits; if revocation commits first, completion is
--     rejected (#63-#64); E.3a creation participates in the same policy (#70);
--   * a consumed session is not a revocation-proof capability: membership
--     revocation/downgrade after success rejects exact replay, and revoking
--     the session after success rejects exact replay too (#65-#66);
--   * session revoked or expired before completion is rejected; replay after
--     expiry is rejected (#67);
--   * two concurrent completions of the same session produce at most one row
--     set and both callers observe the same ids (second waits on FOR UPDATE and
--     then replays) (#68);
--   * application-bound sessions, applicant- and enterprise-owned, re-run the
--     application gate (FOR SHARE, editable status, applicant/enterprise
--     binding) before replay; submitting the application ends the replay window
--     (#81-#83); product-image replay is unchanged (#84);
--   * runtime has no direct INSERT/UPDATE/DELETE or column write on
--     enterprise_membership / enterprise_membership_event after F.1b, and the
--     controlled E.11 functions still perform invite/accept/decline/revoke/
--     update with tenant, actor, self-change and last-owner checks (#71-#78);
--   * completion/creation share locks and a controlled membership writer
--     serialize in the canonical order without deadlock (#79);
--   * re-running the old PR #6 grant script re-opens runtime DML and F.5b
--     fails closed; the updated script passes and does not flow back (#80).
--
-- Submitter-reported evidence (NOT independent review): the OWN-029 report
-- records a PostgreSQL 16 run that applied this DDL as nomi_migration on the
-- 0024 baseline (rc=0) and exercised the F.4b/F.5b completeness matrix
-- (#85-#91). That evidence was produced by the implementer (Claude) and has
-- not been independently reproduced by ChatGPT or another reviewer. The PR #6
-- database-schema and Compose workflows validate their fixture drift and ACL
-- gates; this design DDL itself has no execution or CI evidence. After the
-- rebase push those workflows also ran on this branch and passed, but they
-- still do not execute the design DDL.
--
-- OWN-045 adds the schema CREATE gate to F.4/F.5; it is DESIGN ONLY and NOT
-- RUN. The paired PR #6 OWN-044 fix converges public and fails closed on
-- effective runtime CREATE for non-system schemas. Until that fix is reviewed,
-- the schema matrix above is unverified and must not be reported as passed.

-- ===========================================================================
-- Backfill preview (design-only; NOT executed by this migration)
--
-- PART D (D.1–D.3 in stage 1, D.1a in stage 3) writes directly and has no
-- dry-run switch. The read-only preflight is specified in §11.28 of the design
-- document and implemented in
-- docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql.
-- It reports owner/version-metadata/scan-state candidate, updatable, conflict,
-- blocker and D.3 mapping-class counts, and writes nothing (REPEATABLE READ
-- READ ONLY, ROLLBACK). The migration must never call it. Tests 99/100/102
-- use it as a preflight snapshot; its owner predicate is shared by D.1 and the
-- stage-3 D.1a re-run, so all three must stay identical and change in the same
-- commit.
-- ===========================================================================
