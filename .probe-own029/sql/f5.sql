-- F.5 deployment re-check (REV6 P2-1, extended by REV7 OWN-017). Run this block
-- as a deployment gate after the migration AND after every execution of a
-- role/grant script (including grant_runtime_role.sql, which PR #6 67a7c51
-- hardened to an object allowlist). The compose order is migrate -> db-grants
-- (this script and F.5) -> api; a failure here aborts db-grants, so the API
-- never starts with re-opened privileges. Re-run after any grant/role change.
DO $$
DECLARE
    e11_signature text;
    e11_oid oid;
BEGIN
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
    IF to_regclass('public.upload_session') IS NOT NULL THEN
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
    IF to_regclass('public.enterprise_membership') IS NOT NULL THEN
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
    END IF;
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
