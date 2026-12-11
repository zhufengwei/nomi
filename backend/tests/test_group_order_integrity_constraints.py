import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

import db_guard
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _seed_group_scope(connection) -> dict[str, UUID]:
    suffix = uuid4().hex
    enterprise_id = connection.execute(
        text(
            """
            INSERT INTO enterprise (legal_name, country_code)
            VALUES (:name, 'CN') RETURNING id
            """
        ),
        {"name": f"Group Order Owner {suffix}"},
    ).scalar_one()
    buyer_a = connection.execute(
        text(
            """
            INSERT INTO enterprise (legal_name, country_code)
            VALUES (:name, 'CN') RETURNING id
            """
        ),
        {"name": f"Group Order Buyer A {suffix}"},
    ).scalar_one()
    buyer_b = connection.execute(
        text(
            """
            INSERT INTO enterprise (legal_name, country_code)
            VALUES (:name, 'CN') RETURNING id
            """
        ),
        {"name": f"Group Order Buyer B {suffix}"},
    ).scalar_one()
    factory_id = connection.execute(
        text(
            """
            INSERT INTO factory_profile (profile_name)
            VALUES (:name) RETURNING id
            """
        ),
        {"name": f"Group Order Factory {suffix}"},
    ).scalar_one()
    relation_id = connection.execute(
        text(
            """
            INSERT INTO enterprise_factory_relation
                (enterprise_id, factory_profile_id, relation_type)
            VALUES (:enterprise_id, :factory_id, 'owner') RETURNING id
            """
        ),
        {"enterprise_id": enterprise_id, "factory_id": factory_id},
    ).scalar_one()
    product_id = connection.execute(
        text(
            """
            INSERT INTO product (enterprise_id, product_name)
            VALUES (:enterprise_id, :name) RETURNING id
            """
        ),
        {"enterprise_id": enterprise_id, "name": f"Group Order Product {suffix}"},
    ).scalar_one()
    product_relation_id = connection.execute(
        text(
            """
            INSERT INTO product_factory_relation
                (product_id, factory_profile_id, production_relation_type,
                 enterprise_id, enterprise_factory_relation_id)
            VALUES (:product_id, :factory_id, 'self_manufactured',
                    :enterprise_id, :relation_id)
            RETURNING id
            """
        ),
        {
            "product_id": product_id,
            "factory_id": factory_id,
            "enterprise_id": enterprise_id,
            "relation_id": relation_id,
        },
    ).scalar_one()
    account_id = connection.execute(
        text(
            """
            INSERT INTO user_account (identity_provider, subject_id)
            VALUES ('test', :subject_id) RETURNING id
            """
        ),
        {"subject_id": f"group-order-{suffix}"},
    ).scalar_one()

    def create_group(title: str) -> UUID:
        return connection.execute(
            text(
                """
                INSERT INTO group_production
                    (enterprise_id, factory_profile_id, product_id,
                     product_factory_relation_id, title, product_name_snapshot,
                     target_quantity, minimum_quantity, quantity_unit,
                     created_by_account_id)
                VALUES
                    (:enterprise_id, :factory_id, :product_id,
                     :product_relation_id, :title, 'Group Order Product',
                     100, 10, 'pieces', :account_id)
                RETURNING id
                """
            ),
            {
                "enterprise_id": enterprise_id,
                "factory_id": factory_id,
                "product_id": product_id,
                "product_relation_id": product_relation_id,
                "title": title,
                "account_id": account_id,
            },
        ).scalar_one()

    return {
        "enterprise_id": enterprise_id,
        "buyer_a": buyer_a,
        "buyer_b": buyer_b,
        "account_id": account_id,
        "group_a": create_group(f"Group Order A {suffix}"),
        "group_b": create_group(f"Group Order B {suffix}"),
    }


