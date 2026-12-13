"""Verify the factory asset maintenance downgrade guard on a disposable database."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings


def test_factory_asset_downgrade_is_blocked_by_archived_rows() -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    database_name = f"nomi_factory_asset_guard_{uuid4().hex}"
    temporary_url = url.set(database=database_name)
    backend_root = Path(__file__).resolve().parents[1]
    environment = {
        **os.environ,
        "DATABASE_URL": temporary_url.render_as_string(hide_password=False),
    }

    def run_alembic(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "alembic", *arguments],
            cwd=backend_root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    try:
        with admin_engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{database_name}"'))

        upgraded = run_alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr

        # With no archived rows the migration is reversible.
        empty_downgrade = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert empty_downgrade.returncode == 0, empty_downgrade.stderr

        upgraded_again = run_alembic("upgrade", "head")
        assert upgraded_again.returncode == 0, upgraded_again.stderr

        heads = run_alembic("heads")
        assert heads.returncode == 0, heads.stderr
        expected_head = next(
            line.split()[0]
            for line in heads.stdout.splitlines()
            if "(head)" in line
        )

        temporary_engine = create_engine(temporary_url)
        try:
            with temporary_engine.begin() as connection:
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Asset Guard Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_equipment_profile
                            (factory_profile_id, equipment_category, equipment_name,
                             quantity, record_status, archived_at)
                        VALUES
                            (:factory_id, 'CNC machining', 'Retired Lathe',
                             1, 'archived', now())
                        """
                    ),
                    {"factory_id": factory_id},
                )
        finally:
            temporary_engine.dispose()

        blocked = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert blocked.returncode != 0
        output = (blocked.stdout + blocked.stderr).lower()
        assert "cannot downgrade while archived factory assets exist" in output

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                version = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                record_status_column = connection.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'factory_equipment_profile' "
                        "AND column_name = 'record_status'"
                    )
                ).scalar_one()
        finally:
            verification_engine.dispose()

        assert version == expected_head
        assert record_status_column == 1
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()


def test_factory_capacity_downgrade_is_blocked_by_archived_rows() -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    database_name = f"nomi_factory_capacity_guard_{uuid4().hex}"
    temporary_url = url.set(database=database_name)
    backend_root = Path(__file__).resolve().parents[1]
    environment = {
        **os.environ,
        "DATABASE_URL": temporary_url.render_as_string(hide_password=False),
    }

    def run_alembic(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "alembic", *arguments],
            cwd=backend_root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    try:
        with admin_engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{database_name}"'))

        upgraded = run_alembic("upgrade", "head")
        assert upgraded.returncode == 0, upgraded.stderr

        # With no archived rows the migration is reversible.
        empty_downgrade = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert empty_downgrade.returncode == 0, empty_downgrade.stderr

        upgraded_again = run_alembic("upgrade", "head")
        assert upgraded_again.returncode == 0, upgraded_again.stderr

        heads = run_alembic("heads")
        assert heads.returncode == 0, heads.stderr
        expected_head = next(
            line.split()[0]
            for line in heads.stdout.splitlines()
            if "(head)" in line
        )

        temporary_engine = create_engine(temporary_url)
        try:
            with temporary_engine.begin() as connection:
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Capacity Guard Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_capacity_record
                            (factory_profile_id, capacity_type, quantity,
                             quantity_unit, period_type, statistic_date,
                             record_status, archived_at)
                        VALUES
                            (:factory_id, 'normal', 10, 'pieces', 'day',
                             CURRENT_DATE, 'archived', now())
                        """
                    ),
                    {"factory_id": factory_id},
                )
        finally:
            temporary_engine.dispose()

        blocked = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert blocked.returncode != 0
        output = (blocked.stdout + blocked.stderr).lower()
        assert "cannot downgrade while archived factory assets exist" in output
        assert "0 equipment row(s), 1 capacity row(s)" in output

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                version = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                capacity_status = connection.execute(
                    text(
                        "SELECT record_status FROM factory_capacity_record "
                        "WHERE factory_profile_id = :factory_id"
                    ),
                    {"factory_id": factory_id},
                ).scalar_one()
        finally:
            verification_engine.dispose()

        assert version == expected_head
        assert capacity_status == "archived"
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()
