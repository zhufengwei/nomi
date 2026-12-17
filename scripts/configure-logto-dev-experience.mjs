#!/usr/bin/env node
/**
 * Configure the isolated Logto development tenant for username + password
 * sign-up and sign-in, without an email connector or verification.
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
 *     username-only settings.
 *
 * This targets Logto 1.40.1 (the version pinned in docker-compose.logto.yml).
 * Prefer the admin console for any non-disposable environment.
 *
 * Usage:
 *   node scripts/configure-logto-dev-experience.mjs            # apply
 *   node scripts/configure-logto-dev-experience.mjs --show     # read only
 *   node scripts/configure-logto-dev-experience.mjs --revert   # restore defaults
 *   node scripts/configure-logto-dev-experience.mjs --branding # NOMI branding only
 *   node scripts/configure-logto-dev-experience.mjs --frontend-origin=http://localhost:3102
 *     also registers that origin's callback/logout URLs on the SPA application
 *     (equivalent environment variable: LOGTO_DEV_FRONTEND_ORIGIN)
 *
 * Branding can be overridden with LOGTO_BRAND_LOGO_URL (default: the SVG in
 * frontend/public/nomi-logo.svg embedded as a data URI),
 * LOGTO_BRAND_PRIMARY_COLOR (default #24496d), LOGTO_BRAND_LANGUAGE (default
 * zh-CN) and LOGTO_BRAND_CUSTOM_CSS.
 */

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";

import { NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT } from "./logto-access-token-claims.mjs";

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

// Visual identity applied to the Logto-hosted sign-in/registration pages so
// they match the NOMI workbench (navy primary, light flat panels). The logo
// defaults to the repository SVG embedded as a data URI, which avoids depending
// on a separately served (and CORS-visible) asset; LOGTO_BRAND_LOGO_URL can
// point at a real hosted logo instead.
const LOGO_FILE = process.env.LOGTO_BRAND_LOGO_FILE
  || new URL("../frontend/public/nomi-logo.svg", import.meta.url);

function resolveLogoUrl() {
  if (process.env.LOGTO_BRAND_LOGO_URL) return process.env.LOGTO_BRAND_LOGO_URL;
  try {
    if (existsSync(LOGO_FILE)) {
      const svg = readFileSync(LOGO_FILE);
      return `data:image/svg+xml;base64,${svg.toString("base64")}`;
    }
  } catch {
    // Fall through to the hosted default below.
  }
  return "http://localhost:3100/nomi-logo.svg";
}

const BRANDING = {
  logoUrl: resolveLogoUrl(),
  darkLogoUrl: process.env.LOGTO_BRAND_DARK_LOGO_URL || "",
  primaryColor: process.env.LOGTO_BRAND_PRIMARY_COLOR || "#24496d",
  darkPrimaryColor: process.env.LOGTO_BRAND_DARK_PRIMARY_COLOR || "#4f7ba8",
  language: process.env.LOGTO_BRAND_LANGUAGE || "zh-CN",
  customCss: process.env.LOGTO_BRAND_CUSTOM_CSS ?? [
    "body { background-color: #f4f6f8 !important; }",
    "body, #app { font-family: -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif !important; }",
    "#app * { border-radius: 2px !important; }",
    "#app input, #app button { border-radius: 2px !important; }",
  ].join("\n"),
};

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
  const claimsRaw = psql(
    `SELECT value::text FROM logto_configs WHERE tenant_id = '${TENANT_ID}' AND key = 'jwt.accessToken'`,
  );
  console.log(JSON.stringify({
    access_token_custom_claims: claimsRaw
      ? JSON.parse(claimsRaw)
      : { configured: false, hint: "run without --show to apply NOMI API access-token claims" },
  }, null, 2));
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

function applyBranding() {
  const branding = JSON.stringify({
    logoUrl: BRANDING.logoUrl,
    ...(BRANDING.darkLogoUrl ? { darkLogoUrl: BRANDING.darkLogoUrl } : {}),
  });
  const color = JSON.stringify({
    primaryColor: BRANDING.primaryColor,
    darkPrimaryColor: BRANDING.darkPrimaryColor,
    isDarkModeEnabled: false,
  });
  const languageInfo = JSON.stringify({ autoDetect: true, fallbackLanguage: BRANDING.language });
  const css = BRANDING.customCss.replaceAll("'", "''");
  psql(
    `UPDATE sign_in_experiences
        SET branding = '${branding}'::jsonb,
            color = '${color}'::jsonb,
            language_info = '${languageInfo}'::jsonb,
            custom_css = '${css}'
      WHERE tenant_id = '${TENANT_ID}'
      RETURNING tenant_id`,
  );
  console.log(
    `[configure-logto-dev] applied NOMI branding (${BRANDING.primaryColor}, ${BRANDING.language}, logo ${BRANDING.logoUrl})`,
  );
}

function applyApiAccessTokenClaims() {
  const value = JSON.stringify({
    script: NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT,
    blockIssuanceOnError: true,
  }).replaceAll("'", "''");
  const result = psql(
    `INSERT INTO logto_configs (tenant_id, key, value)
          VALUES ('${TENANT_ID}', 'jwt.accessToken', '${value}'::jsonb)
     ON CONFLICT (tenant_id, key) DO UPDATE SET value = EXCLUDED.value
       RETURNING key`,
  );
  if (result !== "jwt.accessToken") {
    throw new Error("failed to persist Logto API access-token custom claims");
  }
  console.log(
    "[configure-logto-dev] configured API access-token custom claims (name, preferred_username; blocks issuance on script error)",
  );
}

function removeApiAccessTokenClaims() {
  psql(
    `DELETE FROM logto_configs WHERE tenant_id = '${TENANT_ID}' AND key = 'jwt.accessToken'`,
  );
  console.log("[configure-logto-dev] removed API access-token custom claims");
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
    applyBranding();
    applyApiAccessTokenClaims();
    show();
  } else if (arg === "--branding") {
    applyBranding();
    show();
  } else if (arg === "" || arg === "--username-password" || arg.startsWith("--frontend-origin=")) {
    update(MODE_USERNAME_ONLY);
    ensureFrontendOrigin();
    applyBranding();
    applyApiAccessTokenClaims();
    show();
  } else {
    console.error(`Unknown option: ${arg}`);
    process.exit(2);
  }
} catch (error) {
  console.error(`[configure-logto-dev] failed: ${error?.message || error}`);
  process.exit(1);
}
