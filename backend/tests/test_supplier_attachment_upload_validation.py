import pytest
from fastapi import HTTPException

from app.api.supplier_attachments import _detect_mime, _safe_filename


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (b"%PDF-1.7", "application/pdf"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
    ],
)
def test_detects_supported_file_signatures(header: bytes, expected: str) -> None:
    assert _detect_mime(header) == expected


def test_rejects_unknown_file_signature() -> None:
    assert _detect_mime(b"this is not a document") is None


def test_filename_is_reduced_to_safe_leaf_and_extension() -> None:
    assert _safe_filename("../../factory evidence.pdf", "application/pdf") == "factory_evidence.pdf"
    assert _safe_filename(r"..\\private\\photo.jpg", "image/jpeg") == "photo.jpg"


def test_filename_extension_must_match_declared_mime() -> None:
    with pytest.raises(HTTPException) as exc:
        _safe_filename("invoice.exe", "application/pdf")
    assert exc.value.status_code == 422
