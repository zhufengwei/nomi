-- Grant the minimum runtime privileges after schema creation.
--
-- Run as the database owner or migration role, after migrations:
--   psql -v ON_ERROR_STOP=1 -d "$POSTGRES_DB" -f backend/scripts/grant_runtime_role.sql
--
-- The runtime role satisfies every NOMI requirement:
--   NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
-- and is never the owner of a schema, table, sequence or function. Before the
-- first grant the script verifies those attributes (runtime and migration
-- LOGIN, maintenance NOLOGIN), rejects any role inherited by runtime, and
-- rejects any object owned by runtime (OWN-033).
--
-- Strategy (CLAUDE-PR6-RUNTIME-ACL-HARDENING-001):
--   * SELECT on every current table; reads are not the privilege boundary.
--   * INSERT/UPDATE/DELETE only on non-protected business tables, granted per
--     object in a loop. TRUNCATE is never granted.
--   * Protected tables get explicit minimum grants:
--       file_asset                       SELECT + UPDATE(visibility)
--       file_asset_version               SELECT
--       supplier_attachment_scan_job     SELECT; legacy INSERT/UPDATE only
--                                        before the upload-lifecycle schema
--       platform_audit_event             SELECT + INSERT (append-only)
--       file_asset_version_scan_state    SELECT
--       supplier_application_attachment  hardened schema only: SELECT +
--                                        UPDATE(revision_id); on the legacy
--                                        schema the current API still inserts
--                                        the projection, so full DML stays
--       enterprise_upload_session        SELECT + INSERT + UPDATE(revoked_at)
--       upload_session                   SELECT + INSERT + UPDATE(revoked_at)
--                                        (PR #8 revision 5 name; the former
--                                        design name stays protected too)
--       enterprise_membership            once the complete PR #8 E.11 writer
--                                        set exists: SELECT only; before that
--                                        the legacy API keeps INSERT/UPDATE/
--                                        DELETE
--       enterprise_membership_event      same switch: SELECT only once the
--                                        complete writer set exists, legacy
--                                        INSERT before
--       scan_job_dispatch_proof          none
--       maintenance_authorization        none
--       maintenance_exception_approval   none
--   * Sequences: USAGE, SELECT.
--
-- Re-running this script is safe: it revokes the protected surface first and
-- never restores protected DML. Once the upload-lifecycle schema exists
-- (file_asset_version_scan_state, enterprise_upload_session or upload_session),
-- runtime job INSERT/UPDATE is no longer granted; job creation/claim/verdict
-- go through the controlled SECURITY DEFINER functions instead.
--
-- upload_session is a bearer-capability table: the design grants runtime no
-- DELETE, no TRUNCATE and no UPDATE except revoked_at. This script enforces
-- exactly that allowlist and fails closed if any other effective privilege is
-- found after re-granting.

-- Fail-closed catalog precheck (OWN-033). Table ACLs cannot prove that the
-- runtime LOGIN is unprivileged: a persistent volume can carry a pre-existing
-- nomi_runtime / nomi_migration with SUPERUSER, CREATEROLE or BYPASSRLS, and
-- postgres-init-roles.sh converges those attributes only if it actually runs.
-- This block refuses to grant anything unless the converged state is in place.
-- It also rejects an inherited role (which would make every has_*_privilege
-- check below pass for the wrong reason) and any object owned by runtime.
DO $$
DECLARE
    v_role record;
    v_schema record;
