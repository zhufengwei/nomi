import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import db_guard
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings


def test_file_visibility_migration_fails_closed_without_legacy_constraint(
    admin_database_url,
) -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(admin_database_url, isolation_level="AUTOCOMMIT")
    database_name = f"nomi_visibility_precheck_{uuid4().hex}"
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
                "0023_product_config_version",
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
            connection.execute(
                text("ALTER TABLE file_asset DROP CONSTRAINT file_asset_visibility_check")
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
        assert (
            "Expected exactly one legacy file_asset visibility CHECK named "
            "file_asset_visibility_check"
        ) in output
    finally:
        with admin_engine.connect() as connection:
            connection.execute(
                text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
            )
        admin_engine.dispose()
