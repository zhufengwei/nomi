"""Verify the factory capability downgrade guard on a disposable database."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings


def test_factory_capability_downgrade_is_blocked_by_rows() -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    database_name = f"nomi_capability_guard_{uuid4().hex}"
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

        empty_downgrade = run_alembic("downgrade", "0027_nomi_phase1_merge_heads")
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
                        VALUES ('Capability Guard Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Capability Guard Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                relation_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:enterprise_id, :factory_id, 'owner')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_id, "factory_id": factory_id},
                ).scalar_one()
                account_id = connection.execute(
                    text(
                        """
                        INSERT INTO user_account
                            (identity_provider, subject_id, display_name)
                        VALUES ('guard_provider', :subject, 'Guard User')
                        RETURNING id
                        """
                    ),
                    {"subject": f"guard-{uuid4()}"},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_capability_declaration
                            (factory_profile_id, capability_code,
                             declaring_enterprise_id,
                             enterprise_factory_relation_id,
                             declared_by_account_id)
                        VALUES (:factory_id, 'oem', :enterprise_id,
                                :relation_id, :account_id)
                        """
                    ),
                    {
                        "factory_id": factory_id,
                        "enterprise_id": enterprise_id,
                        "relation_id": relation_id,
                        "account_id": account_id,
                    },
                )
        finally:
            temporary_engine.dispose()

        blocked = run_alembic("downgrade", "0027_nomi_phase1_merge_heads")
        assert blocked.returncode != 0
        assert (
            "cannot downgrade while factory capability declarations exist"
            in (blocked.stdout + blocked.stderr).lower()
        )

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                version_rows = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalars().all()
                table = connection.execute(
                    text(
                        "SELECT to_regclass('public.factory_capability_declaration')"
                    )
                ).scalar_one()
        finally:
            verification_engine.dispose()

        # The guarded downgrade fails inside the migration transaction, so
        # PostgreSQL rolls the whole downgrade back and the head revision
        # stays applied with the factory capability table intact.
        assert set(version_rows) == {"0030_self_service_enterprise"}
        assert table is not None
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()