BEGIN
    IF (SELECT count(*) FROM pg_roles
        WHERE rolname IN ('nomi_runtime', 'nomi_migration')) <> 2 THEN
        RAISE EXCEPTION 'nomi_runtime and nomi_migration must exist before granting';
    END IF;

    FOR v_role IN
        SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication,
               rolbypassrls, rolcanlogin
        FROM pg_roles
        WHERE rolname IN ('nomi_runtime', 'nomi_migration')
    LOOP
        IF v_role.rolsuper OR v_role.rolcreatedb OR v_role.rolcreaterole
           OR v_role.rolreplication OR v_role.rolbypassrls
           OR NOT v_role.rolcanlogin
        THEN
            RAISE EXCEPTION 'role % has unsafe attributes: %',
                v_role.rolname, v_role;
        END IF;
    END LOOP;

    SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication,
           rolbypassrls
    INTO v_role FROM pg_roles WHERE rolname = 'nomi_maintenance';
    IF FOUND AND (v_role.rolcanlogin OR v_role.rolsuper OR v_role.rolcreatedb
                  OR v_role.rolcreaterole OR v_role.rolreplication
                  OR v_role.rolbypassrls)
    THEN
        RAISE EXCEPTION 'nomi_maintenance must be NOLOGIN without admin/bypass attributes: %',
            v_role;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_roles r
        WHERE r.rolname <> 'nomi_runtime'
          AND pg_has_role('nomi_runtime', r.oid, 'MEMBER')
    ) THEN
        RAISE EXCEPTION 'nomi_runtime inherits another role';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner
        WHERE r.rolname = 'nomi_runtime')
       OR EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner
        WHERE r.rolname = 'nomi_runtime')
       OR EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner
        WHERE r.rolname = 'nomi_runtime')
       OR EXISTS (
        SELECT 1 FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba
        WHERE r.rolname = 'nomi_runtime')
    THEN
        RAISE EXCEPTION 'nomi_runtime owns a schema, relation, function or database';
    END IF;

    -- OWN-044: table ACLs are not the whole boundary. A persistent volume can
    -- carry CREATE on public to PUBLIC or a direct runtime grant on any
    -- business schema. Check the effective privilege (inheritance and PUBLIC
    -- included) on every non-system schema and fail closed; the bootstrap
    -- converges public, unknown schemas must be handled by the operator.
    FOR v_schema IN
        SELECT n.oid, n.nspname FROM pg_namespace n
        WHERE n.nspname <> 'information_schema'
          AND n.nspname NOT LIKE 'pg\_%'
    LOOP
        IF has_schema_privilege('nomi_runtime', v_schema.oid, 'CREATE') THEN
            RAISE EXCEPTION 'nomi_runtime has CREATE on schema %', v_schema.nspname;
        END IF;
    END LOOP;
END;
$$;

GRANT USAGE ON SCHEMA public TO nomi_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO nomi_runtime;
REVOKE TRUNCATE ON ALL TABLES IN SCHEMA public FROM nomi_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO nomi_runtime;

-- Single source of truth for the legacy -> hardened membership switch
-- (OWN-027/OWN-029). The switch must require the COMPLETE E.11 writer set;
-- checking only the invite function could revoke the legacy DML while accept,
-- decline, invitation-revoke or member-update are still missing or have a
-- drifted signature, breaking those paths after deployment. Every condition
-- below (protected-list skip, business-DML exclusion, explicit SELECT and the
-- self-check) calls this one predicate, so the branches cannot diverge.
CREATE OR REPLACE FUNCTION public.nomi_membership_writers_complete()
RETURNS boolean
LANGUAGE sql
STABLE
SET search_path = pg_catalog, public
AS $$
    SELECT to_regprocedure(
               'public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)'
           ) IS NOT NULL
       AND to_regprocedure(
               'public.nomi_respond_membership_invitation(uuid, uuid, boolean)'
           ) IS NOT NULL
       AND to_regprocedure(
               'public.nomi_revoke_membership_invitation(uuid, uuid, uuid)'
           ) IS NOT NULL
       AND to_regprocedure(
               'public.nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)'
           ) IS NOT NULL
$$;
REVOKE ALL ON FUNCTION public.nomi_membership_writers_complete() FROM PUBLIC;

