from uuid import uuid4

import pytest
from runtime_role_helper import as_runtime_role, ensure_runtime_role
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _scalar(connection, sql: str, params: dict | None = None):
    return connection.execute(text(sql), params or {}).scalar_one()


def test_membership_lifecycle_constraints_and_events() -> None:
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            suffix = uuid4().hex
            enterprise = _scalar(
                connection,
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """,
                {"name": f"Membership Lifecycle {suffix}"},
            )
            owner_id = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"membership-owner-{suffix}"},
            )
            admin_id = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"membership-admin-{suffix}"},
            )
            outsider_id = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"membership-outsider-{suffix}"},
            )
            owner_membership = _scalar(
                connection,
                """
                INSERT INTO enterprise_membership
                    (user_account_id, enterprise_id, membership_role,
                     membership_status, joined_at)
                VALUES (:account_id, :enterprise_id, 'owner', 'active', now())
                RETURNING id
                """,
                {"account_id": owner_id, "enterprise_id": enterprise},
            )
            admin_membership = _scalar(
                connection,
                """
                INSERT INTO enterprise_membership
                    (user_account_id, enterprise_id, membership_role,
                     membership_status, joined_at)
                VALUES (:account_id, :enterprise_id, 'admin', 'active', now())
                RETURNING id
                """,
                {"account_id": admin_id, "enterprise_id": enterprise},
            )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES (:account_id, :enterprise_id, 'viewer', 'invited', now())
                        """
                    ),
                    {"account_id": outsider_id, "enterprise_id": enterprise},
                )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status)
                        VALUES (:account_id, :enterprise_id, 'viewer', 'invited')
                        """
                    ),
                    {"account_id": outsider_id, "enterprise_id": enterprise},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status)
                        VALUES (:account_id, :enterprise_id, 'viewer', 'invited')
                        """
                    ),
                    {"account_id": outsider_id, "enterprise_id": enterprise},
                )

            ensure_runtime_role(
                connection,
                "enterprise",
                "enterprise_membership",
                "enterprise_membership_event",
            )

            with as_runtime_role(connection):
                with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                    connection.execute(
                        text(
                            """
                            UPDATE enterprise_membership
                            SET membership_role = 'viewer'
                            WHERE id = :membership_id
                            """
                        ),
                        {"membership_id": owner_membership},
                    )
                    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

                with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                    connection.execute(
                        text(
                            """
                            DELETE FROM enterprise_membership
                            WHERE id = :membership_id
                            """
                        ),
                        {"membership_id": owner_membership},
                    )
                    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

            event_id = _scalar(
                connection,
                """
                INSERT INTO enterprise_membership_event
                    (enterprise_id, membership_id, target_account_id,
                     actor_account_id, action, old_role, new_role,
                     old_status, new_status)
                VALUES
                    (:enterprise_id, :membership_id, :target_account_id,
                     :actor_account_id, 'role_changed', 'admin', 'owner',
                     'active', 'active')
                RETURNING id
                """,
                {
                    "enterprise_id": enterprise,
                    "membership_id": admin_membership,
                    "target_account_id": admin_id,
                    "actor_account_id": owner_id,
                },
            )

            with as_runtime_role(connection):
                with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                    connection.execute(
                        text(
                            "UPDATE enterprise_membership_event "
                            "SET reason = 'rewrite' WHERE id = :id"
                        ),
                        {"id": event_id},
                    )

                with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                    connection.execute(
                        text("DELETE FROM enterprise_membership_event WHERE id = :id"),
                        {"id": event_id},
                    )

            connection.execute(
                text(
                    """
                    UPDATE enterprise_membership
                    SET membership_role = 'owner'
                    WHERE id = :membership_id
                    """
                ),
                {"membership_id": admin_membership},
            )
            connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

            connection.execute(
                text(
                    """
                    UPDATE enterprise_membership
                    SET membership_role = 'viewer'
                    WHERE id = :membership_id
                    """
                ),
                {"membership_id": owner_membership},
            )
            connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        finally:
            transaction.rollback()


def test_concurrent_owner_demotions_cannot_leave_zero_owners() -> None:
    import threading

    engine = _engine()
    suffix = uuid4().hex
    with engine.begin() as connection:
        enterprise = connection.execute(
            text(
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """
            ),
            {"name": f"Concurrent Owner {suffix}"},
        ).scalar_one()
    account_ids = []
    membership_ids = []
    with engine.begin() as connection:
        for index in range(2):
            account_id = connection.execute(
                text(
                    """
                    INSERT INTO user_account (identity_provider, subject_id)
                    VALUES ('test', :subject) RETURNING id
                    """
                ),
                {"subject": f"concurrent-owner-{index}-{suffix}"},
            ).scalar_one()
            account_ids.append(account_id)
            membership_ids.append(
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES (:account_id, :enterprise_id, 'owner', 'active', now())
                        RETURNING id
                        """
                    ),
                    {"account_id": account_id, "enterprise_id": enterprise},
                ).scalar_one()
            )

    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def demote(membership_id):
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_membership
                        SET membership_role = 'viewer'
                        WHERE id = :membership_id
                        """
                    ),
                    {"membership_id": membership_id},
                )
                barrier.wait(timeout=10)
                transaction.commit()
                outcomes.append("committed")
            except (IntegrityError, ProgrammingError):
                transaction.rollback()
                outcomes.append("rejected")

    threads = [threading.Thread(target=demote, args=(membership_id,)) for membership_id in membership_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    try:
        with engine.connect() as connection:
            owner_count = connection.execute(
                text(
                    """
                    SELECT count(*) FROM enterprise_membership
                    WHERE enterprise_id = :enterprise_id
                      AND membership_role = 'owner'
                      AND membership_status = 'active'
                    """
                ),
                {"enterprise_id": enterprise},
            ).scalar_one()
        assert sorted(outcomes) in (["committed", "rejected"], ["rejected", "rejected"])
        assert owner_count >= 1
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM enterprise_membership_event WHERE enterprise_id = :enterprise_id"),
                {"enterprise_id": enterprise},
            )
            connection.execute(
                text("DELETE FROM enterprise_membership WHERE enterprise_id = :enterprise_id"),
                {"enterprise_id": enterprise},
            )
            connection.execute(
                text("DELETE FROM enterprise WHERE id = :enterprise_id"),
                {"enterprise_id": enterprise},
            )
            for account_id in account_ids:
                connection.execute(
                    text("DELETE FROM user_account WHERE id = :account_id"),
                    {"account_id": account_id},
                )
        engine.dispose()
