"""Safe maintenance operations for private supplier upload intents."""

from sqlalchemy import Engine, create_engine, text

from app.core.config import get_settings


def revoke_expired_upload_intents(engine: Engine, *, batch_size: int = 500) -> int:
    """Revoke expired, unused intents without deleting their evidence or objects.

    Consumed intents are retained for idempotent retry/audit. The storage key on
    an unused intent is only a reservation; uploads are atomically published to
    that key only when the intent is consumed. This routine deliberately never
    deletes filesystem objects or attachment/asset/version rows.
    """
    if batch_size < 1 or batch_size > 5000:
        raise ValueError("batch_size must be between 1 and 5000")

    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                WITH expired AS (
                    SELECT id
                    FROM supplier_attachment_upload_intent
                    WHERE expires_at <= now()
                      AND consumed_at IS NULL
                      AND revoked_at IS NULL
                    ORDER BY expires_at, id
                    FOR UPDATE SKIP LOCKED
                    LIMIT :batch_size
                )
                UPDATE supplier_attachment_upload_intent AS intent
                SET revoked_at = now()
                FROM expired
                WHERE intent.id = expired.id
                """
            ),
            {"batch_size": batch_size},
        )
        return result.rowcount or 0


def main() -> None:
    """Run one bounded maintenance batch using the configured database."""
    database_url = get_settings().database_url.replace("+asyncpg", "+psycopg")
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        count = revoke_expired_upload_intents(engine)
        print(f"Revoked {count} expired unused supplier upload intent(s).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
