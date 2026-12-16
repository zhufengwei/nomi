from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _scalar(connection, sql: str, params: dict):
    return connection.execute(text(sql), params).scalar_one()


def test_factory_asset_constraints_reject_cross_factory_links() -> None:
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
                {"name": f"Factory Asset {suffix}"},
            )
            factory_a = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Factory Asset A {suffix}"},
            )
            factory_b = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Factory Asset B {suffix}"},
            )
            facility_a = _scalar(
                connection,
                """
                INSERT INTO facility (country_code, city, address_line)
                VALUES ('CN', 'Ningbo', :address) RETURNING id
                """,
                {"address": f"Facility A {suffix}"},
            )
            facility_b = _scalar(
                connection,
                """
                INSERT INTO facility (country_code, city, address_line)
                VALUES ('CN', 'Ningbo', :address) RETURNING id
                """,
                {"address": f"Facility B {suffix}"},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO factory_profile_facility
                        (factory_profile_id, facility_id, relation_type)
                    VALUES
                        (:factory_a, :facility_a, 'production_site'),
                        (:factory_b, :facility_b, 'production_site')
                    """
                ),
                {
                    "factory_a": factory_a,
                    "facility_a": facility_a,
                    "factory_b": factory_b,
                    "facility_b": facility_b,
                },
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile_facility
                            (factory_profile_id, facility_id, relation_type)
                        VALUES (:factory_a, :facility_a, 'other')
                        """
                    ),
                    {"factory_a": factory_a, "facility_a": facility_a},
                )

            equipment_a = _scalar(
                connection,
                """
                INSERT INTO factory_equipment_profile
                    (factory_profile_id, facility_id, equipment_category,
                     equipment_name, quantity)
                VALUES (:factory_id, :facility_id, 'assembly', 'Line A', 1)
                RETURNING id
                """,
                {"factory_id": factory_a, "facility_id": facility_a},
            )
            equipment_b = _scalar(
                connection,
                """
                INSERT INTO factory_equipment_profile
                    (factory_profile_id, facility_id, equipment_category,
                     equipment_name, quantity)
                VALUES (:factory_id, :facility_id, 'assembly', 'Line B', 1)
                RETURNING id
                """,
                {"factory_id": factory_b, "facility_id": facility_b},
            )
            process_category = _scalar(
                connection,
                """
                INSERT INTO gnb_process_category (process_code, process_name)
                VALUES (:code, 'Assembly') RETURNING id
                """,
                {"code": f"ASSET-{suffix}"},
            )
            capability = _scalar(
                connection,
                """
                INSERT INTO factory_process_capability
                    (factory_profile_id, process_category_id, capability_status,
                     execution_mode)
                VALUES (:factory_id, :category_id, 'in_use', 'self_performed')
                RETURNING id
                """,
                {"factory_id": factory_a, "category_id": process_category},
            )
            line_a = _scalar(
                connection,
                """
                INSERT INTO factory_production_line
                    (factory_profile_id, facility_id, line_name)
                VALUES (:factory_id, :facility_id, 'Line A') RETURNING id
                """,
                {"factory_id": factory_a, "facility_id": facility_a},
            )
            line_b = _scalar(
                connection,
                """
                INSERT INTO factory_production_line
                    (factory_profile_id, facility_id, line_name)
                VALUES (:factory_id, :facility_id, 'Line B') RETURNING id
                """,
                {"factory_id": factory_b, "facility_id": facility_b},
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_equipment_profile
                            (factory_profile_id, facility_id, equipment_category,
                             equipment_name, quantity)
                        VALUES (:factory_id, :facility_id, 'assembly', 'Wrong site', 1)
                        """
                    ),
                    {"factory_id": factory_a, "facility_id": facility_b},
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_production_line
                            (factory_profile_id, facility_id, line_name)
                        VALUES (:factory_id, :facility_id, 'Wrong line site')
                        """
                    ),
                    {"factory_id": factory_a, "facility_id": facility_b},
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_process_equipment
                            (process_capability_id, equipment_profile_id,
                             factory_profile_id)
                        VALUES (:capability_id, :equipment_id, :factory_id)
                        """
                    ),
                    {
                        "capability_id": capability,
                        "equipment_id": equipment_b,
                        "factory_id": factory_a,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_capacity_record
                            (factory_profile_id, production_line_id,
                             capacity_type, quantity, quantity_unit,
                             period_type, statistic_date)
                        VALUES (:factory_id, :line_id, 'normal', 10, 'pieces',
                                'day', CURRENT_DATE)
                        """
                    ),
                    {"factory_id": factory_a, "line_id": line_b},
                )

            product = _scalar(
                connection,
                """
                INSERT INTO product (enterprise_id, product_name)
                VALUES (:enterprise_id, :name) RETURNING id
                """,
                {"enterprise_id": enterprise, "name": f"Factory Asset Product {suffix}"},
            )
            enterprise_relation = _scalar(
                connection,
                """
                INSERT INTO enterprise_factory_relation
                    (enterprise_id, factory_profile_id, relation_type)
                VALUES (:enterprise_id, :factory_id, 'owner') RETURNING id
                """,
                {"enterprise_id": enterprise, "factory_id": factory_a},
            )
            product_relation = _scalar(
                connection,
                """
                INSERT INTO product_factory_relation
                    (product_id, factory_profile_id, production_relation_type,
                     enterprise_id, enterprise_factory_relation_id)
                VALUES (:product_id, :factory_id, 'self_manufactured',
                        :enterprise_id, :enterprise_relation_id)
                RETURNING id
                """,
                {
                    "product_id": product,
                    "factory_id": factory_a,
                    "enterprise_id": enterprise,
                    "enterprise_relation_id": enterprise_relation,
                },
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_capacity_record
                            (factory_profile_id, production_line_id, product_id,
                             product_factory_relation_id, capacity_type, quantity,
                             quantity_unit, period_type, statistic_date)
                        VALUES (:factory_id, :line_id, :product_id,
                                :product_relation_id, 'normal', 10, 'pieces',
                                'day', CURRENT_DATE)
                        """
                    ),
                    {
                        "factory_id": factory_b,
                        "line_id": line_b,
                        "product_id": product,
                        "product_relation_id": product_relation,
                    },
                )

            connection.execute(
                text(
                    """
                    INSERT INTO factory_capacity_record
                        (factory_profile_id, production_line_id, product_id,
                         product_factory_relation_id, capacity_type, quantity,
                         quantity_unit, period_type, statistic_date)
                    VALUES (:factory_id, :line_id, :product_id,
                            :product_relation_id, 'normal', 10, 'pieces',
                            'day', CURRENT_DATE)
                    """
                ),
                {
                    "factory_id": factory_a,
                    "line_id": line_a,
                    "product_id": product,
                    "product_relation_id": product_relation,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO factory_process_equipment
                        (process_capability_id, equipment_profile_id,
                         factory_profile_id)
                    VALUES (:capability_id, :equipment_id, :factory_id)
                    """
                ),
                {
                    "capability_id": capability,
                    "equipment_id": equipment_a,
                    "factory_id": factory_a,
                },
            )
        finally:
            transaction.rollback()
