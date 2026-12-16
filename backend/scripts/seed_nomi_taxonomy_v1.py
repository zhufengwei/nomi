"""Preview or apply the bounded NOMI Product Taxonomy v1 seed.

Usage (local / development PostgreSQL 16 only; never run against production
without separate approval):

    # Default: preview / dry-run. Prints would-insert / would-skip / conflicts
    # and writes nothing.
    DATABASE_URL=postgresql+asyncpg://... \
        python scripts/seed_nomi_taxonomy_v1.py

    # Explicit apply: single transaction, INSERT-only, aborts on any conflict.
    DATABASE_URL=postgresql+asyncpg://... \
        python scripts/seed_nomi_taxonomy_v1.py --apply

The versioned manifest lives at ``app/taxonomy/nomi_taxonomy_v1_seed.json``;
its SHA-256 checksum is verified before any database connection is opened.

Exit codes: 0 success (preview clean or apply applied), 2 conflicts / missing
database URL, 3 manifest checksum or validation failure, 4 production guard.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import create_engine

from app.taxonomy.seed_v1 import (
    ManifestError,
    SeedConflictError,
    load_manifest,
    run_seed,
    verify_manifest,
)

PRODUCTION_ENV_VALUES = frozenset({"production", "prod"})


def sync_url(value: str) -> str:
    normalized = value.replace("postgresql+asyncpg://", "postgresql://").replace(
        "postgresql+psycopg://", "postgresql://"
    )
    if normalized.startswith("postgres://"):
        normalized = "postgresql://" + normalized[len("postgres://") :]
    return normalized.replace("postgresql://", "postgresql+psycopg://", 1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preview (default) or apply the bounded NOMI taxonomy v1 seed "
            "(18 top-level + 40 child categories, 11 attribute templates)."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write missing rows in a single transaction (default is preview/dry-run).",
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="Optional path to the seed manifest JSON (defaults to the packaged v1 manifest).",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="PostgreSQL URL; defaults to the DATABASE_URL environment variable.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Reports contain Chinese labels and units such as g/m² and °C; force UTF-8
    # output so Windows consoles with a legacy code page do not fail.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)

    # Verify the manifest before opening any database connection.
    try:
        manifest = load_manifest(args.manifest)
        verify_manifest(manifest)
    except ManifestError as exc:
        print(json.dumps({"error": "manifest", "detail": str(exc)}, ensure_ascii=False))
        return 3

    if args.apply and os.environ.get("APP_ENV", "").strip().lower() in PRODUCTION_ENV_VALUES:
        print(
            json.dumps(
                {
                    "error": "production_guard",
                    "detail": (
                        "Refusing --apply when APP_ENV indicates production. "
                        "The taxonomy seed is for local/development databases only "
                        "unless a separate production approval exists."
                    ),
                },
                ensure_ascii=False,
            )
        )
        return 4

    database_url = args.database_url or os.environ.get("DATABASE_URL")
    if not database_url:
        print(
            json.dumps(
                {
                    "error": "database_url",
                    "detail": "Provide --database-url or set DATABASE_URL.",
                },
                ensure_ascii=False,
            )
        )
        return 2

    engine = create_engine(sync_url(database_url), pool_pre_ping=True)
    try:
        report = run_seed(engine, apply=args.apply, manifest=manifest)
    except SeedConflictError as exc:
        print(json.dumps(exc.report, ensure_ascii=False, indent=2))
        return 2
    except ManifestError as exc:
        print(json.dumps({"error": "manifest", "detail": str(exc)}, ensure_ascii=False))
        return 3
    finally:
        engine.dispose()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report.get("has_conflicts"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
