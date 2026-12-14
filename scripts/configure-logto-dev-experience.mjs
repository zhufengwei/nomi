#!/usr/bin/env node
/**
 * Configure the isolated Logto development tenant for email-based sign-up with
 * email verification, plus email + password sign-in.
 *
 * Why this exists: Logto's console has no CLI/API bootstrap, and the settings
 * below are normally changed in the admin console (Sign-in experience ->
 * Sign-up and sign-in). In this isolated development stack the tenant database
 * is a disposable local container, so the same settings are applied directly
 * and idempotently, which keeps the real-browser E2E reproducible without
 * storing admin credentials.
 *
 * Safety:
 *   - only the tenant named by LOGTO_TENANT_ID (default "default") is touched;
 *   - only runs against the local container named by LOGTO_PG_CONTAINER;
 *   - refuses to run when NODE_ENV is production;
 *   - `--show` prints the current settings, `--revert` restores the
 *     username-only defaults.
 *
 * This targets Logto 1.40.1 (the version pinned in docker-compose.logto.yml).
 * Prefer the admin console for any non-disposable environment.
 *
 * Usage:
 *   node scripts/configure-logto-dev-experience.mjs            # apply
 *   node scripts/configure-logto-dev-experience.mjs --show     # read only
 *   node scripts/configure-logto-dev-experience.mjs --revert   # restore defaults
 *   node scripts/configure-logto-dev-experience.mjs --frontend-origin=http://localhost:3102
 *     also registers that origin's callback/logout URLs on the SPA application
 *     (equivalent environment variable: LOGTO_DEV_FRONTEND_ORIGIN)
 */

import { execFileSync } from "node:child_process";

const CONTAINER = process.env.LOGTO_PG_CONTAINER || "nomi-logto-postgres";
const DB_USER = process.env.LOGTO_DB_USER || "logto";
const DB_NAME = process.env.LOGTO_DB_NAME || "logto";
const TENANT_ID = process.env.LOGTO_TENANT_ID || "default";
const SPA_APP_NAME = process.env.LOGTO_SPA_APP_NAME || "NOMI Web (dev)";
// Optional extra frontend origin used by local runs (for example the dev-mode
// Next.js server on :3102) so its callback/logout URLs are registered too.
const FRONTEND_ORIGIN = (
  process.env.LOGTO_DEV_FRONTEND_ORIGIN
  || process.argv.find((argument) => argument.startsWith("--frontend-origin="))?.split("=")[1]
  || ""
).replace(/\/$/, "");

const MODE_EMAIL_VERIFICATION = {
  signUp: JSON.stringify({
    verify: true,
    password: true,
    identifiers: ["email"],
    secondaryIdentifiers: [],
  }),
  signIn: JSON.stringify({
    methods: [
      { identifier: "email", password: true, verificationCode: false, isPasswordPrimary: true },
    ],
  }),
  forgotPasswordMethods: JSON.stringify(["EmailVerificationCode"]),
};

const MODE_USERNAME_ONLY = {
  signUp: JSON.stringify({
    verify: false,
    password: true,
    identifiers: ["username"],
    secondaryIdentifiers: [],
  }),
  signIn: JSON.stringify({
    methods: [
      { identifier: "username", password: true, verificationCode: false, isPasswordPrimary: true },
    ],
  }),
  forgotPasswordMethods: JSON.stringify([]),
};

function psql(sql) {
  return execFileSync(
    "docker",
    ["exec", "-i", CONTAINER, "psql", "-U", DB_USER, "-d", DB_NAME, "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", sql],
    { encoding: "utf8", maxBuffer: 16 * 1024 * 1024 },
  ).trim();
}

function show() {
  const rows = psql(
    `SELECT tenant_id || E'\\t' || sign_up::text || E'\\t' || sign_in::text || E'\\t' || forgot_password_methods::text FROM sign_in_experiences WHERE tenant_id = '${TENANT_ID}'`,
  );
  if (!rows) {
    throw new Error(`Tenant ${TENANT_ID} has no sign_in_experiences row`);
  }
  for (const line of rows.split("\n")) {
    const [tenant, signUp, signIn, forgotPasswordMethods] = line.split("\t");
    console.log(JSON.stringify({
      tenant_id: tenant,
      sign_up: JSON.parse(signUp),
      sign_in: JSON.parse(signIn),
      forgot_password_methods: JSON.parse(forgotPasswordMethods || "[]"),
    }, null, 2));
  }
}

function update(mode) {
  const result = psql(
    `UPDATE sign_in_experiences
        SET sign_up = '${mode.signUp}'::jsonb,
            sign_in = '${mode.signIn}'::jsonb,
            forgot_password_methods = '${mode.forgotPasswordMethods}'::jsonb
      WHERE tenant_id = '${TENANT_ID}'
      RETURNING tenant_id`,
  );
  if (!result) {
    throw new Error(`Tenant ${TENANT_ID} has no sign_in_experiences row`);
  }
  console.log(`[configure-logto-dev] updated tenant ${TENANT_ID}`);
}

function ensureFrontendOrigin() {
  if (!FRONTEND_ORIGIN) return;
  const raw = psql(
    `SELECT oidc_client_metadata::text FROM applications WHERE name = '${SPA_APP_NAME}' LIMIT 1`,
  );
  if (!raw) {
    throw new Error(`Logto application ${SPA_APP_NAME} was not found`);
  }
  const metadata = JSON.parse(raw);
  const redirectUris = Array.from(new Set([
    ...(Array.isArray(metadata.redirectUris) ? metadata.redirectUris : []),
    `${FRONTEND_ORIGIN}/api/auth/callback`,
  ]));
  const postLogoutRedirectUris = Array.from(new Set([
    ...(Array.isArray(metadata.postLogoutRedirectUris) ? metadata.postLogoutRedirectUris : []),
    `${FRONTEND_ORIGIN}/login`,
  ]));
  const updated = JSON.stringify({ ...metadata, redirectUris, postLogoutRedirectUris });
  psql(
    `UPDATE applications SET oidc_client_metadata = '${updated}'::jsonb WHERE name = '${SPA_APP_NAME}'`,
  );
  console.log(`[configure-logto-dev] registered frontend origin ${FRONTEND_ORIGIN}`);
}

const arg = process.argv[2] || "";
if (process.env.NODE_ENV === "production") {
  console.error("[configure-logto-dev] refusing to run with NODE_ENV=production");
  process.exit(1);
}

try {
  if (arg === "--show") {
    show();
  } else if (arg === "--revert") {
    update(MODE_USERNAME_ONLY);
    show();
  } else if (arg === "" || arg === "--email-verification" || arg.startsWith("--frontend-origin=")) {
    update(MODE_EMAIL_VERIFICATION);
    ensureFrontendOrigin();
    show();
  } else {
    console.error(`Unknown option: ${arg}`);
    process.exit(2);
  }
} catch (error) {
  console.error(`[configure-logto-dev] failed: ${error?.message || error}`);
  process.exit(1);
}
