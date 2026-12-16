"""Verify the file-version lifecycle downgrade guard on a disposable database."""

import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import db_guard
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings


def test_file_version_downgrade_is_blocked_by_version_upload_sessions(
    admin_database_url,
) -> None:
    settings = get_settings()
    url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
    admin_engine = create_engine(admin_database_url, isolation_level="AUTOCOMMIT")
    database_name = f"nomi_file_version_guard_{uuid4().hex}"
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

        temporary_engine = create_engine(temporary_url)
        try:
            with temporary_engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Version Guard Enterprise', 'CN')
                        RETURNING id
                        """
                    )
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
                membership_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, 'owner',
                             'active', now())
                        RETURNING id
                        """
                    ),
                    {"account_id": account_id, "enterprise_id": enterprise_id},
                ).scalar_one()
                asset_id = connection.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (storage_key, original_name, mime_type, byte_size, sha256,
                             uploaded_by_account_id, ownership_scope, visibility,
                             owner_enterprise_id)
                        VALUES
                            (:storage_key, 'guard.pdf', 'application/pdf', 4,
                             :sha256, CAST(:account_id AS uuid),
                             'enterprise_owned', 'private', :enterprise_id)
                        RETURNING id
                        """
                    ),
                    {
                        "storage_key": f"guard/{uuid4().hex}",
                        "sha256": "a" * 64,
                        "account_id": account_id,
                        "enterprise_id": enterprise_id,
                    },
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO upload_session
                            (owner_kind, owner_enterprise_id, purpose,
                             target_file_asset_id, step_code, token_hash,
                             provider_id, storage_key, expected_size_bytes,
                             expected_sha256, declared_mime_type, original_name,
                             created_by_account_id, created_by_membership_id,
                             expires_at)
                        VALUES
                            ('enterprise', :enterprise_id, 'enterprise_file_version',
                             :asset_id, NULL, :token_hash, '', :storage_key, 4,
                             NULL, 'application/pdf', 'guard.pdf',
                             CAST(:account_id AS uuid),
                             CAST(:membership_id AS uuid),
                             now() + interval '10 minutes')
                        """
                    ),
                    {
                        "enterprise_id": enterprise_id,
                        "asset_id": asset_id,
                        "token_hash": "b" * 64,
                        "storage_key": f"guard-session/{uuid4().hex}",
                        "account_id": account_id,
                        "membership_id": membership_id,
                    },
                )
        finally:
            temporary_engine.dispose()

        blocked = run_alembic("downgrade", "0031_enterprise_upload_lifecycle")
        assert blocked.returncode != 0
        assert "file-version upload session" in (blocked.stdout + blocked.stderr).lower()

        verification_engine = create_engine(temporary_url)
        try:
            with verification_engine.connect() as connection:
                version_rows = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalars().all()
                target_column = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'upload_session'
                          AND column_name = 'target_file_asset_id'
                        """
                    )
                ).scalar_one()
        finally:
            verification_engine.dispose()
        assert list(version_rows) == ["0032_file_version_lifecycle"]
        assert target_column == 1
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
        admin_engine.dispose()
