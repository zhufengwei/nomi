"""Verify the product persistence downgrade guard on a disposable PostgreSQL database."""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import db_guard
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings

PREVIOUS = "0025_nomi_product_taxonomy_v1"


def _seed_product_material(connection: Connection) -> None:
    enterprise_id = connection.execute(
        text(
            """
            INSERT INTO enterprise (legal_name, country_code)
            VALUES ('Product Guard Enterprise', 'CN')
            RETURNING id
            """
        )
    ).scalar_one()
    product_id = connection.execute(
        text(
            """
            INSERT INTO product (enterprise_id, product_name)
            VALUES (:enterprise_id, 'Product Guard Chair')
            RETURNING id
            """
        ),
        {"enterprise_id": enterprise_id},
    ).scalar_one()
    connection.execute(
        text(
            """
            INSERT INTO product_material (product_id, material_name, material_role)
            VALUES (:product_id, 'Guard oak', 'main')
            """
        ),
        {"product_id": product_id},
    )


def _seed_product_attribute_value(connection: Connection) -> None:
    enterprise_id = connection.execute(
        text(
            """
            INSERT INTO enterprise (legal_name, country_code)
            VALUES ('Attribute Guard Enterprise', 'CN')
            RETURNING id
            """
        )
    ).scalar_one()
    product_id = connection.execute(
        text(
            """
            INSERT INTO product (enterprise_id, product_name)
            VALUES (:enterprise_id, 'Attribute Guard Chair')
            RETURNING id
            """
        ),
        {"enterprise_id": enterprise_id},
    ).scalar_one()
    definition_id = connection.execute(
        text(
            """
            INSERT INTO product_attribute_definition
                (attribute_code, data_type, default_label)
            VALUES ('guard_finish', 'text', 'Guard Finish')
            RETURNING id
            """
        )
    ).scalar_one()
    connection.execute(
        text(
            """
            INSERT INTO product_attribute_value
                (product_id, attribute_definition_id, template_version, value_text)
            VALUES (:product_id, :definition_id, 1, 'matte')
            """
        ),
        {"product_id": product_id, "definition_id": definition_id},
    )


def _exercise_product_guard(
    admin_url,
    seed: Callable[[Connection], None],
    protected_table: str,
) -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    database_name = f"nomi_product_guard_{uuid4().hex}"
    temporary_url = db_guard.authorize_subprocess_database_url(url.set(database=database_name))
    backend_root = Path(__file__).resolve().parents[1]

    def run_alembic(*arguments: str) -> subprocess.CompletedProcess[str]:
        return db_guard.run_db_subprocess(
            [sys.executable, "-m", "alembic", *arguments],
            url=temporary_url,
            cwd=backend_root,
            capture_output=True,
            text=True,
            check=False,
        )

    try:
        with admin_engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{database_name}"'))

        upgraded = run_alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr

        heads = run_alembic("heads")
        assert heads.returncode == 0, heads.stderr
        expected_head = next(
            line.split()[0]
            for line in heads.stdout.splitlines()
            if "(head)" in line
        )

        # With no attribute or material rows the migration is reversible.
        empty_downgrade = run_alembic("downgrade", PREVIOUS)
        assert empty_downgrade.returncode == 0, empty_downgrade.stderr

        upgraded_again = run_alembic("upgrade", "head")
        assert upgraded_again.returncode == 0, upgraded_again.stderr

        temporary_engine = create_engine(temporary_url)
        try:
            with temporary_engine.begin() as connection:
                seed(connection)
        finally:
            temporary_engine.dispose()

        blocked = run_alembic("downgrade", PREVIOUS)
        assert blocked.returncode != 0
        output = (blocked.stdout + blocked.stderr).lower()
        assert f"{protected_table} contains rows" in output
        assert "reviewed forward repair migration" in output

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                version = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                protected_table_exists = connection.execute(
                    text("SELECT to_regclass(:table_name)"),
                    {"table_name": f"public.{protected_table}"},
                ).scalar_one()
                protected_rows = connection.execute(
                    text(f"SELECT count(*) FROM {protected_table}")
                ).scalar_one()
        finally:
            verification_engine.dispose()

        assert version == expected_head
        assert protected_table_exists is not None
        assert protected_rows == 1
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()


def test_product_material_rows_block_downgrade(admin_database_url) -> None:
    _exercise_product_guard(admin_database_url, _seed_product_material, "product_material")


def test_product_attribute_value_rows_block_downgrade(admin_database_url) -> None:
    _exercise_product_guard(
        admin_database_url, _seed_product_attribute_value, "product_attribute_value"
    )