-- Remove every legacy grant on the protected surface before re-granting.
-- REVOKE ALL ON TABLE removes table-level privileges only; a residual
-- column-level ACL (for example UPDATE(token_hash) left by an older draft)
-- survives unless it is revoked explicitly. The inner loop therefore revokes
-- each column privilege for every protected table before the minimum grants
-- below are applied; the later self-check enumerates the same columns and
-- aborts if anything remains.
DO $$
DECLARE
    protected_table text;
    protected_column text;
BEGIN
    FOREACH protected_table IN ARRAY ARRAY[
        'file_asset',
        'file_asset_version',
        'supplier_attachment_scan_job',
        'platform_audit_event',
        'file_asset_version_scan_state',
        'supplier_application_attachment',
        'enterprise_upload_session',
        'upload_session',
        'enterprise_membership',
        'enterprise_membership_event',
        'scan_job_dispatch_proof',
        'maintenance_authorization',
        'maintenance_exception_approval'
    ]
    LOOP
        -- In the legacy (pre upload-lifecycle) schema the current API still
        -- INSERTs the attachment projection and the callback UPDATEs it, so
        -- this table is not protected yet. Once the canonical state/session
        -- exists those writes move into controlled functions (PR #8 F.1a).
        IF protected_table = 'supplier_application_attachment'
           AND to_regclass('public.file_asset_version_scan_state') IS NULL
           AND to_regclass('public.enterprise_upload_session') IS NULL
           AND to_regclass('public.upload_session') IS NULL
        THEN
            CONTINUE;
        END IF;
        -- Enterprise membership becomes writer-function-only only once the
        -- COMPLETE E.11 writer set exists (see
        -- nomi_membership_writers_complete()). Until that release the API
        -- still INSERTs/UPDATEs enterprise_membership directly as
        -- nomi_runtime; revoking early (for example with only the invite
        -- function present) would break accept/decline/revoke/update. This is
        -- the same predicate used by the business-DML exclusion, the explicit
        -- SELECT grants and the self-check.
        IF protected_table IN ('enterprise_membership', 'enterprise_membership_event')
           AND NOT nomi_membership_writers_complete()
        THEN
            CONTINUE;
        END IF;
        IF to_regclass('public.' || protected_table) IS NOT NULL THEN
            EXECUTE format(
                'REVOKE ALL ON TABLE public.%I FROM nomi_runtime',
                protected_table);
            FOR protected_column IN
                SELECT c.column_name
                FROM information_schema.columns c
                WHERE c.table_schema = 'public'
                  AND c.table_name = protected_table
            LOOP
                EXECUTE format(
                    'REVOKE SELECT (%1$I), INSERT (%1$I), UPDATE (%1$I), '
                    'REFERENCES (%1$I) ON TABLE public.%2$I FROM nomi_runtime',
                    protected_column, protected_table);
            END LOOP;
        END IF;
    END LOOP;
END;
$$;

-- Per-object business DML. Protected tables are excluded by name.
DO $$
DECLARE
    business_table record;
BEGIN
    FOR business_table IN
        SELECT tablename
        FROM pg_tables
        WHERE schemaname = 'public'
          AND tablename <> ALL (ARRAY[
              'file_asset',
              'file_asset_version',
              'supplier_attachment_scan_job',
              'platform_audit_event',
              'file_asset_version_scan_state',
              'supplier_application_attachment',
              'enterprise_upload_session',
              'upload_session',
              'scan_job_dispatch_proof',
              'maintenance_authorization',
              'maintenance_exception_approval'
          ])
          -- Conditional membership exclusion: keep legacy direct DML while the
          -- controlled writers do not exist, stop it once they do. Adding the
          -- tables to the static list would break the current API before the
          -- PR #8 E.11 release.
          AND NOT (
              tablename IN ('enterprise_membership', 'enterprise_membership_event')
              AND nomi_membership_writers_complete()
          )
    LOOP
        EXECUTE format(
            'GRANT INSERT, UPDATE, DELETE ON TABLE public.%I TO nomi_runtime',
            business_table.tablename);
    END LOOP;
END;
$$;

-- Explicit minimum grants for protected tables that exist in this schema.
DO $$
BEGIN
    IF to_regclass('public.file_asset') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT ON TABLE public.file_asset TO nomi_runtime';
        EXECUTE 'GRANT UPDATE (visibility) ON TABLE public.file_asset TO nomi_runtime';
    END IF;

    IF to_regclass('public.file_asset_version') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT ON TABLE public.file_asset_version TO nomi_runtime';
    END IF;

    -- Legacy attachment projection. In the legacy schema the upload path
    -- INSERTs it and the callback UPDATEs it, so business DML stays. Once the
    -- upload-lifecycle schema exists, creation moves into
    -- nomi_complete_upload_session and scan columns into the verdict function;
    -- runtime keeps only SELECT and the one-way revision bind.
    IF to_regclass('public.supplier_application_attachment') IS NOT NULL THEN
        IF to_regclass('public.file_asset_version_scan_state') IS NOT NULL
           OR to_regclass('public.enterprise_upload_session') IS NOT NULL
           OR to_regclass('public.upload_session') IS NOT NULL
        THEN
            EXECUTE 'GRANT SELECT ON TABLE public.supplier_application_attachment TO nomi_runtime';
            EXECUTE 'GRANT UPDATE (revision_id) ON TABLE public.supplier_application_attachment TO nomi_runtime';
        ELSE
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.supplier_application_attachment TO nomi_runtime';
        END IF;
    END IF;

    IF to_regclass('public.platform_audit_event') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT, INSERT ON TABLE public.platform_audit_event TO nomi_runtime';
    END IF;

    IF to_regclass('public.supplier_attachment_scan_job') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT ON TABLE public.supplier_attachment_scan_job TO nomi_runtime';

        -- Legacy compatibility window: before the PR #8 upload-lifecycle
        -- schema, the current API still enqueues/claims/callbacks by writing
        -- the job row directly. DELETE and TRUNCATE remain denied.
        IF to_regclass('public.file_asset_version_scan_state') IS NULL
           AND to_regclass('public.enterprise_upload_session') IS NULL
           AND to_regclass('public.upload_session') IS NULL
        THEN
            EXECUTE 'GRANT INSERT, UPDATE ON TABLE public.supplier_attachment_scan_job TO nomi_runtime';
        END IF;
    END IF;

    IF to_regclass('public.file_asset_version_scan_state') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT ON TABLE public.file_asset_version_scan_state TO nomi_runtime';
    END IF;

    IF to_regclass('public.enterprise_upload_session') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT, INSERT ON TABLE public.enterprise_upload_session TO nomi_runtime';
        EXECUTE 'GRANT UPDATE (revoked_at) ON TABLE public.enterprise_upload_session TO nomi_runtime';
    END IF;

    -- PR #8 revision 5 shared session table. SELECT and INSERT are required
    -- to create and inspect the session; UPDATE is limited to the one-way
    -- revocation column. DELETE, TRUNCATE and every other column UPDATE must
    -- stay denied; the self-check below enumerates every column so a residual
    -- or future column grant cannot pass unnoticed.
    IF to_regclass('public.upload_session') IS NOT NULL THEN
        EXECUTE 'GRANT SELECT, INSERT ON TABLE public.upload_session TO nomi_runtime';
        EXECUTE 'GRANT UPDATE (revoked_at) ON TABLE public.upload_session TO nomi_runtime';
    END IF;

    -- Controlled upload-lifecycle writers (migration 0031). Runtime executes
    -- these SECURITY DEFINER functions instead of writing protected tables
    -- directly. The internal helper nomi_insert_upload_objects must stay
    -- revoked from runtime.
    IF to_regprocedure('public.nomi_guard_upload_session()') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_guard_upload_session() FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_guard_upload_session() TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_guard_upload_session_target()') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_guard_upload_session_target() FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_guard_upload_session_target() TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_guard_upload_session_update()') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_guard_upload_session_update() FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_guard_upload_session_update() TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_complete_upload_session(text,uuid,text,text,bigint,text,text)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text) FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text) TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_complete_legacy_attachment_upload(text,uuid,uuid,text,text,text,bigint,text,text)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_complete_legacy_attachment_upload(text, uuid, uuid, text, text, text, bigint, text, text) FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_complete_legacy_attachment_upload(text, uuid, uuid, text, text, text, bigint, text, text) TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_apply_scan_verdict(text,uuid,uuid,uuid,text,text,text,text,bigint,text)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_apply_scan_verdict(text, uuid, uuid, uuid, text, text, text, text, bigint, text) FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_apply_scan_verdict(text, uuid, uuid, uuid, text, text, text, text, bigint, text) TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_enqueue_scan_job(uuid,uuid,text,text,integer)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_enqueue_scan_job(uuid, uuid, text, text, integer) FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_enqueue_scan_job(uuid, uuid, text, text, integer) TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_claim_scan_jobs(text,integer,integer,integer)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_claim_scan_jobs(text, integer, integer, integer) FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_claim_scan_jobs(text, integer, integer, integer) TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_release_scan_job_dispatch_failure(uuid,text,text,integer)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_release_scan_job_dispatch_failure(uuid, text, text, integer) FROM PUBLIC';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.nomi_release_scan_job_dispatch_failure(uuid, text, text, integer) TO nomi_runtime';
    END IF;
    IF to_regprocedure('public.nomi_insert_upload_objects(text,text,uuid,uuid,text,text,uuid,text,text,text,bigint,text,text)') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_insert_upload_objects(text, text, uuid, uuid, text, text, uuid, text, text, text, bigint, text, text) FROM PUBLIC';
        EXECUTE 'REVOKE ALL ON FUNCTION public.nomi_insert_upload_objects(text, text, uuid, uuid, text, text, uuid, text, text, text, bigint, text, text) FROM nomi_runtime';
    END IF;

    -- OWN-024 controlled membership writers (PR #8 E.11). Runtime keeps
    -- SELECT for role/membership checks; every write goes through the
    -- SECURITY DEFINER functions. Only applies once those functions exist.
    IF to_regclass('public.enterprise_membership') IS NOT NULL
       AND nomi_membership_writers_complete()
    THEN
        EXECUTE 'GRANT SELECT ON TABLE public.enterprise_membership TO nomi_runtime';
    END IF;
    IF to_regclass('public.enterprise_membership_event') IS NOT NULL
       AND nomi_membership_writers_complete()
    THEN
        EXECUTE 'GRANT SELECT ON TABLE public.enterprise_membership_event TO nomi_runtime';
    END IF;
END;
$$;

-- Fail the script if the protected surface was re-opened. In the legacy window
-- the job INSERT/UPDATE grants are expected; everything else is not.
DO $$
DECLARE
    hardened boolean := to_regclass('public.file_asset_version_scan_state') IS NOT NULL
                         OR to_regclass('public.enterprise_upload_session') IS NOT NULL
                         OR to_regclass('public.upload_session') IS NOT NULL;
    bad_column text;
BEGIN
    IF to_regclass('public.file_asset') IS NOT NULL THEN
        IF has_table_privilege('nomi_runtime', 'file_asset', 'INSERT')
           OR has_table_privilege('nomi_runtime', 'file_asset', 'DELETE')
           OR has_table_privilege('nomi_runtime', 'file_asset', 'TRUNCATE')
        THEN
            RAISE EXCEPTION 'runtime has protected file_asset DML';
        END IF;
        SELECT c.column_name INTO bad_column
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
          AND c.table_name = 'file_asset'
          AND c.column_name <> 'visibility'
          AND has_column_privilege('nomi_runtime', 'file_asset', c.column_name, 'UPDATE')
        LIMIT 1;
        IF bad_column IS NOT NULL THEN
            RAISE EXCEPTION 'runtime can UPDATE file_asset.%', bad_column;
        END IF;
        IF NOT has_column_privilege('nomi_runtime', 'file_asset', 'visibility', 'UPDATE') THEN
            RAISE EXCEPTION 'runtime lost file_asset visibility UPDATE';
        END IF;
    END IF;

    IF to_regclass('public.file_asset_version') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'file_asset_version', 'INSERT')
            OR has_table_privilege('nomi_runtime', 'file_asset_version', 'UPDATE')
            OR has_table_privilege('nomi_runtime', 'file_asset_version', 'DELETE')
            OR has_table_privilege('nomi_runtime', 'file_asset_version', 'TRUNCATE'))
    THEN
        RAISE EXCEPTION 'runtime has file_asset_version DML';
    END IF;

    -- Hardened attachment projection: SELECT + UPDATE(revision_id) only. The
    -- legacy schema intentionally keeps business DML (the current API inserts
    -- and updates the projection directly); the check only applies once the
    -- controlled functions are the writers.
    IF hardened AND to_regclass('public.supplier_application_attachment') IS NOT NULL THEN
        IF NOT has_table_privilege(
               'nomi_runtime', 'supplier_application_attachment', 'SELECT')
           OR NOT has_column_privilege(
               'nomi_runtime', 'supplier_application_attachment', 'revision_id', 'UPDATE')
        THEN
            RAISE EXCEPTION 'runtime lost the attachment minimum grants';
        END IF;
        IF has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'INSERT')
           OR has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'UPDATE')
           OR has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'DELETE')
           OR has_table_privilege('nomi_runtime', 'supplier_application_attachment', 'TRUNCATE')
        THEN
            RAISE EXCEPTION 'runtime regained direct attachment creation/update privileges';
        END IF;
        SELECT c.column_name INTO bad_column
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
          AND c.table_name = 'supplier_application_attachment'
          AND c.column_name <> 'revision_id'
          AND has_column_privilege(
                  'nomi_runtime', 'supplier_application_attachment',
                  c.column_name, 'UPDATE')
        LIMIT 1;
        IF bad_column IS NOT NULL THEN
            RAISE EXCEPTION 'runtime can UPDATE supplier_application_attachment.%',
                bad_column;
        END IF;
    END IF;

    IF to_regclass('public.platform_audit_event') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'platform_audit_event', 'UPDATE')
            OR has_table_privilege('nomi_runtime', 'platform_audit_event', 'DELETE')
            OR has_table_privilege('nomi_runtime', 'platform_audit_event', 'TRUNCATE'))
    THEN
        RAISE EXCEPTION 'runtime can mutate the audit table';
    END IF;

    IF to_regclass('public.supplier_attachment_scan_job') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'DELETE')
            OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'TRUNCATE'))
    THEN
        RAISE EXCEPTION 'runtime can delete or truncate scan jobs';
    END IF;

    IF hardened
       AND to_regclass('public.supplier_attachment_scan_job') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'INSERT')
            OR has_table_privilege('nomi_runtime', 'supplier_attachment_scan_job', 'UPDATE'))
    THEN
        RAISE EXCEPTION 'hardened schema still grants runtime scan-job DML';
    END IF;

    IF to_regclass('public.file_asset_version_scan_state') IS NOT NULL
       AND NOT has_table_privilege('nomi_runtime', 'file_asset_version_scan_state', 'SELECT')
    THEN
        RAISE EXCEPTION 'runtime cannot read canonical scan state';
    END IF;

    IF to_regclass('public.scan_job_dispatch_proof') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'scan_job_dispatch_proof', 'SELECT')
            OR has_table_privilege('nomi_runtime', 'scan_job_dispatch_proof', 'INSERT')
            OR has_table_privilege('nomi_runtime', 'scan_job_dispatch_proof', 'UPDATE')
            OR has_table_privilege('nomi_runtime', 'scan_job_dispatch_proof', 'DELETE'))
    THEN
        RAISE EXCEPTION 'runtime can access dispatch proof rows';
    END IF;

    IF to_regclass('public.maintenance_authorization') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'maintenance_authorization', 'SELECT')
            OR has_table_privilege('nomi_runtime', 'maintenance_authorization', 'INSERT')
            OR has_table_privilege('nomi_runtime', 'maintenance_authorization', 'UPDATE')
            OR has_table_privilege('nomi_runtime', 'maintenance_authorization', 'DELETE'))
    THEN
        RAISE EXCEPTION 'runtime can access maintenance authorization rows';
    END IF;

    IF to_regclass('public.maintenance_exception_approval') IS NOT NULL
       AND (has_table_privilege('nomi_runtime', 'maintenance_exception_approval', 'SELECT')
            OR has_table_privilege('nomi_runtime', 'maintenance_exception_approval', 'INSERT')
            OR has_table_privilege('nomi_runtime', 'maintenance_exception_approval', 'UPDATE')
            OR has_table_privilege('nomi_runtime', 'maintenance_exception_approval', 'DELETE'))
    THEN
        RAISE EXCEPTION 'runtime can access exception approval rows';
    END IF;

    -- PR #8 revision 5 shared session table. has_table_privilege and
    -- has_column_privilege include privileges inherited through role
    -- membership and any direct or default-ACL grant, so this checks the
    -- effective surface, not just the statements issued above. The column loop
    -- enumerates every current column, so a residual column grant (for example
    -- a legacy UPDATE on token_hash or consumed_at) fails the script.
    IF to_regclass('public.upload_session') IS NOT NULL THEN
        IF NOT has_table_privilege('nomi_runtime', 'upload_session', 'SELECT')
           OR NOT has_table_privilege('nomi_runtime', 'upload_session', 'INSERT')
        THEN
            RAISE EXCEPTION 'runtime lost upload_session SELECT/INSERT';
        END IF;
        IF has_table_privilege('nomi_runtime', 'upload_session', 'UPDATE')
           OR has_table_privilege('nomi_runtime', 'upload_session', 'DELETE')
           OR has_table_privilege('nomi_runtime', 'upload_session', 'TRUNCATE')
        THEN
            RAISE EXCEPTION 'runtime has a forbidden upload_session table privilege';
        END IF;
        IF NOT has_column_privilege('nomi_runtime', 'upload_session', 'revoked_at', 'UPDATE') THEN
            RAISE EXCEPTION 'runtime lost upload_session UPDATE(revoked_at)';
        END IF;
        SELECT c.column_name INTO bad_column
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
          AND c.table_name = 'upload_session'
          AND c.column_name <> 'revoked_at'
          AND has_column_privilege(
                  'nomi_runtime', 'upload_session', c.column_name, 'UPDATE')
        LIMIT 1;
        IF bad_column IS NOT NULL THEN
            RAISE EXCEPTION 'runtime can UPDATE upload_session.%', bad_column;
        END IF;
    END IF;

    -- Controlled upload-lifecycle function boundary. When migration 0031 is
    -- applied, runtime must be able to execute the API-facing writers and must
    -- not execute the internal artifact helper directly.
    IF to_regprocedure('public.nomi_complete_upload_session(text,uuid,text,text,bigint,text,text)') IS NOT NULL THEN
        IF NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_complete_upload_session(text, uuid, text, text, bigint, text, text)',
               'EXECUTE')
           OR NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_complete_legacy_attachment_upload(text, uuid, uuid, text, text, text, bigint, text, text)',
               'EXECUTE')
           OR NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_apply_scan_verdict(text, uuid, uuid, uuid, text, text, text, text, bigint, text)',
               'EXECUTE')
           OR NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_enqueue_scan_job(uuid, uuid, text, text, integer)',
               'EXECUTE')
           OR NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_claim_scan_jobs(text, integer, integer, integer)',
               'EXECUTE')
           OR NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_release_scan_job_dispatch_failure(uuid, text, text, integer)',
               'EXECUTE')
        THEN
            RAISE EXCEPTION 'runtime lost the controlled upload/scan function EXECUTE grants';
        END IF;
        IF to_regprocedure('public.nomi_insert_upload_objects(text,text,uuid,uuid,text,text,uuid,text,text,text,bigint,text,text)') IS NOT NULL
           AND has_function_privilege(
               'nomi_runtime',
               'public.nomi_insert_upload_objects(text, text, uuid, uuid, text, text, uuid, text, text, text, bigint, text, text)',
               'EXECUTE')
        THEN
            RAISE EXCEPTION 'runtime can execute the internal upload artifact helper';
        END IF;
        IF to_regprocedure('public.nomi_guard_upload_session_target()') IS NOT NULL
           AND NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_guard_upload_session_target()',
               'EXECUTE')
        THEN
            RAISE EXCEPTION 'runtime lost the upload session target guard EXECUTE grant';
        END IF;
        IF to_regprocedure('public.nomi_guard_upload_session_update()') IS NOT NULL
           AND NOT has_function_privilege(
               'nomi_runtime',
               'public.nomi_guard_upload_session_update()',
               'EXECUTE')
        THEN
            RAISE EXCEPTION 'runtime lost the upload session update guard EXECUTE grant';
        END IF;
    END IF;

    -- OWN-024: once the controlled membership writers exist runtime must be
    -- read-only on the membership tables. This is the script-side counterpart
    -- of PR #8 F.5b; both must pass before the API starts. The legacy window
    -- (functions absent) intentionally keeps direct DML for the current API.
    IF nomi_membership_writers_complete()
    THEN
        IF to_regclass('public.enterprise_membership') IS NOT NULL THEN
            IF NOT has_table_privilege('nomi_runtime', 'enterprise_membership', 'SELECT')
            THEN
                RAISE EXCEPTION 'runtime lost enterprise_membership SELECT';
            END IF;
            IF has_table_privilege('nomi_runtime', 'enterprise_membership', 'INSERT')
               OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
               OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'DELETE')
               OR has_table_privilege('nomi_runtime', 'enterprise_membership', 'TRUNCATE')
               OR has_any_column_privilege('nomi_runtime', 'enterprise_membership', 'INSERT')
               OR has_any_column_privilege('nomi_runtime', 'enterprise_membership', 'UPDATE')
            THEN
                RAISE EXCEPTION 'runtime regained direct enterprise_membership DML';
            END IF;
        END IF;
        IF to_regclass('public.enterprise_membership_event') IS NOT NULL THEN
            IF has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
               OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'UPDATE')
               OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'DELETE')
               OR has_table_privilege('nomi_runtime', 'enterprise_membership_event', 'TRUNCATE')
               OR has_any_column_privilege('nomi_runtime', 'enterprise_membership_event', 'INSERT')
               OR has_any_column_privilege('nomi_runtime', 'enterprise_membership_event', 'UPDATE')
            THEN
                RAISE EXCEPTION 'runtime can forge enterprise_membership_event rows';
            END IF;
        END IF;
    END IF;

    -- Runtime must not inherit any other application role; an inherited grant
    -- would make every has_* check above pass for the wrong reason.
    IF EXISTS (
        SELECT 1
        FROM pg_roles r
        WHERE r.rolname IN ('nomi_migration', 'nomi_maintenance',
                            'nomi_scanner', 'nomi_operator')
          AND pg_has_role('nomi_runtime', r.rolname, 'MEMBER')
    ) THEN
        RAISE EXCEPTION 'nomi_runtime inherits another application role';
    END IF;
END;
$$;
