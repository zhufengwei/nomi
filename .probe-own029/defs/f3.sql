CREATE OR REPLACE FUNCTION public.nomi_update_enterprise_member(p_membership_id uuid, p_enterprise_id uuid, p_actor_account_id uuid, p_role character varying DEFAULT NULL::character varying, p_status character varying DEFAULT NULL::character varying)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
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
$function$
;
