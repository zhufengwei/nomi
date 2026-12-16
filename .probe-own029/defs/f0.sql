CREATE OR REPLACE FUNCTION public.nomi_invite_enterprise_member(p_enterprise_id uuid, p_actor_account_id uuid, p_invitee_account_id uuid, p_role character varying)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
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
$function$
;
