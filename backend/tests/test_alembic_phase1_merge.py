"""Verify the Phase 1 merge revision yields one Alembic head end to end."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings


def test_alembic_reports_exactly_one_head() -> None:
    settings = get_settings()
    backend_root = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "DATABASE_URL": settings.database_url}

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=backend_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    heads = [line for line in result.stdout.splitlines() if "(head)" in line]
    assert len(heads) == 1, result.stdout
    # The two 0026 branches must be joined; later revisions may sit on top of
    # the merge revision, but neither 0026 may still be a head by itself.
    assert "0026_factory_asset_maintenance" not in heads[0]
    assert "0026_phase1_product_persistence" not in heads[0]


def test_merged_heads_upgrade_and_guarded_downgrade() -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    database_name = f"nomi_phase1_merge_{uuid4().hex}"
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

        heads = run_alembic("heads")
        assert heads.returncode == 0, heads.stderr
        expected_head = next(
            line.split()[0]
            for line in heads.stdout.splitlines()
            if "(head)" in line
        )

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                version = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                product_tables = connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM information_schema.tables
                        WHERE table_schema = 'public'
                          AND table_name IN (
                              'product_attribute_definition',
                              'product_category_attribute',
                              'product_attribute_option',
                              'product_attribute_value',
                              'product_material'
                          )
                        """
                    )
                ).scalar_one()
                archive_columns = connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND (table_name, column_name) IN (
                              ('factory_equipment_profile', 'record_status'),
                              ('factory_capacity_record', 'record_status'),
                              ('factory_capacity_record', 'updated_at')
                          )
                        """
                    )
                ).scalar_one()
            with verification_engine.begin() as connection:
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Merge Guard Factory')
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
            verification_engine.dispose()

        assert version == expected_head
        assert product_tables == 5
        assert archive_columns == 3

        blocked = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert blocked.returncode != 0
        assert (
            "cannot downgrade while archived factory assets exist"
            in (blocked.stdout + blocked.stderr).lower()
        )

        cleanup_engine = create_engine(temporary_url)
        try:
            with cleanup_engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM factory_equipment_profile")
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE profile_name = 'Merge Guard Factory'")
                )
        finally:
            cleanup_engine.dispose()

        downgraded = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert downgraded.returncode == 0, downgraded.stdout + downgraded.stderr

        final_engine = create_engine(temporary_url)
        try:
            with final_engine.connect() as connection:
                final_version_rows = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalars().all()
                remaining_tables = connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM information_schema.tables
                        WHERE table_schema = 'public'
                          AND table_name IN (
                              'product_attribute_definition',
                              'product_category_attribute',
                              'product_attribute_option',
                              'product_attribute_value',
                              'product_material'
                          )
                        """
                    )
                ).scalar_one()
                remaining_columns = connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND (table_name, column_name) IN (
                              ('factory_equipment_profile', 'record_status'),
                              ('factory_capacity_record', 'record_status'),
                              ('factory_capacity_record', 'updated_at')
                          )
                        """
                    )
                ).scalar_one()
        finally:
            final_engine.dispose()

        # The independent 0014_platform_admin_console branch (PR #48) stays
        # stamped when downgrading only the workbench chain to 0025; the
        # workbench branch itself must land exactly on 0025.
        assert set(final_version_rows) == {
            "0025_nomi_product_taxonomy_v1",
            "0014_platform_admin_console",
        }
        assert remaining_tables == 0
        assert remaining_columns == 0
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()
