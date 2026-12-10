from uuid import uuid4

import pytest

from app.storage.scan_jobs import scan_job_idempotency_key


def test_scan_job_idempotency_key_is_stable_for_exact_attempt() -> None:
    attachment_id = uuid4()
    version_id = uuid4()
    first = scan_job_idempotency_key(
        provider_id="trusted-scanner",
        attachment_id=attachment_id,
        file_asset_version_id=version_id,
        attempt_number=1,
    )
    second = scan_job_idempotency_key(
        provider_id="trusted-scanner",
        attachment_id=attachment_id,
        file_asset_version_id=version_id,
        attempt_number=1,
    )
    retry = scan_job_idempotency_key(
        provider_id="trusted-scanner",
        attachment_id=attachment_id,
        file_asset_version_id=version_id,
        attempt_number=2,
    )

    assert first == second
    assert len(first) == 64
    assert first != retry


@pytest.mark.parametrize("provider_id", ["", "   ", "unavailable", " UNAVAILABLE "])
def test_scan_job_requires_explicit_trusted_provider(provider_id: str) -> None:
    with pytest.raises(ValueError):
        scan_job_idempotency_key(
            provider_id=provider_id,
            attachment_id=uuid4(),
            file_asset_version_id=uuid4(),
            attempt_number=1,
        )


def test_scan_job_attempt_must_be_positive() -> None:
    with pytest.raises(ValueError):
        scan_job_idempotency_key(
            provider_id="trusted-scanner",
            attachment_id=uuid4(),
            file_asset_version_id=uuid4(),
            attempt_number=0,
        )
