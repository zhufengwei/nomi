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

    FOREACH protected_table IN ARRAY tables LOOP
        CONTINUE WHEN to_regclass('public.' || protected_table) IS NULL;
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
