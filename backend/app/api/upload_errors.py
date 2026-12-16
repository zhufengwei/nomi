"""Translation of controlled upload-function failure markers into HTTP errors."""

import re

from fastapi import HTTPException

_UPLOAD_ERRORS: dict[str, tuple[int, str]] = {
    "invalid_credential": (401, "Invalid upload credential"),
    "session_not_found": (401, "Invalid upload credential"),
    "credential_other_account": (403, "Upload credential belongs to another account"),
    "credential_revoked": (409, "Upload credential has been revoked"),
    "credential_expired": (410, "Upload credential has expired"),
    "size_mismatch": (422, "Uploaded file size does not match the upload intent"),
    "mime_mismatch": (415, "Detected file type does not match the upload intent"),
    "checksum_mismatch": (422, "Uploaded file checksum does not match the upload intent"),
    "content_mismatch": (409, "Upload content does not match the upload session"),
    "consumed_content_mismatch": (
        409,
        "Upload credential was consumed by different or unavailable content",
    ),
    "credential_already_used": (409, "Upload credential has already been used"),
    "application_not_found": (404, "Supplier application not found"),
    "application_not_editable": (409, "Supplier application is not editable"),
    "application_owner_mismatch": (403, "Upload credential belongs to another account"),
    "application_enterprise_mismatch": (403, "Active enterprise membership required"),
    "writer_membership_required": (403, "Enterprise editor membership required"),
    "session_enterprise_inactive": (403, "Active enterprise membership required"),
    "file_not_found": (404, "Enterprise file not found"),
    "restricted_file_writer_required": (403, "Restricted file requires owner/admin access"),
}
_UPLOAD_ERROR_PATTERN = re.compile(r"nomi_upload:([a-z_]+)")


def upload_http_error(exc: BaseException) -> HTTPException | None:
    """Translate a database ``nomi_upload:<code>`` failure into an HTTP error."""
    message = str(getattr(exc, "orig", exc))
    match = _UPLOAD_ERROR_PATTERN.search(message)
    if match is None:
        return None
    mapping = _UPLOAD_ERRORS.get(match.group(1))
    if mapping is None:
        return None
    return HTTPException(status_code=mapping[0], detail=mapping[1])
