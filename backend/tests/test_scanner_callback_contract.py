from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.api.scanner_callbacks import ScannerCallback, router


def valid_payload() -> dict[str, object]:
    return {
        "event_id": "evt_12345",
        "job_id": uuid4(),
        "attachment_id": uuid4(),
        "file_asset_version_id": uuid4(),
        "object_sha256": "a" * 64,
        "verdict": "clean",
    }


@pytest.mark.parametrize("verdict", ["clean", "malicious", "error"])
def test_scanner_callback_accepts_only_supported_verdicts(verdict: str) -> None:
    payload = valid_payload()
    payload["verdict"] = verdict

    callback = ScannerCallback.model_validate(payload)

    assert callback.verdict == verdict


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event_id", "contains whitespace"),
        ("object_sha256", "not-a-checksum"),
        ("verdict", "unknown"),
    ],
)
def test_scanner_callback_rejects_invalid_security_fields(
    field: str, value: str
) -> None:
    payload = valid_payload()
    payload[field] = value

    with pytest.raises(ValidationError):
        ScannerCallback.model_validate(payload)


def test_scanner_callback_rejects_unexpected_fields() -> None:
    payload = valid_payload()
    payload["scanner_claimed_clean"] = True

    with pytest.raises(ValidationError):
        ScannerCallback.model_validate(payload)


def test_scanner_callback_route_is_registered() -> None:
    paths = {route.path for route in router.routes}

    assert "/internal/scanner/{provider_id}/callback" in paths
