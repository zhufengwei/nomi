#!/usr/bin/env python3
"""Logto HTTP Email connector -> SMTP relay (Python stdlib only).

Logto's HTTP Email connector POSTs `{ "to": "...", "type": "Register",
"payload": { "code": "..." } }` to the configured endpoint. This service runs
inside the deployment's Docker network (never published to the host), turns
that payload into a plain-text email and delivers it through the operator's
SMTP server.

Configuration (environment variables):
  MAIL_RELAY_PORT            default 4318
  MAIL_RELAY_PATH            default /logto-email
  SMTP_HOST                  required for delivery (empty => 503)
  SMTP_PORT                  default 587
  SMTP_SECURITY              starttls | ssl | none (default starttls)
  SMTP_USERNAME              optional SMTP AUTH username
  SMTP_PASSWORD              optional SMTP AUTH password
  SMTP_FROM                  sender address (default SMTP_USERNAME)
  SMTP_FROM_NAME             sender display name (default NOMI)
  SMTP_TIMEOUT_SECONDS       default 15
  LOGTO_EMAIL_AUTHORIZATION  optional shared secret; when set, requests must
                             carry an identical `Authorization` header.

Verification codes and credentials are never logged.
"""

from __future__ import annotations

import hmac
import json
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("MAIL_RELAY_PORT", "4318"))
PATH = os.environ.get("MAIL_RELAY_PATH", "/logto-email")
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_SECURITY = os.environ.get("SMTP_SECURITY", "starttls").strip().lower()
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "").strip() or SMTP_USERNAME
SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME", "NOMI")
SMTP_TIMEOUT = float(os.environ.get("SMTP_TIMEOUT_SECONDS", "15"))
EXPECTED_AUTHORIZATION = os.environ.get("LOGTO_EMAIL_AUTHORIZATION", "")

SUBJECTS = {
    "SignIn": "NOMI 登录验证码",
    "Register": "NOMI 注册验证码",
    "ForgotPassword": "NOMI 密码重置验证码",
    "Generic": "NOMI 验证码",
}

MAX_BODY_BYTES = 64 * 1024


def subject_for(email_type: str) -> str:
    return SUBJECTS.get(email_type, "NOMI 验证码")


def text_for(email_type: str, code: str) -> str:
    action = {
        "SignIn": "登录",
        "Register": "注册并验证邮箱",
        "ForgotPassword": "重置密码",
    }.get(email_type, "身份验证")
    return "\n".join(
        [
            "你好，",
            "",
            f"你正在进行 NOMI 账号的{action}操作。验证码：{code}",
            "",
            "如果这不是你本人的操作，请忽略本邮件，不要将验证码告知他人。",
        ]
    )


def deliver(to: str, email_type: str, code: str) -> None:
    if not SMTP_HOST:
        raise RuntimeError("SMTP_HOST is not configured")
    if not SMTP_FROM:
        raise RuntimeError("SMTP_FROM is not configured")

    message = EmailMessage()
    message["From"] = formataddr((SMTP_FROM_NAME, SMTP_FROM))
    message["To"] = to
    message["Subject"] = subject_for(email_type)
    message["Date"] = formatdate(localtime=True)
    domain = SMTP_FROM.rsplit("@", 1)[-1] if "@" in SMTP_FROM else "nomi.local"
    message["Message-ID"] = make_msgid(domain=domain)
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(text_for(email_type, code))

    context = ssl.create_default_context()
    if SMTP_SECURITY == "ssl":
        client: smtplib.SMTP = smtplib.SMTP_SSL(
            SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT, context=context
        )
    elif SMTP_SECURITY in ("starttls", "plain", "none"):
        client = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)
    else:
        raise RuntimeError(f"unsupported SMTP_SECURITY={SMTP_SECURITY}")

    try:
        if SMTP_SECURITY == "starttls":
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
        if SMTP_USERNAME:
            client.login(SMTP_USERNAME, SMTP_PASSWORD)
        client.send_message(message)
    finally:
        try:
            client.quit()
        except Exception:
            pass


class Handler(BaseHTTPRequestHandler):
    server_version = "nomi-mail-relay/1.0"

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: A003
        # Default access logs include client addresses only; keep them minimal.
        sys.stderr.write("[mail-relay] %s\n" % (fmt % args))

    def _send_json(self, status: int, body: dict[str, object]) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != PATH:
            self._send_json(404, {"detail": "Not found"})
            return
        if EXPECTED_AUTHORIZATION:
            provided = self.headers.get("Authorization", "")
            if not hmac.compare_digest(provided, EXPECTED_AUTHORIZATION):
                self._send_json(401, {"detail": "Unauthorized"})
                return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send_json(400, {"detail": "Invalid body size"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"detail": "Invalid JSON body"})
            return

        to = payload.get("to") if isinstance(payload, dict) else None
        inner = payload.get("payload") if isinstance(payload, dict) else None
        code = inner.get("code") if isinstance(inner, dict) else None
        raw_type = payload.get("type") if isinstance(payload, dict) else None
        email_type = raw_type if isinstance(raw_type, str) and raw_type else "Generic"
        if not isinstance(to, str) or not to.strip() or not isinstance(code, str) or not code.strip():
            self._send_json(422, {"detail": "Message is missing to/payload.code"})
            return
        to = to.strip()
        if "@" not in to or any(ch in to for ch in "\r\n"):
            self._send_json(422, {"detail": "Invalid recipient"})
            return

        try:
            deliver(to, email_type, code.strip())
        except Exception as exc:  # keep credentials/codes out of logs and responses
            sys.stderr.write(f"[mail-relay] SMTP delivery failed for type={email_type}: {type(exc).__name__}\n")
            self._send_json(502, {"detail": "SMTP delivery failed"})
            return

        domain = to.rsplit("@", 1)[-1]
        sys.stdout.write(f"[mail-relay] delivered type={email_type} to domain={domain}\n")
        sys.stdout.flush()
        self._send_json(200, {"ok": True})


def main() -> None:
    if not SMTP_HOST:
        sys.stderr.write("[mail-relay] SMTP_HOST is not set; deliveries will fail until configured\n")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    sys.stdout.write(f"[mail-relay] listening on :{PORT}{PATH}\n")
    sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
