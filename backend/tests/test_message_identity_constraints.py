from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _insert_enterprise(connection, name: str):
    return connection.execute(
        text(
            """
            INSERT INTO enterprise (legal_name, country_code)
            VALUES (:name, 'CN') RETURNING id
            """
        ),
        {"name": name},
    ).scalar_one()


def _insert_account(connection, suffix: str, label: str):
    return connection.execute(
        text(
            """
            INSERT INTO user_account (identity_provider, subject_id)
            VALUES ('test', :subject_id) RETURNING id
            """
        ),
        {"subject_id": f"message-identity-{label}-{suffix}"},
    ).scalar_one()


def _insert_membership(connection, account_id, enterprise_id):
    return connection.execute(
        text(
            """
            INSERT INTO enterprise_membership
                (user_account_id, enterprise_id, membership_role,
                 membership_status, joined_at)
            VALUES (:account_id, :enterprise_id, 'owner', 'active', now())
            RETURNING id
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    ).scalar_one()


def test_message_and_cooperation_identity_constraints() -> None:
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            suffix = uuid4().hex
            enterprise_a = _insert_enterprise(connection, f"Message A {suffix}")
            enterprise_b = _insert_enterprise(connection, f"Message B {suffix}")
            enterprise_c = _insert_enterprise(connection, f"Message C {suffix}")
            account_a = _insert_account(connection, suffix, "a")
            account_b = _insert_account(connection, suffix, "b")
            account_c = _insert_account(connection, suffix, "c")
            membership_a = _insert_membership(connection, account_a, enterprise_a)
            membership_b = _insert_membership(connection, account_b, enterprise_b)
            membership_c = _insert_membership(connection, account_c, enterprise_c)

            conversation_id = connection.execute(
                text(
                    """
                    INSERT INTO platform_conversation
                        (conversation_type, subject, initiator_account_id,
                         initiator_enterprise_id, initiator_membership_id,
                         recipient_enterprise_id)
                    VALUES
                        ('cooperation_request', 'Identity conversation',
                         :account_a, :enterprise_a, :membership_a, :enterprise_b)
                    RETURNING id
                    """
                ),
                {
                    "account_a": account_a,
                    "enterprise_a": enterprise_a,
                    "membership_a": membership_a,
                    "enterprise_b": enterprise_b,
                },
            ).scalar_one()
            participant_count = connection.execute(
                text(
                    """
                    SELECT count(*) FROM platform_conversation_participant
                    WHERE conversation_id = :conversation_id
                    """
                ),
                {"conversation_id": conversation_id},
            ).scalar_one()
            assert participant_count == 2

            connection.execute(
                text(
                    """
                    INSERT INTO platform_message
                        (conversation_id, sender_kind, sender_account_id,
                         sender_enterprise_id, sender_membership_id,
                         message_type, body)
                    VALUES
                        (:conversation_id, 'user', :account_a,
                         :enterprise_a, :membership_a, 'text', 'Valid message')
                    """
                ),
                {
                    "conversation_id": conversation_id,
                    "account_a": account_a,
                    "enterprise_a": enterprise_a,
                    "membership_a": membership_a,
                },
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO platform_message
                            (conversation_id, sender_kind, sender_account_id,
                             sender_enterprise_id, sender_membership_id,
                             message_type, body)
                        VALUES
                            (:conversation_id, 'user', :account_c,
                             :enterprise_c, :membership_c, 'text', 'Wrong party')
                        """
                    ),
                    {
                        "conversation_id": conversation_id,
                        "account_c": account_c,
                        "enterprise_c": enterprise_c,
                        "membership_c": membership_c,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO platform_message
                            (conversation_id, sender_kind, sender_account_id,
                             sender_enterprise_id, sender_membership_id,
                             message_type, body)
                        VALUES
                            (:conversation_id, 'user', :account_a,
                             :enterprise_a, :membership_b, 'text', 'Wrong membership')
                        """
                    ),
                    {
                        "conversation_id": conversation_id,
                        "account_a": account_a,
                        "enterprise_a": enterprise_a,
                        "membership_b": membership_b,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO platform_conversation_read_state
                            (conversation_id, account_id, enterprise_id,
                             membership_id, last_read_at)
                        VALUES
                            (:conversation_id, :account_c, :enterprise_c,
                             :membership_c, now())
                        """
                    ),
                    {
                        "conversation_id": conversation_id,
                        "account_c": account_c,
                        "enterprise_c": enterprise_c,
                        "membership_c": membership_c,
                    },
                )

            connection.execute(
                text(
                    """
                    INSERT INTO enterprise_cooperation_relationship
                        (initiator_enterprise_id, recipient_enterprise_id,
                         source_conversation_id, relationship_type,
                         accepted_by_account_id, accepted_by_membership_id)
                    VALUES
                        (:enterprise_a, :enterprise_b, :conversation_id,
                         'cooperation_request', :account_b, :membership_b)
                    """
                ),
                {
                    "enterprise_a": enterprise_a,
                    "enterprise_b": enterprise_b,
                    "conversation_id": conversation_id,
                    "account_b": account_b,
                    "membership_b": membership_b,
                },
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_cooperation_relationship
                            (initiator_enterprise_id, recipient_enterprise_id,
                             source_conversation_id, relationship_type,
                             accepted_by_account_id, accepted_by_membership_id)
                        VALUES
                            (:enterprise_a, :enterprise_b, :conversation_id,
                             'purchase_inquiry', :account_a, :membership_a)
                        """
                    ),
                    {
                        "enterprise_a": enterprise_a,
                        "enterprise_b": enterprise_b,
                        "conversation_id": conversation_id,
                        "account_a": account_a,
                        "membership_a": membership_a,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_cooperation_relationship
                            (initiator_enterprise_id, recipient_enterprise_id,
                             source_conversation_id, relationship_type,
                             accepted_by_account_id, accepted_by_membership_id)
                        VALUES
                            (:enterprise_a, :enterprise_c, :conversation_id,
                             'cooperation_request', :account_c, :membership_c)
                        """
                    ),
                    {
                        "enterprise_a": enterprise_a,
                        "enterprise_c": enterprise_c,
                        "conversation_id": conversation_id,
                        "account_c": account_c,
                        "membership_c": membership_c,
                    },
                )
        finally:
            transaction.rollback()
