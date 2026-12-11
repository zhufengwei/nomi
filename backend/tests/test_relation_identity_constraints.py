from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def test_relation_identity_constraints_reject_cross_enterprise_mismatches() -> None:
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            suffix = uuid4().hex
            enterprise_a = connection.execute(
                text(
                    """
                    INSERT INTO enterprise (legal_name, country_code)
                    VALUES (:name, 'CN') RETURNING id
                    """
                ),
                {"name": f"Identity A {suffix}"},
            ).scalar_one()
            enterprise_b = connection.execute(
                text(
                    """
                    INSERT INTO enterprise (legal_name, country_code)
                    VALUES (:name, 'CN') RETURNING id
                    """
                ),
                {"name": f"Identity B {suffix}"},
            ).scalar_one()
            factory_id = connection.execute(
                text(
                    """
                    INSERT INTO factory_profile (profile_name)
                    VALUES (:name) RETURNING id
                    """
                ),
                {"name": f"Identity Factory {suffix}"},
            ).scalar_one()
            relation_a = connection.execute(
                text(
                    """
                    INSERT INTO enterprise_factory_relation
                        (enterprise_id, factory_profile_id, relation_type)
                    VALUES (:enterprise_id, :factory_id, 'owner') RETURNING id
                    """
                ),
                {"enterprise_id": enterprise_a, "factory_id": factory_id},
            ).scalar_one()
            relation_b = connection.execute(
                text(
                    """
                    INSERT INTO enterprise_factory_relation
                        (enterprise_id, factory_profile_id, relation_type)
                    VALUES (:enterprise_id, :factory_id, 'owner') RETURNING id
                    """
                ),
                {"enterprise_id": enterprise_b, "factory_id": factory_id},
            ).scalar_one()
            product_a = connection.execute(
                text(
                    """
                    INSERT INTO product (enterprise_id, product_name)
                    VALUES (:enterprise_id, :name) RETURNING id
                    """
                ),
                {"enterprise_id": enterprise_a, "name": f"Identity Product {suffix}"},
            ).scalar_one()

            product_relation_id = connection.execute(
                text(
                    """
                    INSERT INTO product_factory_relation
                        (product_id, factory_profile_id, production_relation_type,
                         enterprise_id, enterprise_factory_relation_id)
                    VALUES (:product_id, :factory_id, 'self_manufactured',
                            :enterprise_id, :enterprise_factory_relation_id)
                    RETURNING id
                    """
                ),
                {
                    "product_id": product_a,
                    "factory_id": factory_id,
                    "enterprise_id": enterprise_a,
                    "enterprise_factory_relation_id": relation_a,
                },
            ).scalar_one()

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                            INSERT INTO product_factory_relation
                                (product_id, factory_profile_id, production_relation_type,
                                 enterprise_id, enterprise_factory_relation_id)
                            VALUES (:product_id, :factory_id, 'self_manufactured',
                                    :enterprise_id, :enterprise_factory_relation_id)
                            """
                    ),
                    {
                        "product_id": product_a,
                        "factory_id": factory_id,
                        "enterprise_id": enterprise_b,
                        "enterprise_factory_relation_id": relation_b,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                            INSERT INTO product_factory_relation
                                (product_id, factory_profile_id, production_relation_type,
                                 enterprise_id, enterprise_factory_relation_id)
                            VALUES (:product_id, :factory_id, 'oem',
                                    :enterprise_id, :enterprise_factory_relation_id)
                            """
                    ),
                    {
                        "product_id": product_a,
                        "factory_id": factory_id,
                        "enterprise_id": enterprise_a,
                        "enterprise_factory_relation_id": relation_b,
                    },
                )

            account_id = connection.execute(
                text(
                    """
                    INSERT INTO user_account (identity_provider, subject_id)
                    VALUES ('test', :subject_id) RETURNING id
                    """
                ),
                {"subject_id": f"relation-identity-{suffix}"},
            ).scalar_one()

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                            INSERT INTO group_production
                                (enterprise_id, factory_profile_id, product_id,
                                 product_factory_relation_id, title,
                                 product_name_snapshot, target_quantity,
                                 minimum_quantity, quantity_unit, created_by_account_id)
                            VALUES
                                (:enterprise_id, :factory_id, :product_id,
                                 :product_relation_id, 'Mismatched group',
                                 'Identity Product', 10, 1, 'pieces', :account_id)
                            """
                    ),
                    {
                        "enterprise_id": enterprise_b,
                        "factory_id": factory_id,
                        "product_id": product_a,
                        "product_relation_id": product_relation_id,
                        "account_id": account_id,
                    },
                )

            connection.execute(
                text(
                    """
                    INSERT INTO group_production
                        (enterprise_id, factory_profile_id, product_id,
                         product_factory_relation_id, title,
                         product_name_snapshot, target_quantity,
                         minimum_quantity, quantity_unit, created_by_account_id)
                    VALUES
                        (:enterprise_id, :factory_id, :product_id,
                         :product_relation_id, 'Valid group',
                         'Identity Product', 10, 1, 'pieces', :account_id)
                    """
                ),
                {
                    "enterprise_id": enterprise_a,
                    "factory_id": factory_id,
                    "product_id": product_a,
                    "product_relation_id": product_relation_id,
                    "account_id": account_id,
                },
            )
        finally:
            transaction.rollback()
