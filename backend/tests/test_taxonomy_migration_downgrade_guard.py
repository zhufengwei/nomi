"""Verify the taxonomy downgrade guard on a disposable PostgreSQL database."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings


def test_taxonomy_downgrade_is_allowed_only_without_declaration_data() -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    database_name = f"nomi_taxonomy_downgrade_{uuid4().hex}"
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

        empty_downgrade = run_alembic("downgrade", "0024_file_visibility_shared")
        assert empty_downgrade.returncode == 0, empty_downgrade.stderr

        upgraded_again = run_alembic("upgrade", "head")
        assert upgraded_again.returncode == 0, upgraded_again.stderr

        temporary_engine = create_engine(temporary_url)
        try:
            with temporary_engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Taxonomy Downgrade Guard', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                category_id = connection.execute(
                    text(
                        """
                        INSERT INTO gnb_product_category
                            (scheme_code, scheme_version, category_code, category_name)
                        VALUES ('NOMI', 'v1', 'GUARD', 'Guard Category')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Taxonomy Downgrade Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                relation_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type,
                             relation_status)
                        VALUES (:enterprise_id, :factory_id, 'owner', 'active')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_id, "factory_id": factory_id},
                ).scalar_one()
                capability_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_product_capability
                            (enterprise_id, category_id)
                        VALUES (:enterprise_id, :category_id)
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_id, "category_id": category_id},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_product_capability_factory
                            (capability_id, enterprise_id,
                             enterprise_factory_relation_id)
                        VALUES
                            (:capability_id, :enterprise_id, :relation_id)
                        """
                    ),
                    {
                        "capability_id": capability_id,
                        "enterprise_id": enterprise_id,
                        "relation_id": relation_id,
                    },
                )
        finally:
            temporary_engine.dispose()

        # Newer revisions must be able to step back onto the taxonomy head
        # before the guard under test runs. Both 0026 tables are empty here.
        cleared = run_alembic("downgrade", "0025_nomi_product_taxonomy_v1")
        assert cleared.returncode == 0, cleared.stdout + cleared.stderr

        blocked = run_alembic("downgrade", "0024_file_visibility_shared")
        assert blocked.returncode != 0
        output = (blocked.stdout + blocked.stderr).lower()
        assert "capability declarations contain" in output
        assert "downgrade would delete business data" in output

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                capability_table = connection.execute(
                    text("SELECT to_regclass('public.enterprise_product_capability')")
                ).scalar_one()
                link_table = connection.execute(
                    text(
                        "SELECT to_regclass('public.enterprise_product_capability_factory')"
                    )
                ).scalar_one()
                stored_capability = connection.execute(
                    text(
                        "SELECT status FROM enterprise_product_capability "
                        "WHERE id = :capability_id"
                    ),
                    {"capability_id": capability_id},
                ).scalar_one()
                stored_relation = connection.execute(
                    text(
                        "SELECT enterprise_factory_relation_id "
                        "FROM enterprise_product_capability_factory "
                        "WHERE capability_id = :capability_id"
                    ),
                    {"capability_id": capability_id},
                ).scalar_one()
                version_rows = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalars().all()
        finally:
            verification_engine.dispose()

        assert capability_table is not None
        assert link_table is not None
        assert stored_capability == "active"
        assert str(stored_relation) == str(relation_id)
        # The integrated graph keeps the independent PR #48 platform-admin
        # branch stamped alongside the workbench branch target revision.
        assert set(version_rows) == {
            "0025_nomi_product_taxonomy_v1",
            "0014_platform_admin_console",
        }
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()
