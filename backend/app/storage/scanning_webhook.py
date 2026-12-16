"""Authentication primitives for future malware-scan provider callbacks.

This module does not expose an HTTP endpoint or mutate attachment state.
Callers must additionally enforce durable replay protection and bind a
verified verdict to an outstanding scan job and immutable object checksum.
"""

import hashlib
import hmac
import time


def verify_scanner_webhook(
    *,
    body: bytes,
    timestamp: str,
    signature: str,
    secret: bytes,
    now_epoch: int | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify timestamped HMAC-SHA256 callback authenticity.

    The signed message is timestamp + dot + raw request body. The timestamp
    is checked before signature comparison to limit replay windows. Durable
    nonce/job replay protection remains a separate mandatory database check.
    """
    if not secret or tolerance_seconds < 1 or tolerance_seconds > 900:
        return False
    if not timestamp.isascii() or not timestamp.isdecimal() or len(timestamp) > 12:
        return False
    if not signature.startswith("sha256=") or len(signature) != 71:
        return False

    issued_at = int(timestamp)
    current = int(time.time()) if now_epoch is None else now_epoch
    if abs(current - issued_at) > tolerance_seconds:
        return False

    message = timestamp.encode("ascii") + b"." + body
    expected = "sha256=" + hmac.new(secret, message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def sign_scanner_webhook(*, body: bytes, timestamp: str, secret: bytes) -> str:
    """Create the timestamped HMAC-SHA256 signature expected by the callback route."""
    if not secret:
        raise ValueError("A non-empty webhook secret is required")
    if not timestamp.isascii() or not timestamp.isdecimal() or len(timestamp) > 12:
        raise ValueError("Scanner webhook timestamp must be a short decimal epoch")
    message = timestamp.encode("ascii") + b"." + body
    return "sha256=" + hmac.new(secret, message, hashlib.sha256).hexdigest()
