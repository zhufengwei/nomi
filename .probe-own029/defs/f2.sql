CREATE OR REPLACE FUNCTION public.nomi_revoke_membership_invitation(p_membership_id uuid, p_enterprise_id uuid, p_actor_account_id uuid)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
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
$function$
;