def _participant(connection, *, group_id, buyer_id, account_id) -> UUID:
    return connection.execute(
        text(
            """
            INSERT INTO group_production_participant
                (group_production_id, buyer_enterprise_id, requested_quantity,
                 quantity_unit, created_by_account_id)
            VALUES (:group_id, :buyer_id, 10, 'pieces', :account_id)
            RETURNING id
            """
        ),
        {"group_id": group_id, "buyer_id": buyer_id, "account_id": account_id},
    ).scalar_one()


def _order(connection, *, group_id, participant_id, buyer_id) -> UUID:
    return connection.execute(
        text(
            """
            INSERT INTO group_production_order
                (group_production_id, participant_id, buyer_enterprise_id,
                 order_quantity, quantity_unit)
            VALUES (:group_id, :participant_id, :buyer_id, 10, 'pieces')
            RETURNING id
            """
        ),
        {
            "group_id": group_id,
            "participant_id": participant_id,
            "buyer_id": buyer_id,
        },
    ).scalar_one()


def test_group_order_identity_constraints_reject_mismatches() -> None:
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            scope = _seed_group_scope(connection)
            participant_a = _participant(
                connection,
                group_id=scope["group_a"],
                buyer_id=scope["buyer_a"],
                account_id=scope["account_id"],
            )
            participant_b = _participant(
                connection,
                group_id=scope["group_b"],
                buyer_id=scope["buyer_a"],
                account_id=scope["account_id"],
            )

            _order(
                connection,
                group_id=scope["group_a"],
                participant_id=participant_a,
                buyer_id=scope["buyer_a"],
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                _order(
                    connection,
                    group_id=scope["group_a"],
                    participant_id=participant_b,
                    buyer_id=scope["buyer_a"],
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                _order(
                    connection,
                    group_id=scope["group_a"],
                    participant_id=participant_a,
                    buyer_id=scope["buyer_b"],
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                _order(
                    connection,
                    group_id=scope["group_b"],
                    participant_id=participant_a,
                    buyer_id=scope["buyer_b"],
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                _order(
                    connection,
                    group_id=scope["group_a"],
                    participant_id=participant_a,
                    buyer_id=scope["buyer_a"],
                )
        finally:
            transaction.rollback()


def test_group_order_migration_fails_closed_on_legacy_mismatch(admin_database_url) -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(admin_database_url, isolation_level="AUTOCOMMIT")
    database_name = f"nomi_group_order_{uuid4().hex}"
    temporary_url = url.set(database=database_name)
    backend_root = Path(__file__).resolve().parents[1]
    temporary_engine_url = db_guard.authorize_subprocess_database_url(temporary_url)

    try:
        with admin_engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{database_name}"'))

        environment = {
            **os.environ,
            "DATABASE_URL": temporary_url.render_as_string(hide_password=False),
        }
        baseline = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "upgrade",
                "0021_product_image_asset",
            ],
            cwd=backend_root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        assert baseline.returncode == 0, baseline.stderr

        temporary_engine = create_engine(temporary_engine_url)
        with temporary_engine.begin() as connection:
            scope = _seed_group_scope(connection)
            participant_a = _participant(
                connection,
                group_id=scope["group_a"],
                buyer_id=scope["buyer_a"],
                account_id=scope["account_id"],
            )
            participant_b = _participant(
                connection,
                group_id=scope["group_b"],
                buyer_id=scope["buyer_a"],
                account_id=scope["account_id"],
            )
            group_conflict_id = _order(
                connection,
                group_id=scope["group_a"],
                participant_id=participant_b,
                buyer_id=scope["buyer_a"],
            )
            buyer_conflict_id = _order(
                connection,
                group_id=scope["group_a"],
                participant_id=participant_a,
                buyer_id=scope["buyer_b"],
            )
        temporary_engine.dispose()

        upgrade = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=backend_root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        output = upgrade.stdout + upgrade.stderr
        assert upgrade.returncode != 0
        assert "2 order(s) have participant/group/buyer mismatches" in output
        assert str(group_conflict_id) in output
        assert str(buyer_conflict_id) in output
    finally:
        with admin_engine.connect() as connection:
            connection.execute(
                text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
            )
        admin_engine.dispose()
