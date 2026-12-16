CREATE OR REPLACE FUNCTION public.nomi_respond_membership_invitation(p_membership_id uuid, p_account_id uuid, p_accept boolean)
 RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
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
$function$
;
