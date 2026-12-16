#!/usr/bin/env node
/**
 * Local email sink for the isolated Logto development stack.
 *
 * Logto's HTTP Email connector posts `{ to, type, payload: { code } }` to a
 * configured endpoint. This process receives that payload and forwards it to a
 * local Mailpit instance through Mailpit's HTTP send API, so verification and
 * password-reset codes can be read back by the real-browser E2E suite.
 *
 * Development/test only:
 *   - binds to 127.0.0.1;
 *   - never prints verification codes or message bodies;
 *   - refuses to start when NODE_ENV is production.
 *
 * Usage:
 *   node scripts/logto-email-sink.mjs
 *
 * Environment (all optional):
 *   LOGTO_EMAIL_SINK_PORT   default 4318
 *   LOGTO_EMAIL_SINK_PATH   default /logto-email
 *   LOGTO_EMAIL_SINK_FROM   default noreply@nomi.local
 *   MAILPIT_API_BASE        default http://127.0.0.1:8025
 *   MAILPIT_SEND_TIMEOUT_MS default 5000
 */

import { createServer } from "node:http";

const PORT = Number(process.env.LOGTO_EMAIL_SINK_PORT || 4318);
const PATH = process.env.LOGTO_EMAIL_SINK_PATH || "/logto-email";
const FROM = process.env.LOGTO_EMAIL_SINK_FROM || "noreply@nomi.local";
const MAILPIT_API_BASE = (process.env.MAILPIT_API_BASE || "http://127.0.0.1:8025").replace(/\/$/, "");
const SEND_TIMEOUT_MS = Number(process.env.MAILPIT_SEND_TIMEOUT_MS || 5000);

const SUBJECTS = {
  SignIn: "NOMI 登录验证码",
  Register: "NOMI 注册验证码",
  ForgotPassword: "NOMI 密码重置验证码",
  Generic: "NOMI 验证码",
};

function subjectFor(type) {
  return SUBJECTS[type] || `NOMI 验证码 (${type || "Generic"})`;
}

function textFor(type, code) {
  return [
    "这是 NOMI 隔离开发环境的自动邮件，不是生产邮件。",
    "",
    `${subjectFor(type)}：${code}`,
    "",
    "验证码仅用于本地开发/测试。",
  ].join("\n");
}

function readBody(request) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    request.on("data", (chunk) => chunks.push(chunk));
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    request.on("error", reject);
  });
}

async function sendToMailpit({ to, type, code }) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), SEND_TIMEOUT_MS);
  try {
    const response = await fetch(`${MAILPIT_API_BASE}/api/v1/send`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        From: { Email: FROM, Name: "NOMI Logto (dev)" },
        To: [{ Email: to }],
        Subject: subjectFor(type),
        Text: textFor(type, code),
        Tags: ["logto-dev", String(type || "Generic")],
      }),
      signal: controller.signal,
    });
    if (!response.ok) {
      return { ok: false, status: response.status };
    }
    return { ok: true, status: response.status };
  } catch (error) {
    return { ok: false, status: 0, error: error?.message || String(error) };
  } finally {
    clearTimeout(timer);
  }
}

const server = createServer(async (request, response) => {
  if (request.method !== "POST" || request.url?.split("?")[0] !== PATH) {
    response.writeHead(404, { "Content-Type": "application/json" });
    response.end(JSON.stringify({ detail: "Not found" }));
    return;
  }

  let payload;
  try {
    payload = JSON.parse(await readBody(request));
  } catch {
    response.writeHead(400, { "Content-Type": "application/json" });
    response.end(JSON.stringify({ detail: "Invalid JSON body" }));
    return;
  }

  const to = typeof payload?.to === "string" ? payload.to.trim() : "";
  const code = typeof payload?.payload?.code === "string" ? payload.payload.code.trim() : "";
  const type = typeof payload?.type === "string" ? payload.type : "Generic";
  if (!to || !code) {
    response.writeHead(422, { "Content-Type": "application/json" });
    response.end(JSON.stringify({ detail: "Message is missing to/payload.code" }));
    return;
  }

  const result = await sendToMailpit({ to, type, code });
  if (!result.ok) {
    console.error(`[mail-sink] Mailpit delivery failed for ${type} to ${to} (status ${result.status})`);
    response.writeHead(502, { "Content-Type": "application/json" });
    response.end(JSON.stringify({ detail: "Mailpit delivery failed" }));
    return;
  }

  console.log(`[mail-sink] delivered ${type} message to ${to} via Mailpit`);
  response.writeHead(200, { "Content-Type": "application/json" });
  response.end(JSON.stringify({ ok: true }));
});

if (process.env.NODE_ENV === "production") {
  console.error("[mail-sink] refusing to run with NODE_ENV=production; this is a development-only sink");
  process.exit(1);
}

server.listen(PORT, "127.0.0.1", () => {
  console.log(`[mail-sink] listening on http://127.0.0.1:${PORT}${PATH} -> ${MAILPIT_API_BASE}`);
});
