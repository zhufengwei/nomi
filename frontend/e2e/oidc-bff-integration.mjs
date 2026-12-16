import {
  createHash,
  generateKeyPairSync,
  randomBytes,
  sign as signBytes,
} from "node:crypto";
import { createServer } from "node:http";
import { spawn, execFileSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as sleep } from "node:timers/promises";
import { deflateSync } from "node:zlib";

const BASE = process.env.NOMI_TEST_FRONTEND_URL || "http://127.0.0.1:3000";
const REPO_ROOT = fileURLToPath(new URL("../..", import.meta.url));
const PYTHON_BIN = process.env.NOMI_E2E_PYTHON || "python";
const DISPATCH_SCRIPT = join(REPO_ROOT, "backend", "scripts", "dispatch_browser_e2e_scan.py");
const OIDC_PORT = Number(process.env.OIDC_TEST_PORT || 19090);
const OIDC_ISSUER = `http://127.0.0.1:${OIDC_PORT}/issuer`;
const OIDC_AUDIENCE = "nomi-browser-e2e-api";
const OIDC_CLIENT_ID = "nomi-browser-e2e-client";
const RUN_SUFFIX = randomBytes(8).toString("hex");
const OIDC_SUBJECT = `nomi-browser-e2e-user-${RUN_SUFFIX}`;
const REDIRECT_URI = `${BASE}/api/auth/callback`;
const KID = `nomi-e2e-${RUN_SUFFIX}`;
const TEST_EMAIL = `nomi-browser-e2e-${RUN_SUFFIX}@example.test`;
const chromeCandidates = [
  process.env.CHROME_PATH,
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/opt/google/chrome/chrome",
].filter(Boolean);
const chromePath = chromeCandidates.find((candidate) => existsSync(candidate));

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function waitFor(fn, label, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  let last;
  while (Date.now() < deadline) {
    try {
      last = await fn();
      if (last) return last;
    } catch (error) {
      last = error?.message || String(error);
    }
    await sleep(200);
  }
  throw new Error(`Timed out waiting for ${label}: ${String(last)}`);
}

function parseDatabaseUrl(value, label) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`${label} cannot be parsed; refusing to run fixture SQL`);
  }
  if (url.protocol !== "postgres:" && url.protocol !== "postgresql:") {
    throw new Error(`${label} scheme ${url.protocol} is not PostgreSQL; refusing to run fixture SQL`);
  }
  const database = decodeURIComponent(url.pathname.replace(/^\//, ""));
  if (!/^nomi_[a-z0-9_]*_(test|e2e)$/.test(database)) {
    throw new Error(`${label} database ${database} is not a nomi_*_test/nomi_*_e2e disposable database`);
  }
  const host = url.hostname.toLowerCase();
  const allowlist = (process.env.NOMI_TEST_DATABASE_HOST_ALLOWLIST || "")
    .split(",")
    .map((entry) => entry.trim().toLowerCase())
    .filter(Boolean);
  if (!["localhost", "127.0.0.1", "::1", "[::1]"].includes(host) && !allowlist.includes(host)) {
    throw new Error(`${label} host ${host} is not local and is not in NOMI_TEST_DATABASE_HOST_ALLOWLIST`);
  }
  return { url, database, host, username: decodeURIComponent(url.username) };
}

let verifiedDockerTarget = null;

function verifyDockerDatabaseIdentity(container, database, username) {
  const key = `${container}|${database}|${username}`;
  if (verifiedDockerTarget === key) return;
  let inspected;
  try {
    inspected = execFileSync(
      "docker",
      ["inspect", "--format", "{{.State.Running}}|{{range .Config.Env}}{{println .}}{{end}}", container],
      { encoding: "utf8" },
    );
  } catch (error) {
    throw new Error(`Could not inspect Docker container ${container}: ${error?.message || error}`);
  }
  const separator = inspected.indexOf("|");
  const running = separator >= 0 ? inspected.slice(0, separator).trim() : "";
  const envBlock = separator >= 0 ? inspected.slice(separator + 1) : "";
  if (running !== "true") {
    throw new Error(`Docker container ${container} is not running; refusing to run fixture SQL`);
  }
  const env = {};
  for (const line of envBlock.split(/\r?\n/)) {
    const index = line.indexOf("=");
    if (index > 0) env[line.slice(0, index)] = line.slice(index + 1);
  }
  if (env.POSTGRES_USER !== username) {
    throw new Error(
      `Docker container ${container} does not own user ${username}; refusing to run fixture SQL`,
    );
  }
  let identity;
  try {
    identity = execFileSync(
      "docker",
      ["exec", "-i", container, "psql", "-U", username, "-d", database, "-X", "-qAt", "-c",
        "SELECT current_database() || '|' || current_user"],
      { encoding: "utf8" },
    ).trim();
  } catch (error) {
    throw new Error(`Could not verify the database identity in ${container}: ${error?.message || error}`);
  }
  if (identity !== `${database}|${username}`) {
    throw new Error(`Docker container ${container} resolved ${identity}, expected ${database}|${username}`);
  }
  verifiedDockerTarget = key;
}

function requireDisposableDatabase() {
  const urlValue = process.env.PSQL_URL?.trim();
  const container = process.env.PSQL_DOCKER_CONTAINER?.trim();
  const disposable = process.env.NOMI_TEST_DATABASE_DISPOSABLE?.trim().toLowerCase();
  const appUrlValue = process.env.NOMI_TEST_DATABASE_URL?.trim();
  if (!disposable) {
    throw new Error("NOMI_TEST_DATABASE_DISPOSABLE is required; refusing to touch an unverified database");
  }
  if (!appUrlValue) {
    throw new Error("NOMI_TEST_DATABASE_URL is required so the fixture can prove the expected database identity");
  }
  if (!urlValue && !container) {
    throw new Error("PSQL_URL or PSQL_DOCKER_CONTAINER is required for browser fixture seeding");
  }
  const expected = parseDatabaseUrl(appUrlValue, "NOMI_TEST_DATABASE_URL");
  if (disposable !== expected.database) {
    throw new Error("NOMI_TEST_DATABASE_DISPOSABLE must equal the NOMI_TEST_DATABASE_URL database name");
  }

  if (urlValue) {
    const actual = parseDatabaseUrl(urlValue, "PSQL_URL");
    if (
      actual.url.protocol !== expected.url.protocol ||
      actual.host !== expected.host ||
      (actual.url.port || "5432") !== (expected.url.port || "5432") ||
      actual.database !== expected.database ||
      actual.username !== expected.username
    ) {
      throw new Error(
        "PSQL_URL must match NOMI_TEST_DATABASE_URL scheme/host/port/database/user exactly",
      );
    }
    return { database: expected.database, host: expected.host };
  }

  if (!/e2e|test/i.test(container)) {
    throw new Error(`PSQL_DOCKER_CONTAINER ${container} is not a dedicated test/e2e container`);
  }
  const containerDatabase = (process.env.PSQL_DOCKER_DB || "").trim().toLowerCase();
  if (containerDatabase !== expected.database) {
    throw new Error("PSQL_DOCKER_DB must equal the NOMI_TEST_DATABASE_URL database name");
  }
  verifyDockerDatabaseIdentity(container, expected.database, expected.username);
  return { database: expected.database, host: "docker" };
}

function runPsql(sql, execOptions = {}) {
  requireDisposableDatabase();
  if (process.env.PSQL_URL?.trim()) {
    return execFileSync("psql", [process.env.PSQL_URL, "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", sql], execOptions);
  }
  const database = process.env.PSQL_DOCKER_DB || process.env.NOMI_TEST_DATABASE_DISPOSABLE;
  return execFileSync(
    "docker",
    [
      "exec", "-i", process.env.PSQL_DOCKER_CONTAINER,
      "psql",
      "-U", process.env.PSQL_DOCKER_USER || "gnb",
      "-d", database,
      "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
      "-c", sql,
    ],
    execOptions,
  );
}

function realPathForGuard(value, label) {
  const absolute = resolve(value);
  try {
    if (existsSync(absolute)) return realpathSync(absolute);
    const parent = dirname(absolute);
    if (!existsSync(parent)) {
      throw new Error(`parent directory ${parent} does not exist`);
    }
    return join(realpathSync(parent), basename(absolute));
  } catch (error) {
    throw new Error(`${label} cannot be resolved to a real path: ${error?.message || error}`);
  }
}

const STORAGE_RUN_DIR_PREFIX = "nomi-test-storage-";
const STORAGE_RUN_MARKER = ".nomi-test-run-token";
const STORAGE_TOKEN_RE = /^[0-9a-f]{32,128}$/;

function requireIsolatedStorage() {
  const rootValue = process.env.NOMI_TEST_STORAGE_ROOT?.trim();
  const marker = process.env.NOMI_TEST_STORAGE_DISPOSABLE?.trim().toLowerCase();
  const configured = process.env.PRIVATE_STORAGE_ROOT?.trim();
  const token = process.env.NOMI_TEST_STORAGE_RUN_TOKEN?.trim().toLowerCase();
  if (!rootValue || !["1", "true", "yes", "on"].includes(marker)) {
    throw new Error("NOMI_TEST_STORAGE_ROOT and NOMI_TEST_STORAGE_DISPOSABLE=1 are required for the browser upload fixture");
  }
  if (!configured) {
    throw new Error("PRIVATE_STORAGE_ROOT must be set so the E2E can prove the backend uses the disposable storage root");
  }
  const root = realPathForGuard(rootValue, "NOMI_TEST_STORAGE_ROOT");
  const appRoot = realPathForGuard(configured, "PRIVATE_STORAGE_ROOT");
  if (root !== appRoot) {
    throw new Error("NOMI_TEST_STORAGE_ROOT must equal PRIVATE_STORAGE_ROOT");
  }
  const normalised = root.replace(/\\/g, "/").toLowerCase();
  if (normalised.endsWith("var/private-uploads")) {
    throw new Error("the repository default var/private-uploads is not disposable test storage");
  }
  const tempRoot = realpathSync(tmpdir());
  if (root === tempRoot || !root.startsWith(tempRoot + sep)) {
    throw new Error(
      `test storage root ${root} must be a unique directory under the system temporary directory ${tempRoot}; ` +
      "persistent paths are rejected even when their name contains a test marker",
    );
  }
  if (!token || !STORAGE_TOKEN_RE.test(token)) {
    throw new Error(
      "NOMI_TEST_STORAGE_RUN_TOKEN must hold a per-run random hex token (at least 32 characters); " +
      "a shared or caller-supplied directory cannot prove it belongs to this run",
    );
  }
  if (!basename(root).startsWith(STORAGE_RUN_DIR_PREFIX)) {
    throw new Error(
      `test storage root ${root} must be created by this run with the '${STORAGE_RUN_DIR_PREFIX}' prefix ` +
      "(e.g. mkdtemp); fixed or shared paths are rejected",
    );
  }
  let markerToken;
  try {
    markerToken = readFileSync(join(root, STORAGE_RUN_MARKER), "utf8").trim().toLowerCase();
  } catch (error) {
    throw new Error(
      `test storage root ${root} has no readable ${STORAGE_RUN_MARKER} written when the run created it; ` +
      `an existing or shared temporary directory is not a disposable run root (${error?.message || error})`,
    );
  }
  if (markerToken !== token) {
    throw new Error(
      `test storage root ${root} belongs to a different run (${STORAGE_RUN_MARKER} does not match ` +
      "NOMI_TEST_STORAGE_RUN_TOKEN); concurrent runs must not share a root",
    );
  }
}

const { privateKey, publicKey } = generateKeyPairSync("rsa", {
  modulusLength: 2048,
  publicExponent: 0x10001,
});
const publicJwk = {
  ...publicKey.export({ format: "jwk" }),
  kid: KID,
  use: "sig",
  alg: "RS256",
};
const pendingCodes = new Map();
const issuerEvents = [];

function issueJwt(payload) {
  const encode = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const header = encode({ alg: "RS256", typ: "JWT", kid: KID });
  const input = `${header}.${encode(payload)}`;
  const signature = signBytes("RSA-SHA256", Buffer.from(input), privateKey).toString("base64url");
  return `${input}.${signature}`;
}

function issueIdToken(nonce) {
  const now = Math.floor(Date.now() / 1000);
  return issueJwt({
    iss: OIDC_ISSUER,
    aud: OIDC_CLIENT_ID,
    sub: OIDC_SUBJECT,
    iat: now,
    exp: now + 300,
    nonce,
    email: TEST_EMAIL,
    email_verified: true,
    name: "NOMI Browser E2E",
  });
}

function issueAccessToken() {
  const now = Math.floor(Date.now() / 1000);
  return issueJwt({
    iss: OIDC_ISSUER,
    aud: OIDC_AUDIENCE,
    sub: OIDC_SUBJECT,
    client_id: OIDC_CLIENT_ID,
    scope: "openid profile email",
    iat: now,
    exp: now + 300,
    email: TEST_EMAIL,
    email_verified: true,
    name: "NOMI Browser E2E",
  });
}

async function readBody(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
}

const issuerServer = createServer(async (request, response) => {
  const url = new URL(request.url || "/", OIDC_ISSUER);
  if (request.method === "GET" && url.pathname === "/.well-known/jwks.json") {
    issuerEvents.push("jwks");
    const body = JSON.stringify({ keys: [publicJwk] });
    response.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      "Content-Length": Buffer.byteLength(body),
    });
    response.end(body);
    return;
  }

  if (request.method === "GET" && url.pathname === "/authorize") {
    issuerEvents.push("authorize");
    const clientId = url.searchParams.get("client_id");
    const redirectUri = url.searchParams.get("redirect_uri");
    const state = url.searchParams.get("state");
    const nonce = url.searchParams.get("nonce");
    const challenge = url.searchParams.get("code_challenge");
    const method = url.searchParams.get("code_challenge_method");
    const resource = url.searchParams.get("resource");
    if (
      url.searchParams.get("response_type") !== "code" ||
      clientId !== OIDC_CLIENT_ID ||
      redirectUri !== REDIRECT_URI ||
      resource !== OIDC_AUDIENCE ||
      !state ||
      !nonce ||
      !challenge ||
      method !== "S256"
    ) {
      response.writeHead(400);
      response.end("invalid authorization request");
      return;
    }
    const code = randomBytes(32).toString("base64url");
    pendingCodes.set(code, { clientId, redirectUri, nonce, challenge });
    const callback = new URL(redirectUri);
    callback.searchParams.set("code", code);
    callback.searchParams.set("state", state);
    response.writeHead(302, { Location: callback.toString(), "Cache-Control": "no-store" });
    response.end();
    return;
  }

  if (request.method === "POST" && url.pathname === "/token") {
    issuerEvents.push("token");
    const form = new URLSearchParams(await readBody(request));
    const code = form.get("code") || "";
    const record = pendingCodes.get(code);
    const verifier = form.get("code_verifier") || "";
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    if (
      form.get("grant_type") !== "authorization_code" ||
      !record ||
      record.clientId !== form.get("client_id") ||
      record.redirectUri !== form.get("redirect_uri") ||
      record.challenge !== challenge
    ) {
      response.writeHead(400, { "Content-Type": "application/json" });
      response.end(JSON.stringify({ error: "invalid_grant" }));
      return;
    }
    pendingCodes.delete(code);
    const body = JSON.stringify({
      token_type: "Bearer",
      expires_in: 300,
      access_token: issueAccessToken(),
      id_token: issueIdToken(record.nonce),
    });
    response.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      "Content-Length": Buffer.byteLength(body),
    });
    response.end(body);
    return;
  }

  response.writeHead(404);
  response.end("not found");
});

class CDP {
  constructor(socket) {
    this.socket = socket;
    this.nextId = 1;
    this.pending = new Map();
    this.handlers = new Map();
    socket.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.id && this.pending.has(message.id)) {
        const pending = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) pending.reject(new Error(JSON.stringify(message.error)));
        else pending.resolve(message.result);
        return;
      }
      if (!message.id && message.method) {
        for (const handler of this.handlers.get(message.method) || []) {
          try {
            handler(message.params || {});
          } catch (error) {
            console.error(`CDP event handler failed for ${message.method}:`, error?.message || error);
          }
        }
      }
    });
  }

  on(method, handler) {
    const list = this.handlers.get(method) || [];
    list.push(handler);
    this.handlers.set(method, list);
  }

  static async connect(url) {
    const socket = new WebSocket(url);
    await Promise.race([
      new Promise((resolve, reject) => {
        socket.addEventListener("open", resolve, { once: true });
        socket.addEventListener("error", reject, { once: true });
      }),
      sleep(10000).then(() => { throw new Error("Timed out connecting to Chrome DevTools WebSocket"); }),
    ]);
    return new CDP(socket);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.socket.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`CDP timeout: ${method}`));
        }
      }, 20000);
    });
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }

  close() {
    this.socket.close();
  }
}


function seedBrowserEnterprise(accountId) {
  assert(process.env.PSQL_URL || process.env.PSQL_DOCKER_CONTAINER, "PSQL_URL or PSQL_DOCKER_CONTAINER is required for isolated browser product seeding");
  assert(/^[0-9a-f-]{36}$/i.test(accountId), "Unexpected account UUID for browser seed");
  const suffix = randomBytes(5).toString("hex");
  const sql = `
    DO $fixture$
    DECLARE
      v_enterprise_id uuid;
      v_outsider_enterprise_id uuid;
      v_outsider_owner_id uuid;
      v_outsider_owner_membership_id uuid;
      v_third_enterprise_id uuid;
      v_factory_id uuid;
      v_facility_id uuid;
      v_inbound_conversation_id uuid;
      v_third_conversation_id uuid;
      v_application_id uuid;
      v_outsider_application_id uuid;
      v_file_asset_id uuid;
      v_file_version_id uuid;
      v_file_storage_key text;
      v_restricted_file_asset_id uuid;
      v_restricted_file_version_id uuid;
      v_restricted_file_storage_key text;
    BEGIN
      CREATE TEMP TABLE browser_fixture_result (
        enterprise_id uuid,
        factory_id uuid,
        outsider_enterprise_id uuid,
        outsider_owner_id uuid,
        outsider_owner_membership_id uuid,
        inbound_conversation_id uuid,
        third_enterprise_id uuid,
        third_conversation_id uuid,
        outsider_name text,
        application_id uuid,
        outsider_application_id uuid,
        file_asset_id uuid,
        file_version_id uuid,
        file_storage_key text,
        restricted_file_asset_id uuid,
        restricted_file_version_id uuid,
        restricted_file_storage_key text
      );

      INSERT INTO enterprise (legal_name, country_code)
      VALUES ('NOMI Browser E2E ${suffix}', 'CN')
      RETURNING id INTO v_enterprise_id;

      -- Insert the first active owner before any viewer membership. The owner
      -- guard validates each membership write and must never observe an
      -- enterprise without an active owner.
      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES ('${accountId}'::uuid, v_enterprise_id, 'owner', 'active', now());

      INSERT INTO enterprise (legal_name, country_code)
      VALUES ('NOMI Browser E2E Outsider ${suffix}', 'CN')
      RETURNING id INTO v_outsider_enterprise_id;

      INSERT INTO user_account
        (identity_provider, subject_id, email, display_name)
      VALUES (
        'nomi_browser_fixture',
        'owner-' || '${suffix}',
        'nomi-browser-fixture-owner-' || '${suffix}' || '@example.test',
        'NOMI Browser Fixture Owner'
      )
      RETURNING id INTO v_outsider_owner_id;

      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES (v_outsider_owner_id, v_outsider_enterprise_id, 'owner', 'active', now())
      RETURNING id INTO v_outsider_owner_membership_id;

      -- The authenticated browser account is a viewer in the second tenant;
      -- a separate fixture owner preserves the active-owner invariant.
      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES ('${accountId}'::uuid, v_outsider_enterprise_id, 'viewer', 'active', now());

      -- A third tenant used only for a non-participant conversation. The browser
      -- account is deliberately not a member here.
      INSERT INTO enterprise (legal_name, country_code)
      VALUES ('NOMI Browser E2E Third ${suffix}', 'CN')
      RETURNING id INTO v_third_enterprise_id;

      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES (v_outsider_owner_id, v_third_enterprise_id, 'owner', 'active', now());

      INSERT INTO factory_profile (profile_name)
      VALUES ('NOMI Browser E2E Factory ${suffix}')
      RETURNING id INTO v_factory_id;

      INSERT INTO facility (facility_name, facility_kind, country_code, city, address_line)
      VALUES ('NOMI Browser E2E Site ${suffix}', 'factory', 'CN', 'Huzhou', 'Isolated CI Road')
      RETURNING id INTO v_facility_id;

      INSERT INTO enterprise_factory_relation (enterprise_id, factory_profile_id, relation_type)
      VALUES (v_enterprise_id, v_factory_id, 'owner');

      INSERT INTO factory_profile_facility (factory_profile_id, facility_id, relation_type)
      VALUES (v_factory_id, v_facility_id, 'production_site');

      -- The second tenant is deliberately platform-visible so the browser can
      -- find/bookmark it and address a real conversation to it.
      INSERT INTO enterprise_directory_profile
        (enterprise_id, visibility_scope, searchable_fields, updated_by_account_id)
      VALUES
        (v_outsider_enterprise_id, 'platform', '["name","location"]'::jsonb, v_outsider_owner_id);

      -- Seed one inbound, unread business conversation so the browser can
      -- exercise inbox -> read -> accept -> relationship without fabricating UI state.
      INSERT INTO platform_conversation
        (conversation_type, subject, initiator_account_id,
         initiator_enterprise_id, initiator_membership_id, recipient_enterprise_id)
      VALUES
        ('purchase_inquiry', 'Browser inbound inquiry ${suffix}',
         v_outsider_owner_id, v_outsider_enterprise_id,
         v_outsider_owner_membership_id, v_enterprise_id)
      RETURNING id INTO v_inbound_conversation_id;

      INSERT INTO platform_message
        (conversation_id, sender_kind, sender_account_id,
         sender_enterprise_id, sender_membership_id, message_type, body)
      VALUES
        (v_inbound_conversation_id, 'user', v_outsider_owner_id,
         v_outsider_enterprise_id, v_outsider_owner_membership_id,
         'purchase_inquiry', 'Please quote the browser fixture product.');

      INSERT INTO platform_conversation
        (conversation_type, subject, initiator_account_id,
         initiator_enterprise_id, initiator_membership_id, recipient_enterprise_id)
      VALUES
        ('sourcing_request', 'Browser third-party inquiry ${suffix}',
         v_outsider_owner_id, v_outsider_enterprise_id,
         v_outsider_owner_membership_id, v_third_enterprise_id)
      RETURNING id INTO v_third_conversation_id;

      -- Product image upload reuses the supplier-application attachment scan
      -- pipeline. Keep a draft application scoped to this enterprise so the
      -- browser can create a real upload intent.
      INSERT INTO supplier_application
        (applicant_account_id, application_kind, enterprise_id, status)
      VALUES
        ('${accountId}'::uuid, 'new_supplier', v_enterprise_id, 'draft')
      RETURNING id INTO v_application_id;

      INSERT INTO supplier_application
        (applicant_account_id, application_kind, enterprise_id, status)
      VALUES
        (v_outsider_owner_id, 'new_supplier', v_outsider_enterprise_id, 'draft')
      RETURNING id INTO v_outsider_application_id;

      -- Seed one clean enterprise file through the same attachment pipeline the
      -- file center reads. The bytes are written below into the isolated
      -- storage root before the browser starts; no scan state is fabricated.
      v_file_storage_key := 'browser-e2e-files/' || gen_random_uuid()::text || '.txt';
      INSERT INTO file_asset
        (storage_key, original_name, mime_type, byte_size, sha256,
         uploaded_by_account_id, ownership_scope, visibility)
      VALUES
        (v_file_storage_key, 'NOMI Browser E2E File ${suffix}.txt', 'text/plain',
         octet_length('browser-e2e-file'), repeat('a', 64),
         '${accountId}'::uuid, 'enterprise_owned', 'private')
      RETURNING id INTO v_file_asset_id;

      INSERT INTO file_asset_version
        (file_asset_id, version_no, storage_key, sha256, byte_size)
      VALUES
        (v_file_asset_id, 1, v_file_storage_key, repeat('a', 64),
         octet_length('browser-e2e-file'))
      RETURNING id INTO v_file_version_id;

      INSERT INTO supplier_application_attachment
        (application_id, step_code, storage_key, file_name, mime_type,
         file_size_bytes, uploaded_by_account_id, file_asset_id,
         file_asset_version_id, attachment_category, attachment_status,
         declared_mime_type, detected_mime_type, sha256, scan_status,
         verified_at)
      VALUES
        (v_application_id, 'site_media', v_file_storage_key,
         'NOMI Browser E2E File ${suffix}.txt', 'text/plain',
         octet_length('browser-e2e-file'), '${accountId}'::uuid,
         v_file_asset_id, v_file_version_id, 'evidence', 'available',
         'text/plain', 'text/plain', repeat('a', 64), 'clean', now());

      -- A restricted file owned by the second tenant: the browser is a viewer
      -- there and must not see or download it.
      v_restricted_file_storage_key := 'browser-e2e-files/' || gen_random_uuid()::text || '.txt';
      INSERT INTO file_asset
        (storage_key, original_name, mime_type, byte_size, sha256,
         uploaded_by_account_id, ownership_scope, visibility)
      VALUES
        (v_restricted_file_storage_key, 'NOMI Browser E2E Restricted ${suffix}.txt',
         'text/plain', octet_length('restricted-file'), repeat('b', 64),
         v_outsider_owner_id, 'enterprise_owned', 'restricted')
      RETURNING id INTO v_restricted_file_asset_id;

      INSERT INTO file_asset_version
        (file_asset_id, version_no, storage_key, sha256, byte_size)
      VALUES
        (v_restricted_file_asset_id, 1, v_restricted_file_storage_key,
         repeat('b', 64), octet_length('restricted-file'))
      RETURNING id INTO v_restricted_file_version_id;

      INSERT INTO supplier_application_attachment
        (application_id, step_code, storage_key, file_name, mime_type,
         file_size_bytes, uploaded_by_account_id, file_asset_id,
         file_asset_version_id, attachment_category, attachment_status,
         declared_mime_type, detected_mime_type, sha256, scan_status,
         verified_at)
      VALUES
        (v_outsider_application_id, 'site_media', v_restricted_file_storage_key,
         'NOMI Browser E2E Restricted ${suffix}.txt', 'text/plain',
         octet_length('restricted-file'), v_outsider_owner_id,
         v_restricted_file_asset_id, v_restricted_file_version_id,
         'evidence', 'available', 'text/plain', 'text/plain',
         repeat('b', 64), 'clean', now());

      INSERT INTO browser_fixture_result
      VALUES (
        v_enterprise_id,
        v_factory_id,
        v_outsider_enterprise_id,
        v_outsider_owner_id,
        v_outsider_owner_membership_id,
        v_inbound_conversation_id,
        v_third_enterprise_id,
        v_third_conversation_id,
        'NOMI Browser E2E Outsider ${suffix}',
        v_application_id,
        v_outsider_application_id,
        v_file_asset_id,
        v_file_version_id,
        v_file_storage_key,
        v_restricted_file_asset_id,
        v_restricted_file_version_id,
        v_restricted_file_storage_key
      );
    END
    $fixture$;

    SELECT json_build_object(
      'enterprise_id', enterprise_id::text,
      'factory_id', factory_id::text,
      'outsider_enterprise_id', outsider_enterprise_id::text,
      'outsider_owner_id', outsider_owner_id::text,
      'outsider_owner_membership_id', outsider_owner_membership_id::text,
      'inbound_conversation_id', inbound_conversation_id::text,
      'third_enterprise_id', third_enterprise_id::text,
      'third_conversation_id', third_conversation_id::text,
      'outsider_name', outsider_name,
      'application_id', application_id::text,
      'outsider_application_id', outsider_application_id::text,
      'file_asset_id', file_asset_id::text,
      'file_version_id', file_version_id::text,
      'file_storage_key', file_storage_key,
      'restricted_file_asset_id', restricted_file_asset_id::text,
      'restricted_file_version_id', restricted_file_version_id::text,
      'restricted_file_storage_key', restricted_file_storage_key
    )::text
    FROM browser_fixture_result;
  `; 
  const output = runPsql(sql, {
    env: process.env, encoding: "utf8"
  }).trim();
  assert(output, "PostgreSQL browser fixture seeding returned no row");
  return JSON.parse(output);
}

function writeBrowserStorageFixture(key, contents) {
  const root = process.env.PRIVATE_STORAGE_ROOT?.trim();
  assert(root, "PRIVATE_STORAGE_ROOT is required to write browser file fixtures");
  const target = join(root, ...key.split("/"));
  mkdirSync(dirname(target), { recursive: true, mode: 0o700 });
  writeFileSync(target, contents, { mode: 0o600 });
  return target;
}

async function clickButtonText(cdp, text, scope) {
  const selector = scope || "document";
  const expression = "(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const roots = " + (selector === "document" ? "[document]" : "Array.from(document.querySelectorAll(" + JSON.stringify(selector) + ")).filter(visible)") + "; const buttons = roots.flatMap((root) => Array.from(root.querySelectorAll('button'))); const button = buttons.find((item) => visible(item) && item.innerText.replace(/\\s+/g, '').includes(" + JSON.stringify(text) + ")); if (!button) return false; button.click(); return true; })()";
  const clicked = await cdp.evaluate(expression);
  if (!clicked) {
    const diagnostic = await cdp.evaluate("(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const overlays = ['.ant-modal','.ant-drawer','.ant-popover'].flatMap((selector) => Array.from(document.querySelectorAll(selector)).filter(visible).map((item) => ({selector,text:item.innerText.slice(0,2400),buttons:Array.from(item.querySelectorAll('button')).filter(visible).map((button) => ({text:button.innerText.trim(),disabled:button.disabled,aria:button.getAttribute('aria-label')}))}))); return {url:location.href,overlays,visibleMessages:Array.from(document.querySelectorAll('.ant-message-notice-content,.ant-alert')).filter(visible).map((item)=>item.innerText),bodyTail:document.body.innerText.slice(-2200)}; })()");
    throw new Error("Could not find visible button: " + text + "; click diagnostic=" + JSON.stringify(diagnostic));
  }
}

async function closeVisibleModal(cdp, title) {
  const expression = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(title) + ")); const button = modal?.querySelector('.ant-modal-close'); if (!button) return false; button.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not close modal: " + title);
  await waitFor(async () => cdp.evaluate("!Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(title) + "))"), "modal closed: " + title);
}

async function fillInput(cdp, selector, value) {
  const expression = "(() => { const el = document.querySelector(" + JSON.stringify(selector) + "); if (!el) return false; const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set; if (!setter) return false; setter.call(el, " + JSON.stringify(value) + "); el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); el.blur(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not fill input: " + selector);
}

async function clickButtonInRow(cdp, rowText, buttonText) {
  const expression = "(() => { const rows = Array.from(document.querySelectorAll('.ant-table-row')).filter((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(rowText) + ")); const row = rows.find((item) => Array.from(item.querySelectorAll('button')).some((button) => button.innerText.replace(/\\s+/g, '').includes(" + JSON.stringify(buttonText) + "))); if (!row) return false; const button = Array.from(row.querySelectorAll('button')).find((item) => item.innerText.replace(/\\s+/g, '').includes(" + JSON.stringify(buttonText) + ")); if (!button) return false; button.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not click " + buttonText + " in row " + rowText);
}

async function browserFetch(cdp, path, init = {}) {
  const expression = "(async () => { const r = await fetch(" + JSON.stringify(path) + ", " + JSON.stringify({ cache: "no-store", ...init }) + "); let body = null; try { body = await r.json(); } catch {} return { status: r.status, body }; })()";
  return cdp.evaluate(expression);
}

async function clickListRow(cdp, text) {
  const expression = "(() => { const item = Array.from(document.querySelectorAll('.ant-list-item')).find((row) => row.getClientRects().length > 0 && row.innerText.includes(" + JSON.stringify(text) + ")); if (!item) return false; item.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not open list row: " + text);
}

async function clickText(cdp, text, scope = "document") {
  const expression = "(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const root = " + (scope === "document" ? "document" : "document.querySelector(" + JSON.stringify(scope) + ")") + "; if (!root) return false; const candidates = Array.from(root.querySelectorAll('button, .ant-segmented-item-label, .ant-list-item, .ant-table-row, a, div')); const target = candidates.find((item) => visible(item) && item.innerText.trim() === " + JSON.stringify(text) + "); if (!target) return false; target.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not click text: " + text);
}

async function fillInviteField(cdp, modalTitle, label, value, selector = "input") {
  const expression = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(modalTitle) + ")); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes(" + JSON.stringify(label) + ")); const el = field?.querySelector(" + JSON.stringify(selector) + "); if (!el) return false; const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set; if (!setter) return false; setter.call(el, " + JSON.stringify(value) + "); el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); return true; })()";
  assert(await cdp.evaluate(expression), "Could not fill " + label + " in " + modalTitle);
}

function crc32(buffer) {
  let crc = 0xffffffff;
  for (const byte of buffer) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit += 1) {
      crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function pngChunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length, 0);
  const typeBuffer = Buffer.from(type, "ascii");
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([typeBuffer, data])), 0);
  return Buffer.concat([length, typeBuffer, data, crc]);
}

function makePng(red, green, blue) {
  const width = 3;
  const height = 2;
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const rows = [];
  for (let y = 0; y < height; y += 1) {
    const row = Buffer.alloc(1 + width * 3);
    for (let x = 0; x < width; x += 1) {
      row[1 + x * 3] = red;
      row[2 + x * 3] = green;
      row[3 + x * 3] = blue;
    }
    rows.push(row);
  }
  return Buffer.concat([
    signature,
    pngChunk("IHDR", ihdr),
    pngChunk("IDAT", deflateSync(Buffer.concat(rows))),
    pngChunk("IEND", Buffer.alloc(0)),
  ]);
}

function queryPsqlJson(sql) {
  return psqlJson(sql);
}

function assertUuid(value, label) {
  assert(/^[0-9a-f-]{36}$/i.test(String(value || "")), `Unexpected UUID for ${label}`);
}

function readMediaScanState(versionId) {
  assertUuid(versionId, "file_asset_version_id");
  return queryPsqlJson(`
    SELECT json_build_object(
      'attachment_status', CASE
        WHEN ss.file_asset_version_id IS NOT NULL THEN
          CASE ss.availability_status
            WHEN 'available' THEN 'available'
            WHEN 'quarantined' THEN 'quarantined'
            ELSE 'pending_validation'
          END
        ELSE a.attachment_status
      END,
      'scan_status', COALESCE(ss.scan_status, a.scan_status),
      'availability_status', ss.availability_status,
      'verified_at_present', COALESCE(ss.verified_at, a.verified_at) IS NOT NULL,
      'attachment_sha256', fav.sha256,
      'job_status', j.status,
      'job_verdict', j.verdict,
      'job_failure_code', j.failure_code,
      'job_provider_id', j.provider_id,
      'job_callback_event_id_present', j.callback_event_id IS NOT NULL
    )::text
    FROM file_asset_version fav
    LEFT JOIN file_asset_version_scan_state ss
      ON ss.file_asset_version_id = fav.id
    LEFT JOIN LATERAL (
      SELECT a.attachment_status, a.scan_status, a.verified_at
      FROM supplier_application_attachment a
      WHERE a.file_asset_version_id = fav.id
        AND a.deleted_at IS NULL
      ORDER BY a.created_at DESC, a.id DESC
      LIMIT 1
    ) a ON TRUE
    LEFT JOIN LATERAL (
      SELECT status, verdict, failure_code, provider_id, callback_event_id
      FROM supplier_attachment_scan_job
      WHERE file_asset_version_id = fav.id
      ORDER BY attempt_number DESC, created_at DESC
      LIMIT 1
    ) j ON TRUE
    WHERE fav.id = '${versionId}'::uuid
    LIMIT 1
  `);
}

function readProductMediaState(productId, enterpriseId) {
  assertUuid(productId, "product_id");
  assertUuid(enterpriseId, "enterprise_id");
  return queryPsqlJson(`
    SELECT json_build_object(
      'image_count', (
        SELECT count(*) FROM product_image
        WHERE product_id = '${productId}'::uuid
          AND enterprise_id = '${enterpriseId}'::uuid
      ),
      'images', COALESCE((
        SELECT json_agg(json_build_object(
          'image_id', pi.id::text,
          'file_asset_id', pi.file_asset_id::text,
          'file_asset_version_id', pi.file_asset_version_id::text,
          'checksum_sha256', pi.checksum_sha256,
          'caption', pi.caption,
          'original_filename', pi.original_filename,
          'version_sha256', fav.sha256
        ) ORDER BY pi.sort_order, pi.created_at)
        FROM product_image pi
        JOIN file_asset_version fav
          ON fav.id = pi.file_asset_version_id AND fav.file_asset_id = pi.file_asset_id
        WHERE pi.product_id = '${productId}'::uuid
          AND pi.enterprise_id = '${enterpriseId}'::uuid
      ), '[]'::json)
    )::text
  `);
}

function dispatchTestScannerCallback(versionId, verdict) {
  assertUuid(versionId, "file_asset_version_id");
  const env = {
    ...process.env,
    NOMI_E2E_SCANNER_TEST_ONLY: "1",
  };
  if (!env.DATABASE_URL && process.env.API_DATABASE_URL) {
    env.DATABASE_URL = process.env.API_DATABASE_URL;
  }
  const output = execFileSync(
    PYTHON_BIN,
    [DISPATCH_SCRIPT, "--version-id", versionId, "--verdict", verdict],
    { cwd: REPO_ROOT, env, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] },
  ).trim();
  assert(output, "Test scanner dispatcher returned no output");
  return JSON.parse(output);
}

async function fillModalFieldByLabel(cdp, modalTitle, fieldLabel, value) {
  const expression = "(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(" + JSON.stringify(modalTitle) + ")); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes(" + JSON.stringify(fieldLabel) + ")); const el = field?.querySelector('input:not([type=file]), textarea'); if (!el) return false; const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set; if (!setter) return false; setter.call(el, " + JSON.stringify(value) + "); el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); return true; })()";
  assert(await cdp.evaluate(expression), `Could not fill modal field: ${modalTitle} / ${fieldLabel}`);
}

async function setModalFileInput(cdp, modalTitle, filePath) {
  const marker = "nomi-e2e-" + randomBytes(6).toString("hex");
  const marked = await cdp.evaluate(`(() => {
    document.querySelectorAll('[data-nomi-e2e-file-input]').forEach((item) => item.removeAttribute('data-nomi-e2e-file-input'));
    const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
    const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(modalTitle)}));
    const input = modal?.querySelector('input[type="file"]');
    if (!input) return false;
    input.setAttribute('data-nomi-e2e-file-input', ${JSON.stringify(marker)});
    return true;
  })()`);
  assert(marked, `Upload file input not found in modal: ${modalTitle}`);
  const { root } = await cdp.send("DOM.getDocument", { depth: -1 });
  const { nodeId } = await cdp.send("DOM.querySelector", {
    nodeId: root.nodeId,
    selector: `input[data-nomi-e2e-file-input="${marker}"]`,
  });
  assert(nodeId, `CDP DOM node not found for file input in modal: ${modalTitle}`);
  await cdp.send("DOM.setFileInputFiles", { files: [filePath], nodeId });
}

/**
 * 记录浏览器内对 `PUT /api/backend/workbench/products/{id}`（基本资料更新）的请求结果。
 * 仅记录阶段、方法、状态码与脱敏后的响应结构（字段名 / 错误码 / 校验字段名），
 * 绝不记录 Authorization、cookie、token 或用户数据。
 */
async function installProductUpdateRecorder(cdp) {
  const installed = await cdp.evaluate(`(() => {
    const state = { requests: [] };
    const originalFetch = window.fetch.bind(window);
    const sanitizeResponse = (body) => {
      if (body === null || body === undefined) return { kind: "empty" };
      if (typeof body !== "object") return { kind: typeof body, length: String(body).length };
      if (Array.isArray(body)) return { kind: "array", length: body.length };
      const keys = Object.keys(body).sort().slice(0, 24);
      const detail = body.detail;
      let error = null;
      if (typeof detail === "string") {
        error = { code: null, message: detail.slice(0, 200) };
      } else if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        error = {
          code: typeof detail.code === "string" ? detail.code.slice(0, 80) : null,
          message: typeof detail.message === "string" ? detail.message.slice(0, 200) : null,
          keys: Object.keys(detail).sort().slice(0, 12),
        };
      } else if (Array.isArray(detail)) {
        error = {
          code: "validation_error",
          fields: detail.map((item) => (
            item && typeof item === "object" && Array.isArray(item.loc) && item.loc.length
              ? String(item.loc[item.loc.length - 1]).slice(0, 60)
              : "unknown"
          )).slice(0, 12),
        };
      }
      return { kind: "object", keys, error };
    };
    window.fetch = async (input, init = {}) => {
      const rawUrl = typeof input === "string" ? input : (input && input.url) || "";
      const method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
      let pathname = "";
      try { pathname = new URL(rawUrl, window.location.origin).pathname; } catch { pathname = ""; }
      const isProductBasicsUpdate = method === "PUT"
        && pathname.startsWith("/api/backend/workbench/products/")
        && pathname.split("/").length === 6;
      if (!isProductBasicsUpdate) return originalFetch(input, init);
      let response;
      try {
        response = await originalFetch(input, init);
      } catch (error) {
        state.requests.push({ stage: "bff", method, productUpdate: true, status: null, networkError: String((error && error.name) || "fetch_failed") });
        throw error;
      }
      let responseBody = null;
      try {
        const text = await response.clone().text();
        try { responseBody = JSON.parse(text); } catch { responseBody = text.slice(0, 120); }
      } catch { responseBody = null; }
      const entry = { stage: "bff", method, productUpdate: true, status: response.status, ok: response.ok, response: sanitizeResponse(responseBody) };
      state.requests.push(entry);
      console.log("[browser] product basics PUT diagnostic", JSON.stringify(entry));
      return response;
    };
    window.__nomiProductUpdateRecorder = state;
    return true;
  })()`);
  assert(installed, "Could not install product update diagnostics recorder");
}

async function chooseSelectOption(cdp, fieldLabel, optionText, modalTitle = "新建产品档案") {
  const openExpression = "(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(" + JSON.stringify(modalTitle) + ")); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes(" + JSON.stringify(fieldLabel) + ")); const select = field?.querySelector('.ant-select:not(.ant-select-disabled)'); if (!select) return false; const target = select.querySelector('.ant-select-content') || select.querySelector('.ant-select-selector') || select; target.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true, view:window})); target.click(); return true; })()";
  const opened = await cdp.evaluate(openExpression);
  if (!opened) {
    const diagnostic = await cdp.evaluate("(() => { const modals = Array.from(document.querySelectorAll('.ant-modal')).map((item) => ({visible: item.getClientRects().length > 0, text: item.innerText.slice(0, 500), fields: Array.from(item.querySelectorAll('.invite-field')).map((field) => ({text: field.innerText, hasSelect: Boolean(field.querySelector('.ant-select-selector')), html: field.outerHTML.slice(0, 1200)}))})); return modals; })()");
    throw new Error("Could not open select for " + fieldLabel + ": " + JSON.stringify(diagnostic));
  }
  let chosen = false;
  try {
    chosen = await waitFor(async () => cdp.evaluate("(() => { const option = Array.from(document.querySelectorAll('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')).find((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(optionText) + ")); if (!option) return false; option.click(); return true; })()"), "select option " + optionText, 10000);
  } catch (error) {
    const diagnostic = await cdp.evaluate("(() => ({url: location.href, visibleDropdowns: Array.from(document.querySelectorAll('.ant-select-dropdown')).filter((item) => item.getClientRects().length > 0).map((item) => item.innerText), visibleSelects: Array.from(document.querySelectorAll('.ant-modal .ant-select')).filter((item) => item.getClientRects().length > 0).map((item) => ({text:item.innerText, html:item.outerHTML.slice(0,1800)}))}))()");
    throw new Error(error.message + "; select diagnostic: " + JSON.stringify(diagnostic));
  }
  assert(chosen, "Could not select option " + optionText);
}

function sqlLiteral(value) {
  return "'" + String(value).replace(/'/g, "''") + "'";
}

function psqlJson(sql) {
  assert(process.env.PSQL_URL || process.env.PSQL_DOCKER_CONTAINER, "PSQL_URL or PSQL_DOCKER_CONTAINER is required for isolated browser fixture access");
  const output = runPsql(sql, {
    env: process.env,
    encoding: "utf8",
  }).trim();
  assert(output, "PostgreSQL fixture query returned no row");
  return JSON.parse(output);
}

function latestUploadedVersion(filename) {
  return psqlJson(`
    SELECT json_build_object(
      'file_asset_id', fav.file_asset_id::text,
      'file_asset_version_id', fav.id::text,
      'attachment_status', CASE
        WHEN ss.file_asset_version_id IS NOT NULL THEN
          CASE ss.availability_status
            WHEN 'available' THEN 'available'
            WHEN 'quarantined' THEN 'quarantined'
            ELSE 'pending_validation'
          END
        ELSE a.attachment_status
      END,
      'scan_status', COALESCE(ss.scan_status, a.scan_status),
      'sha256', fav.sha256
    )::text
    FROM file_asset_version fav
    JOIN file_asset fa ON fa.id = fav.file_asset_id
    LEFT JOIN file_asset_version_scan_state ss
      ON ss.file_asset_version_id = fav.id
    LEFT JOIN LATERAL (
      SELECT a.attachment_status, a.scan_status
      FROM supplier_application_attachment a
      WHERE a.file_asset_version_id = fav.id
        AND a.deleted_at IS NULL
      ORDER BY a.created_at DESC, a.id DESC
      LIMIT 1
    ) a ON TRUE
    WHERE fav.original_name = ${sqlLiteral(filename)}
      AND fa.storage_key LIKE 'enterprise-uploads/%'
    ORDER BY fav.created_at DESC, fav.id DESC
    LIMIT 1;
  `);
}

/**
 * Explicit CI-only scanner fixture for the canonical scan state. The
 * production scanner writes these same columns through the signed callback;
 * this helper never fakes a production scan result outside the disposable
 * browser database.
 */
function setVersionScanState(versionId, scanStatus, availabilityStatus) {
  runPsql(
    `UPDATE file_asset_version_scan_state
     SET scan_status = ${sqlLiteral(scanStatus)},
         availability_status = ${sqlLiteral(availabilityStatus)},
         verified_at = CASE WHEN ${sqlLiteral(scanStatus)} = 'clean' THEN now() ELSE NULL END,
         updated_at = now()
     WHERE file_asset_version_id = ${sqlLiteral(versionId)}::uuid;`,
    { env: process.env, encoding: "utf8" },
  );
}

async function setFileInput(cdp, selector, filePath) {
  await cdp.send("DOM.enable");
  const { root } = await cdp.send("DOM.getDocument", { depth: -1 });
  const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector });
  assert(nodeId, "File input not found: " + selector);
  await cdp.send("DOM.setFileInputFiles", { files: [filePath], nodeId });
}

/** Best-effort cleanup of fixture-owned rows; the CI database itself is disposable. */
function cleanupBrowserFixture(fixture) {
  if (!fixture || (!process.env.PSQL_URL && !process.env.PSQL_DOCKER_CONTAINER)) return;
  const {
    enterprise_id: enterpriseId,
    outsider_enterprise_id: outsiderId,
    outsider_owner_id: outsiderOwnerId,
    third_enterprise_id: thirdId,
    factory_id: factoryId,
    application_id: applicationId,
    outsider_application_id: outsiderApplicationId,
  } = fixture;
  const sql = `
    DO $cleanup$
    DECLARE
      v_asset_ids uuid[];
      v_facility_ids uuid[];
    BEGIN
      PERFORM set_config('lock_timeout', '5s', true);
      SELECT array_agg(DISTINCT fa.id) INTO v_asset_ids
      FROM file_asset fa
      WHERE fa.id IN (
          SELECT file_asset_id FROM supplier_application_attachment
          WHERE application_id IN (
            ${sqlLiteral(applicationId)}::uuid,
            ${sqlLiteral(outsiderApplicationId)}::uuid
          )
        )
        OR fa.owner_enterprise_id IN (
          ${sqlLiteral(enterpriseId)}::uuid,
          ${sqlLiteral(outsiderId)}::uuid,
          ${sqlLiteral(thirdId)}::uuid
        )
        OR fa.id IN (
          SELECT consumed_asset_id FROM upload_session
          WHERE owner_enterprise_id IN (
            ${sqlLiteral(enterpriseId)}::uuid,
            ${sqlLiteral(outsiderId)}::uuid,
            ${sqlLiteral(thirdId)}::uuid
          )
            AND consumed_asset_id IS NOT NULL
        )
        OR fa.id IN (
          SELECT file_asset_id FROM product_image
          WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid
        );

      DELETE FROM upload_session
      WHERE owner_enterprise_id IN (
          ${sqlLiteral(enterpriseId)}::uuid,
          ${sqlLiteral(outsiderId)}::uuid,
          ${sqlLiteral(thirdId)}::uuid
        )
        OR application_id IN (
          ${sqlLiteral(applicationId)}::uuid,
          ${sqlLiteral(outsiderApplicationId)}::uuid
        )
        OR (v_asset_ids IS NOT NULL AND consumed_asset_id = ANY(v_asset_ids));

      DELETE FROM product_image WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid;
      DELETE FROM file_asset_relation
      WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid)
         OR (v_asset_ids IS NOT NULL AND file_asset_id = ANY(v_asset_ids));
      DELETE FROM supplier_attachment_upload_intent
      WHERE application_id IN (
        ${sqlLiteral(applicationId)}::uuid,
        ${sqlLiteral(outsiderApplicationId)}::uuid
      );
      DELETE FROM supplier_attachment_scan_job
      WHERE attachment_id IN (
        SELECT id FROM supplier_application_attachment
        WHERE application_id IN (
          ${sqlLiteral(applicationId)}::uuid,
          ${sqlLiteral(outsiderApplicationId)}::uuid
        )
      )
      OR (v_asset_ids IS NOT NULL AND file_asset_version_id IN (
        SELECT id FROM file_asset_version WHERE file_asset_id = ANY(v_asset_ids)
      ));
      DELETE FROM supplier_application_attachment
      WHERE application_id IN (
        ${sqlLiteral(applicationId)}::uuid,
        ${sqlLiteral(outsiderApplicationId)}::uuid
      );

      IF v_asset_ids IS NOT NULL THEN
        DELETE FROM file_asset_version WHERE file_asset_id = ANY(v_asset_ids);
        DELETE FROM file_asset WHERE id = ANY(v_asset_ids);
      END IF;

      DELETE FROM supplier_application
      WHERE id IN (
        ${sqlLiteral(applicationId)}::uuid,
        ${sqlLiteral(outsiderApplicationId)}::uuid
      );
      DELETE FROM product_variant_specification WHERE variant_id IN (SELECT id FROM product_variant WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid));
      DELETE FROM product_attribute_value WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_price_tier WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_moq WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_variant WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_model WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_material WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_factory_relation WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_gnb_category WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product_enterprise_category WHERE product_id IN (SELECT id FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid);
      DELETE FROM product WHERE enterprise_id = ${sqlLiteral(enterpriseId)}::uuid;
      DELETE FROM enterprise_factory_relation
      WHERE enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid);
      SELECT array_agg(facility_id) INTO v_facility_ids
      FROM factory_profile_facility
      WHERE factory_profile_id = ${sqlLiteral(factoryId)}::uuid;
      DELETE FROM factory_profile_facility WHERE factory_profile_id = ${sqlLiteral(factoryId)}::uuid;
      IF v_facility_ids IS NOT NULL THEN
        DELETE FROM facility WHERE id = ANY(v_facility_ids);
      END IF;
      DELETE FROM factory_profile WHERE id = ${sqlLiteral(factoryId)}::uuid;
      DELETE FROM enterprise_cooperation_relationship
      WHERE initiator_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid)
         OR recipient_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
      DELETE FROM platform_conversation_read_state
      WHERE conversation_id IN (
        SELECT id FROM platform_conversation
        WHERE initiator_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid)
           OR recipient_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid)
      );
      DELETE FROM platform_message
      WHERE conversation_id IN (
        SELECT id FROM platform_conversation
        WHERE initiator_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid)
           OR recipient_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid)
      );
      DELETE FROM platform_conversation_participant
      WHERE conversation_id IN (
        SELECT id FROM platform_conversation
        WHERE initiator_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid)
           OR recipient_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid)
      );
      DELETE FROM platform_conversation
      WHERE initiator_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid)
         OR recipient_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
      DELETE FROM enterprise_partner_bookmark
      WHERE owner_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid)
         OR target_enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
      DELETE FROM enterprise_directory_profile
      WHERE enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
      DELETE FROM enterprise_product_category
      WHERE enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
      DELETE FROM enterprise_membership
      WHERE enterprise_id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
      DELETE FROM user_account
      WHERE id = ${sqlLiteral(outsiderOwnerId)}::uuid
        AND identity_provider = 'nomi_browser_fixture';
      DELETE FROM enterprise
      WHERE id IN (${sqlLiteral(enterpriseId)}::uuid, ${sqlLiteral(outsiderId)}::uuid, ${sqlLiteral(thirdId)}::uuid);
    END
    $cleanup$;
  `;
  try {
    runPsql(sql, {
      env: process.env,
      encoding: "utf8",
    });
  } catch (error) {
    throw new Error("Browser fixture cleanup failed; refusing to report PASS: " + (error?.message || error));
  }
}

async function main() {
  assert(chromePath, `Chrome/Chromium not found; candidates: ${chromeCandidates.join(", ")}`);
  requireDisposableDatabase();
  requireIsolatedStorage();
  await new Promise((resolve, reject) => {
    issuerServer.once("error", reject);
    issuerServer.listen(OIDC_PORT, "127.0.0.1", resolve);
  });

  const profile = mkdtempSync(join(tmpdir(), "nomi-oidc-browser-"));
  let mediaDir;
  const fixtureDir = mkdtempSync(join(tmpdir(), "nomi-oidc-fixtures-"));
  const imageFixturePath = join(fixtureDir, "browser-product.png");
  const imageFixtureBytes = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z5ZkAAAAASUVORK5CYII=",
    "base64",
  );
  writeFileSync(imageFixturePath, imageFixtureBytes);
  const chrome = spawn(chromePath, [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--no-default-browser-check",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "about:blank",
  ], { stdio: "ignore", detached: true });

  let cdp;
  let seeded = null;
  const fixtureStoragePaths = [];
  try {
    const portFile = join(profile, "DevToolsActivePort");
    const devtoolsPort = await waitFor(() => {
      if (!existsSync(portFile)) return null;
      const value = readFileSync(portFile, "utf8").trim().split(/\r?\n/)[0];
      return value ? Number(value) : null;
    }, "Chrome DevTools port");
    const targets = await (await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`)).json();
    const page = targets.find((target) => target.type === "page");
    assert(page?.webSocketDebuggerUrl, "Chrome page target missing");
    cdp = await CDP.connect(page.webSocketDebuggerUrl);
    console.log("[browser] connected to Chromium DevTools");
    await cdp.send("Page.enable");
    await cdp.send("Network.enable");

    await cdp.send("Page.navigate", { url: `${BASE}/login` });
    await waitFor(async () => (await cdp.evaluate("document.readyState")) === "complete", "NOMI login page");
    console.log("[browser] NOMI login page loaded");
    const loginControl = await waitFor(
      async () => cdp.evaluate(`(() => {
        const anchor = Array.from(document.querySelectorAll("a")).find((item) => item.getAttribute("href") === "/api/auth/login");
        const button = Array.from(document.querySelectorAll("button")).find((item) => item.innerText.includes("使用企业账号登录"));
        return Boolean(anchor || button);
      })()`),
      "hydrated OIDC login control",
    );
    assert(loginControl, "Login page did not render an OIDC login control");
    const clickedControl = await cdp.evaluate(`(() => {
      const anchor = Array.from(document.querySelectorAll("a")).find((item) => item.getAttribute("href") === "/api/auth/login");
      if (anchor) { anchor.click(); return "anchor"; }
      const button = Array.from(document.querySelectorAll("button")).find((item) => item.innerText.includes("使用企业账号登录"));
      return button ? "button" : null;
    })()`);
    assert(clickedControl, "Unable to activate OIDC login control");
    if (clickedControl === "button") {
      // The fallback is a non-link control; navigate once after confirming the UI control exists.
      await cdp.evaluate("window.location.assign('/api/auth/login')");
    }
    console.log("[browser] login control activated", clickedControl, "; waiting for callback");
    try {
      await waitFor(async () => {
        const current = await cdp.evaluate("window.location.href");
        return current.startsWith(`${BASE}/workbench`);
      }, "OIDC callback and redirect to workbench", 45000);
    } catch (error) {
      const currentUrl = await cdp.evaluate("window.location.href").catch((detail) => String(detail));
      const pageText = await cdp.evaluate("document.body.innerText").catch((detail) => String(detail));
      const cookies = await cdp.send("Network.getAllCookies").catch((detail) => ({ error: String(detail) }));
      console.error("[browser] callback diagnostic", {
        currentUrl,
        pageText,
        cookies: cookies.cookies?.map(({ name, domain, path, secure, httpOnly, sameSite }) => ({ name, domain, path, secure, httpOnly, sameSite })),
        issuerEvents,
      });
      throw error;
    }
    console.log("[browser] OIDC callback redirected to workbench");

    const session = await waitFor(async () => {
      const value = await cdp.evaluate(
        "(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()",
      );
      return value?.body?.authenticated ? value : null;
    }, "authenticated BFF session");
    assert(session.status === 200, "BFF session did not return HTTP 200");
    assert(session.body.account?.email === TEST_EMAIL, "Unexpected account returned by BFF session");
    console.log("[browser] BFF session authenticated via FastAPI");

    const organizations = await cdp.evaluate(
      "(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()",
    );
    assert(organizations.status === 200, `BFF -> FastAPI organizations returned ${organizations.status}`);
    assert(Array.isArray(organizations.body.items), "Organizations response has no items array");
    assert(organizations.body.items.length === 0, "Fresh browser account unexpectedly already belongs to an enterprise");
    console.log("[browser] BFF proxy returned organizations from FastAPI");

    // Exercise the real no-membership/no-invitation entry point before seeding
    // any enterprise. Opening the enrollment route must not create membership.
    const identityDiagnostics = runPsql(
      "SELECT json_build_object('accounts', (SELECT json_agg(json_build_object('identity_provider', identity_provider, 'subject_id', subject_id, 'email', email)) FROM user_account WHERE lower(email) = lower('" + TEST_EMAIL + "')), 'platform_assignments', (SELECT count(*) FROM user_platform_role WHERE user_account_id IN (SELECT id FROM user_account WHERE lower(email) = lower('" + TEST_EMAIL + "'))))::text",
      { env: process.env, encoding: "utf8" },
    ).trim();
    console.log("[browser] identity authorization fixture", identityDiagnostics);
    try {
      await waitFor(async () => cdp.evaluate(
        "Array.from(document.querySelectorAll('button')).some((item) => item.getClientRects().length > 0 && item.innerText.trim() === '申请企业入驻')"
      ), "self-service enterprise enrollment entry");
    } catch (error) {
      const diagnostic = await cdp.evaluate("({url: window.location.href, text: document.body.innerText, buttons: Array.from(document.querySelectorAll('button')).filter((item) => item.getClientRects().length > 0).map((item) => item.innerText.trim())})");
      console.error("[browser] enrollment entry diagnostic", JSON.stringify(diagnostic));
      throw error;
    }
    await clickButtonText(cdp, "申请企业入驻");
    await waitFor(async () => cdp.evaluate(
      "window.location.pathname === '/enroll' && document.body.innerText.includes('供应商入库申请')"
    ), "enterprise enrollment page");
    const organizationsAfterEntry = await cdp.evaluate(
      "(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()"
    );
    assert(organizationsAfterEntry.status === 200, "Organizations endpoint failed after opening enrollment");
    assert(organizationsAfterEntry.body.items.length === 0, "Opening enrollment unexpectedly created an enterprise membership");
    await cdp.evaluate("window.location.assign('/workbench')");
    await waitFor(async () => cdp.evaluate("window.location.pathname === '/workbench'"), "return to empty workbench");

    seeded = seedBrowserEnterprise(session.body.account.id);
    fixtureStoragePaths.push(
      writeBrowserStorageFixture(seeded.file_storage_key, "browser-e2e-file"),
      writeBrowserStorageFixture(seeded.restricted_file_storage_key, "restricted-file"),
    );
    const refreshedOrganizations = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(refreshedOrganizations.status === 200, "Could not refresh organizations after isolated fixture seeding");
    assert(refreshedOrganizations.body.items.some((item) => item.enterprise_id === seeded.enterprise_id), "Seeded enterprise was not visible through organizations BFF");
    const seededFactories = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/factories?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(seededFactories.status === 200, "Factory list BFF returned " + seededFactories.status);
    assert(seededFactories.body.items.some((item) => item.factory_id === seeded.factory_id), "Seeded factory missing from factory list: " + JSON.stringify(seededFactories.body.items));
    await cdp.evaluate("sessionStorage.setItem('nomi:selected-enterprise', " + JSON.stringify(seeded.enterprise_id) + "); window.location.assign('/workbench/products');");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('产品中心')"), "product center page");

    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('button')).some((item) => item.getClientRects().length > 0 && item.innerText.trim() === '新建产品')"), "new product button");
    await clickButtonText(cdp, "新建产品");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('新建产品档案'))"), "new product modal");
    const productName = "NOMI Browser Product " + randomBytes(4).toString("hex");
    const setCreateName = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('新建产品档案')); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes('产品名称')); const input = field?.querySelector('input'); if (!input) return false; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, " + JSON.stringify(productName) + "); input.dispatchEvent(new Event('input',{bubbles:true})); input.dispatchEvent(new Event('change',{bubbles:true})); return true; })()";
    assert(await cdp.evaluate(setCreateName), "Product name field was not available");
    // Give the product an enterprise custom category so the later "edit basics"
    // step is a real save instead of hitting the base build's category gate
    // (the product catalogue must not be edited without any category).
    const categoryName = "NOMI Browser Category " + productName.slice(-8);
    const setCreateCategory = "(() => { const input = document.querySelector('#create-category-legacy'); if (!input) return false; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, " + JSON.stringify(categoryName) + "); input.dispatchEvent(new Event('input',{bubbles:true})); input.dispatchEvent(new Event('change',{bubbles:true})); return true; })()";
    assert(await cdp.evaluate(setCreateCategory), "Enterprise custom category field was not available");
    await chooseSelectOption(cdp, "实际生产工厂", "NOMI Browser E2E Factory");
    await chooseSelectOption(cdp, "产品生产关系", "企业自行生产");
    await clickButtonText(cdp, "创建产品", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes(" + JSON.stringify(productName) + ")"), "created product detail");

    const productList = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(productList.status === 200, "Product list returned " + productList.status);
    const product = productList.body.items.find((item) => item.product_name === productName);
    assert(product?.product_id, "Created product was not persisted in product list");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-drawer')).some((item) => item.innerText.includes('编辑型号与规格'))"), "product detail actions");
    await clickButtonText(cdp, "编辑型号与规格", ".ant-drawer");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑型号与规格'))"), "model editor");
    await clickButtonText(cdp, "添加型号", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.querySelectorAll('.ant-modal .model-editor').length === 1"), "new model draft");
    await fillInput(cdp, ".ant-modal .model-editor .form-grid-two .invite-field:nth-child(1) input", "BROWSER-MODEL-01");
    await fillInput(cdp, ".ant-modal .model-editor .form-grid-two .invite-field:nth-child(2) input", "Browser Model");
    await clickButtonText(cdp, "添加规格组合", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.querySelectorAll('.ant-modal .variant-editor').length === 1"), "new variant draft");
    await fillInput(cdp, ".ant-modal .variant-editor .form-grid-two .invite-field:nth-child(1) input", "BROWSER-VARIANT-10");
    await fillInput(cdp, ".ant-modal .variant-editor .form-grid-two .invite-field:nth-child(2) input", "10 mm");
    await clickButtonText(cdp, "添加参数", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.querySelector('.ant-modal input[placeholder=\"参数名称\"]') !== null"), "specification row");
    await fillInput(cdp, ".ant-modal input[placeholder=\"参数名称\"]", "Inner diameter");
    await fillInput(cdp, ".ant-modal input[placeholder=\"参数值\"]", "10");
    await fillInput(cdp, ".ant-modal input[placeholder=\"单位\"]", "mm");
    await clickButtonText(cdp, "保存型号与规格", ".ant-modal");
    try {
      // Ant Design's success toast is transient and may disappear before the
      // next CDP round-trip. Treat the editor closing as the UI transition;
      // the authenticated API read-back below is the persistence assertion.
      await waitFor(async () => cdp.evaluate("!Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑型号与规格') && item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden')"), "model editor visibly closed");
    } catch (error) {
      const diagnostic = await cdp.evaluate("(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('编辑型号与规格') && visible(item)); return { bodyText: document.body.innerText.slice(-5000), messages: Array.from(document.querySelectorAll('.ant-message-notice-content')).filter(visible).map((item) => item.innerText), alerts: Array.from(document.querySelectorAll('.ant-alert')).filter(visible).map((item) => item.innerText), modalText: modal?.innerText || null, buttons: Array.from(modal?.querySelectorAll('button') || []).filter(visible).map((item) => ({text:item.innerText, disabled:item.disabled, loading:item.className.includes('loading')})) }; })()");
      throw new Error(error.message + "; model-save diagnostic=" + JSON.stringify(diagnostic));
    }
    const detailUrl = "/api/backend/workbench/products/" + product.product_id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id);
    const savedStructure = await cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(detailUrl) + ", {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(savedStructure.status === 200, "Saved product detail could not be read back");
    assert(savedStructure.body.models?.[0]?.model_code === "BROWSER-MODEL-01", "Model code was not persisted");
    assert(savedStructure.body.models?.[0]?.variants?.[0]?.variant_code === "BROWSER-VARIANT-10", "Variant code was not persisted");
    assert(savedStructure.body.models?.[0]?.variants?.[0]?.specifications?.[0]?.attribute_value === "10", "Variant specification was not persisted");

    await clickButtonText(cdp, "编辑基本资料", ".ant-drawer");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑产品基本资料') && item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden')"), "edit product modal visibly opened");
    const updatedProductName = productName + " Updated";
    const setUpdatedName = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('编辑产品基本资料')); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes('产品名称')); const input = field?.querySelector('input'); if (!input) return false; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, " + JSON.stringify(updatedProductName) + "); input.dispatchEvent(new Event('input',{bubbles:true})); input.dispatchEvent(new Event('change',{bubbles:true})); return true; })()";
    assert(await cdp.evaluate(setUpdatedName), "Product edit name field was not available");
    await cdp.evaluate("(() => { window.__nomiMutations = []; const original = window.fetch; window.fetch = async (...args) => { const response = await original(...args); const method = String(args[1]?.method || 'GET').toUpperCase(); if (method !== 'GET') { let body = null; try { body = await response.clone().text(); } catch {} window.__nomiMutations.push({url: String(args[0]), method, status: response.status, requestBody: typeof args[1]?.body === 'string' ? args[1].body : null, body}); } return response; }; return true; })()");
    await installProductUpdateRecorder(cdp);
    await clickButtonText(cdp, "保存", ".ant-modal");
    // Regression: an uncategorized product (allowed at creation) must still be
    // editable. The old gate required a NOMI/custom category here and silently
    // refused to send the update, leaving the modal open forever.
    await waitFor(async () => cdp.evaluate("!Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑产品基本资料') && item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden')"), "edit product modal closed after save");
    const productUpdateRequest = await cdp.evaluate("window.__nomiMutations.find((item) => item.method === 'PUT' && item.url.includes('/api/backend/workbench/products/" + product.product_id + "'))");
    assert(productUpdateRequest?.status === 200, "Product basics PUT was not sent successfully: " + JSON.stringify(productUpdateRequest));
    const productUpdatePayload = JSON.parse(productUpdateRequest.requestBody || "{}");
    assert(productUpdatePayload.enterprise_id === seeded.enterprise_id, "Product basics PUT used the wrong enterprise scope: " + JSON.stringify(productUpdatePayload));
    assert(productUpdatePayload.product_name === updatedProductName, "Product basics PUT request body did not contain the updated name");
    assert(JSON.parse(productUpdateRequest.body).product_name === updatedProductName, "Product basics PUT response did not contain the updated name");
    const updatedDetail = await waitFor(async () => cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(detailUrl) + ", {cache:'no-store'}); if (!r.ok) return null; const body = await r.json(); return body.product_name === " + JSON.stringify(updatedProductName) + " ? body : null; })()"), "updated product persisted").catch(async (error) => {
      // 脱敏诊断：定位失败阶段（前端校验未发请求 / BFF 非 2xx / 已 2xx 但读回未变更）。
      const diagnostic = await cdp.evaluate("(async () => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('编辑产品基本资料') && visible(item)); const state = { productUpdateRequests: (window.__nomiProductUpdateRecorder && window.__nomiProductUpdateRecorder.requests) || [], editModalVisible: Boolean(modal), visibleMessages: Array.from(document.querySelectorAll('.ant-message-notice-content')).filter(visible).map((item) => item.innerText.trim().slice(0, 160)), visibleAlerts: Array.from(document.querySelectorAll('.ant-alert')).filter(visible).map((item) => item.innerText.trim().slice(0, 160)) }; const r = await fetch(" + JSON.stringify(detailUrl) + ", {cache:'no-store'}); let body = null; try { body = await r.json(); } catch {} state.detailReadbackStatus = r.status; state.detailReadbackKeys = body && typeof body === 'object' ? Object.keys(body).sort().slice(0, 24) : []; state.updatedNamePersisted = Boolean(body && body.product_name === " + JSON.stringify(updatedProductName) + "); return state; })()");
      throw new Error(error.message + "; product-update diagnostic=" + JSON.stringify(diagnostic));
    });
    assert(updatedDetail.models?.[0]?.variants?.[0]?.specifications?.[0]?.attribute_value === "10", "Product update unexpectedly lost model specifications");
    const recordedProductUpdates = await cdp.evaluate("(window.__nomiProductUpdateRecorder && window.__nomiProductUpdateRecorder.requests) || []");
    console.log("[browser] product basics PUT diagnostic", JSON.stringify(recordedProductUpdates));
    assert(recordedProductUpdates.some((entry) => entry.method === "PUT" && entry.status === 200 && entry.ok === true), "Product basics update was not observed as an HTTP 200 PUT through the BFF");

    // --- Issue #52: real workbench UI file-picker upload + production scan callback E2E ---
    // Primary actions are real DOM clicks and CDP DOM.setFileInputFiles on the
    // rendered upload modal. DevTools Fetch interception pauses only the
    // UI-issued POST .../images bind request so the test-only scanner provider
    // can claim the production scan job and deliver a signed callback through
    // the real FastAPI callback route before the UI's bind request is allowed
    // to reach the backend. No test code calls the bind/upload API directly;
    // all uploaded/scan/bind states are produced by the production API path.
    const scannerProviderId = (process.env.SUPPLIER_SCANNER_PROVIDER_ID || "").trim();
    assert(scannerProviderId && scannerProviderId.toLowerCase() !== "unavailable", "SUPPLIER_SCANNER_PROVIDER_ID must be configured for the media UI E2E");
    mediaDir = mkdtempSync(join(tmpdir(), "nomi-media-ui-"));
    const mediaFixtures = [
      {
        verdict: "clean",
        fileName: "browser-clean.png",
        caption: "UI-CLEAN-CAPTION",
        bytes: makePng(220, 40, 40),
        expectedMessage: null,
      },
      {
        verdict: "error",
        fileName: "browser-error.png",
        caption: "UI-ERROR-CAPTION",
        bytes: makePng(40, 80, 220),
        expectedMessage: "无法确认图片的安全扫描状态",
      },
      {
        verdict: "malicious",
        fileName: "browser-malicious.png",
        caption: "UI-MALICIOUS-CAPTION",
        bytes: makePng(40, 200, 70),
        expectedMessage: "图片已被安全扫描隔离",
      },
    ];
    for (const fixture of mediaFixtures) {
      fixture.path = join(mediaDir, fixture.fileName);
      fixture.sha256 = createHash("sha256").update(fixture.bytes).digest("hex");
      writeFileSync(fixture.path, fixture.bytes);
    }
    const cleanFixture = mediaFixtures[0];
    const productImagesPath = `/api/backend/workbench/products/${product.product_id}/images`;
    const uploadContentPathPattern = /^\/api\/backend\/workbench\/upload-sessions\/[^/]+\/content$/;
    const uploadModalTitle = "上传产品图片";

    const mediaNetwork = [];
    cdp.on("Network.requestWillBeSent", ({ requestId, request }) => {
      try {
        const url = new URL(request.url);
        if (url.pathname.startsWith("/api/backend/")) {
          mediaNetwork.push({
            requestId,
            method: request.method,
            path: url.pathname,
            status: null,
            postData: request.postData || null,
          });
        }
      } catch {
        // Ignore non-URL or browser-internal requests.
      }
    });
    cdp.on("Network.responseReceived", ({ requestId, response }) => {
      const record = mediaNetwork.find((item) => item.requestId === requestId);
      if (record) record.status = response.status;
    });

    const pausedBinds = [];
    cdp.on("Fetch.requestPaused", (params) => {
      const request = params.request || {};
      let pathname = "";
      try {
        pathname = new URL(request.url).pathname;
      } catch {
        pathname = "";
      }
      const isBind = request.method === "POST" && /^\/api\/backend\/workbench\/products\/[^/]+\/images$/.test(pathname);
      if (!isBind) {
        cdp.send("Fetch.continueRequest", { requestId: params.requestId }).catch(() => {});
        return;
      }
      pausedBinds.push({
        requestId: params.requestId,
        method: request.method,
        pathname,
        postData: request.postData || "",
      });
    });
    await cdp.send("DOM.enable");
    await cdp.send("Fetch.enable", {
      patterns: [{ urlPattern: "*api/backend/workbench/products/*/images*", requestStage: "Request" }],
    });

    async function uploadModalOpen() {
      return cdp.evaluate(`(() => {
        const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
        return Array.from(document.querySelectorAll('.ant-modal')).some((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
      })()`);
    }

    async function ensureUploadModalOpen() {
      if (await uploadModalOpen()) return;
      await clickButtonText(cdp, "上传图片", ".ant-drawer");
      await waitFor(async () => cdp.evaluate(`(() => {
        const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
        const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
        return Boolean(modal);
      })()`), "upload product image modal");
      const hasApplicationField = await cdp.evaluate(`(() => {
        const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
        const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
        return Array.from(modal?.querySelectorAll('.invite-field') || []).some((item) => item.innerText.includes('关联供应商申请'));
      })()`);
      assert(hasApplicationField === false, "Product image upload modal must not require a supplier application");
    }

    async function runUiMediaUpload(fixture) {
      const networkStart = mediaNetwork.length;
      await ensureUploadModalOpen();
      await fillModalFieldByLabel(cdp, uploadModalTitle, "图片说明", fixture.caption);
      await setModalFileInput(cdp, uploadModalTitle, fixture.path);
      await waitFor(async () => cdp.evaluate(`(() => {
        const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
        const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
        return Boolean(modal && modal.innerText.includes(${JSON.stringify(fixture.fileName)}));
      })()`), `selected file name rendered for ${fixture.fileName}`);

      const beforeUi = await cdp.evaluate(`(() => {
        const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
        const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
        return {
          modalOpen: Boolean(modal),
          imageCount: document.querySelectorAll('.product-image-grid img').length,
          itemCount: document.querySelectorAll('.product-image-grid .product-image-item').length,
        };
      })()`);
      assert(beforeUi.modalOpen, "Upload modal was not visible before submitting");
      await clickButtonText(cdp, "上传并绑定", ".ant-modal");

      let paused;
      try {
        paused = await waitFor(async () => pausedBinds.shift() || null, "paused UI product image bind request", 20000);
      } catch (error) {
        const pageState = await cdp.evaluate(`(() => {
          const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
          const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
          return {
            modalOpen: Boolean(modal),
            modalText: modal?.innerText?.slice(0, 1200) || null,
            messages: Array.from(document.querySelectorAll('.ant-message-notice-content')).filter(visible).map((item) => item.innerText.slice(0, 200)),
          };
        })()`).catch(() => null);
        throw new Error(error.message + "; media-upload diagnostic=" + JSON.stringify({ pageState, network: mediaNetwork.slice(networkStart).slice(-12) }));
      }
      assert(paused.pathname === productImagesPath, "Unexpected paused bind path: " + paused.pathname);
      const bindPayload = JSON.parse(paused.postData || "{}");
      const versionId = bindPayload.file_asset_version_id;
      const assetId = bindPayload.file_asset_id;
      assertUuid(versionId, "bind payload file_asset_version_id");
      assertUuid(assetId, "bind payload file_asset_id");
      assert(Number.isInteger(bindPayload.sort_order), "Bind payload missing sort_order");

      await waitFor(async () => {
        const slice = mediaNetwork.slice(networkStart);
        const intent = slice.find((item) => item.method === "POST" && item.path === `${productImagesPath}/upload-intents`);
        const upload = slice.find((item) => item.method === "POST" && uploadContentPathPattern.test(item.path));
        return Boolean(intent?.status === 201 && upload?.status === 201);
      }, "UI generic upload-intent and upload content HTTP 201", 10000);

      const stateBefore = readMediaScanState(versionId);
      assert(stateBefore.attachment_status === "pending_validation", `Expected pending_validation before callback, got ${stateBefore.attachment_status}`);
      assert(stateBefore.scan_status === "pending", `Expected pending scan before callback, got ${stateBefore.scan_status}`);
      assert(stateBefore.availability_status === "unavailable", `Expected unavailable before callback, got ${stateBefore.availability_status}`);
      assert(stateBefore.verified_at_present === false, "Attachment must not have verified_at before a clean callback");
      assert(stateBefore.job_status === "queued", `Expected queued scan job before claim, got ${stateBefore.job_status}`);
      assert(stateBefore.job_provider_id === scannerProviderId, "Scan job provider does not match the configured test scanner provider");
      assert(stateBefore.attachment_sha256 === fixture.sha256, "Server-side attachment SHA-256 does not match the uploaded file");
      assert(beforeUi.imageCount === (fixture.verdict === "clean" ? 0 : 1), "Unexpected product image count before clean callback");
      const uiWhileBindPaused = await cdp.evaluate("document.querySelectorAll('.product-image-grid img').length");
      assert(uiWhileBindPaused === beforeUi.imageCount, "Image became visible before the signed scan callback");

      const dispatched = dispatchTestScannerCallback(versionId, fixture.verdict);
      assert(dispatched.status === 200, `Signed scanner callback returned HTTP ${dispatched.status}`);
      assert(dispatched.response?.accepted === true && dispatched.response?.duplicate === false, "Unexpected scanner callback response: " + JSON.stringify(dispatched.response));
      assert(dispatched.response?.verdict === fixture.verdict, "Scanner callback verdict mismatch");
      assert(dispatched.file_asset_version_id === versionId && dispatched.job_id, "Dispatcher target mismatch");

      const stateAfter = readMediaScanState(versionId);
      const expectedStates = {
        clean: { attachment_status: "available", scan_status: "clean", availability_status: "available", verified_at_present: true, job_status: "clean", job_verdict: "clean", job_failure_code: null },
        error: { attachment_status: "pending_validation", scan_status: "error", availability_status: "unavailable", verified_at_present: false, job_status: "error", job_verdict: "error", job_failure_code: "e2e_simulated_error" },
        malicious: { attachment_status: "quarantined", scan_status: "infected", availability_status: "quarantined", verified_at_present: false, job_status: "infected", job_verdict: "malicious", job_failure_code: "e2e_simulated_malware" },
      }[fixture.verdict];
      for (const [key, expected] of Object.entries(expectedStates)) {
        assert(stateAfter[key] === expected, `After ${fixture.verdict} callback expected ${key}=${expected}, got ${stateAfter[key]}`);
      }
      assert(stateAfter.job_callback_event_id_present === true, "Scan job did not record the signed callback event");
      const uiAfterCallbackBeforeRelease = await cdp.evaluate("document.querySelectorAll('.product-image-grid img').length");
      assert(uiAfterCallbackBeforeRelease === beforeUi.imageCount, "UI changed before the UI bind request was allowed to complete");

      await cdp.send("Fetch.continueRequest", { requestId: paused.requestId });
      const bindResponse = await waitFor(async () => {
        const record = mediaNetwork.slice(networkStart).find((item) => item.method === "POST" && item.path === productImagesPath && item.status !== null);
        return record || null;
      }, `UI bind response for ${fixture.verdict}`, 10000);

      if (fixture.verdict === "clean") {
        assert(bindResponse.status === 201, `Clean UI bind expected HTTP 201, got ${bindResponse.status}`);
        await waitFor(async () => !(await uploadModalOpen()), "upload modal closed after clean bind");
        const rendered = await waitFor(async () => cdp.evaluate(`(() => {
          const grid = document.querySelector('.product-image-grid');
          const images = Array.from(grid?.querySelectorAll('img') || []);
          if (images.length !== 1) return null;
          const image = images[0];
          if (!image.complete || image.naturalWidth <= 0) return null;
          const item = image.closest('.product-image-item');
          return {
            count: images.length,
            alt: image.alt,
            naturalWidth: image.naturalWidth,
            itemText: item?.innerText || '',
            src: image.getAttribute('src') || '',
          };
        })()`), "clean image rendered in product UI", 15000);
        assert(rendered.count === 1 && rendered.naturalWidth > 0, "Clean image did not render in product UI");
        assert(rendered.alt === fixture.caption && rendered.itemText.includes(fixture.caption), "Clean image caption is not rendered in product UI");
        assert(rendered.src.includes(`/images/`) && rendered.src.includes(`/content?enterprise_id=`), "Unexpected rendered product image source");

        const contentCheck = await cdp.evaluate(`(async () => {
          const response = await fetch(${JSON.stringify(rendered.src)}, {cache: 'no-store'});
          const buffer = await response.arrayBuffer();
          const digest = await crypto.subtle.digest('SHA-256', buffer);
          const sha256 = Array.from(new Uint8Array(digest)).map((byte) => byte.toString(16).padStart(2, '0')).join('');
          return {
            status: response.status,
            bytes: buffer.byteLength,
            sha256,
            contentType: response.headers.get('content-type'),
            cacheControl: response.headers.get('cache-control'),
          };
        })()`);
        assert(contentCheck.status === 200, `Rendered image content returned HTTP ${contentCheck.status}`);
        assert(contentCheck.bytes === fixture.bytes.length, "Rendered image content byte length mismatch");
        assert(contentCheck.sha256 === fixture.sha256, "Rendered image content SHA-256 mismatch");
        assert(String(contentCheck.contentType || "").includes("image/png"), "Rendered image content-type mismatch");
        assert(String(contentCheck.cacheControl || "").toLowerCase().includes("no-store"), "Product image content must be no-store");

        const listReadback = await cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(productImagesPath + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id)) + ", {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
        assert(listReadback.status === 200, `Product image list readback returned ${listReadback.status}`);
        assert(Array.isArray(listReadback.body.items) && listReadback.body.items.length === 1, "Product image list readback expected exactly one image");
        const listedImage = listReadback.body.items[0];
        assert(listedImage.checksum_sha256 === fixture.sha256, "Product image list checksum does not match uploaded SHA-256");
        assert(listedImage.caption === fixture.caption, "Product image list caption mismatch");
        const cleanImageId = listedImage.image_id;
        assertUuid(cleanImageId, "clean image_id");

        const productMediaState = readProductMediaState(product.product_id, seeded.enterprise_id);
        assert(productMediaState.image_count === 1 && productMediaState.images.length === 1, "PostgreSQL product_image readback expected exactly one row");
        assert(productMediaState.images[0].image_id === cleanImageId, "PostgreSQL product image ID mismatch");
        assert(productMediaState.images[0].checksum_sha256 === fixture.sha256 && productMediaState.images[0].version_sha256 === fixture.sha256, "PostgreSQL checksum/version SHA-256 mismatch");
        assert(productMediaState.images[0].caption === fixture.caption, "PostgreSQL image caption mismatch");

        const cleanNetwork = mediaNetwork.slice(networkStart);
        const cleanIntent = cleanNetwork.find((item) => item.method === "POST" && item.path === `${productImagesPath}/upload-intents` && item.status === 201);
        assert(cleanIntent, "UI upload-intent HTTP 201 was not observed");
        const cleanIntentBody = JSON.parse(cleanIntent.postData || "{}");
        assert(cleanIntentBody.enterprise_id === seeded.enterprise_id, "UI upload intent enterprise mismatch: " + JSON.stringify(cleanIntentBody));
        assert(!("application_id" in cleanIntentBody), "UI generic upload intent must not include application_id: " + JSON.stringify(cleanIntentBody));
        assert(cleanNetwork.some((item) => item.method === "POST" && uploadContentPathPattern.test(item.path) && item.status === 201), "UI generic upload content HTTP 201 was not observed");
        assert(cleanNetwork.some((item) => item.method === "POST" && item.path === productImagesPath && item.status === 201), "UI clean bind HTTP 201 was not observed");
        console.log("[browser] clean UI upload -> scan callback -> render/checksum verified", JSON.stringify({ imageId: cleanImageId, sha256: fixture.sha256, contentType: contentCheck.contentType }));
        return { verdict: fixture.verdict, versionId, assetId, imageId: cleanImageId, attachmentStatus: stateAfter.attachment_status, scanStatus: stateAfter.scan_status, jobStatus: stateAfter.job_status, checksumVerified: true };
      }

      assert(bindResponse.status === 409, `Negative ${fixture.verdict} UI bind expected HTTP 409, got ${bindResponse.status}`);
      try {
        await waitFor(async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-message-notice')).some((item) => item.getClientRects().length > 0 && item.innerText.includes(${JSON.stringify(fixture.expectedMessage)}))`), `UI negative scan message for ${fixture.verdict}`, 8000);
      } catch (error) {
        const messageDiagnostic = await cdp.evaluate(`(() => {
          const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
          const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
          return {
            messages: Array.from(document.querySelectorAll('.ant-message-notice, .ant-message')).map((item) => ({cls: item.className, text: item.innerText.slice(0, 300)})),
            modalText: modal?.innerText?.slice(0, 1000) || null,
          };
        })()`);
        throw new Error(error.message + "; negative-message diagnostic=" + JSON.stringify(messageDiagnostic));
      }
      const negativeUi = await cdp.evaluate(`(() => {
        const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';
        const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => visible(item) && item.innerText.includes(${JSON.stringify(uploadModalTitle)}));
        const grid = document.querySelector('.product-image-grid');
        return {
          modalOpen: Boolean(modal),
          imageCount: document.querySelectorAll('.product-image-grid img').length,
          itemCount: document.querySelectorAll('.product-image-grid .product-image-item').length,
          gridText: grid?.innerText || '',
        };
      })()`);
      assert(negativeUi.modalOpen, "Upload modal should remain open after a negative scan bind failure");
      assert(negativeUi.imageCount === 1 && negativeUi.itemCount === 1, "Negative verdict image must not render in the product UI");
      assert(!negativeUi.gridText.includes(fixture.caption) && !negativeUi.gridText.includes(fixture.fileName), "Negative verdict image caption/filename leaked into the product UI grid");
      const productMediaState = readProductMediaState(product.product_id, seeded.enterprise_id);
      assert(productMediaState.image_count === 1 && productMediaState.images.length === 1, "Negative verdict image was persisted as a product_image");
      assert(productMediaState.images[0].checksum_sha256 === cleanFixture.sha256, "Clean product image changed after negative verdict attempt");
      console.log("[browser] negative UI scan path verified", JSON.stringify({ verdict: fixture.verdict, bindStatus: bindResponse.status, attachmentStatus: stateAfter.attachment_status, scanStatus: stateAfter.scan_status, renderedImages: negativeUi.imageCount }));
      return { verdict: fixture.verdict, versionId, assetId, bindStatus: bindResponse.status, attachmentStatus: stateAfter.attachment_status, scanStatus: stateAfter.scan_status, jobStatus: stateAfter.job_status, renderedImages: negativeUi.imageCount };
    }

    const mediaEvidence = [];
    for (const fixture of mediaFixtures) {
      mediaEvidence.push(await runUiMediaUpload(fixture));
    }
    const cleanEvidence = mediaEvidence[0];
    const cleanImageId = cleanEvidence.imageId;
    assertUuid(cleanImageId, "cleanImageId");

    const crossEnterpriseMedia = await cdp.evaluate(`(async () => {
      const base = ${JSON.stringify(productImagesPath)};
      const query = "?enterprise_id=" + encodeURIComponent(${JSON.stringify(seeded.outsider_enterprise_id)});
      const list = await fetch(base + query, {cache: "no-store"});
      const content = await fetch(base + "/" + ${JSON.stringify(cleanImageId)} + "/content" + query, {cache: "no-store"});
      const intent = await fetch(base + "/upload-intents", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          enterprise_id: ${JSON.stringify(seeded.outsider_enterprise_id)},
          filename: "outsider.png",
          mime_type: "image/png",
          size_bytes: ${cleanFixture.bytes.length},
        }),
      });
      return { list: list.status, content: content.status, intent: intent.status };
    })()`);
    assert([403, 404].includes(crossEnterpriseMedia.list), `Cross-enterprise viewer product image list should be denied, got ${crossEnterpriseMedia.list}`);
    assert([403, 404].includes(crossEnterpriseMedia.content), `Cross-enterprise viewer product image content should be denied, got ${crossEnterpriseMedia.content}`);
    assert([403, 404].includes(crossEnterpriseMedia.intent), `Cross-enterprise viewer product image upload-intent should be denied, got ${crossEnterpriseMedia.intent}`);
    const finalProductMediaState = readProductMediaState(product.product_id, seeded.enterprise_id);
    assert(finalProductMediaState.image_count === 1 && finalProductMediaState.images.length === 1, "Product image state changed after denied cross-enterprise media attempts");
    await cdp.send("Fetch.disable");
    console.log("[browser] product workbench media UI upload/scan/checksum and negative paths passed");
    await closeVisibleModal(cdp, "上传产品图片");

    // --- Product image: real browser upload -> scan gate -> bind -> read back ---
    const imageFilename = "browser-product.png";
    await clickButtonText(cdp, "上传图片", ".ant-drawer");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('上传产品图片') && item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden')"), "product image modal");
    assert(await cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal .invite-field')).some((item) => item.innerText.includes('关联供应商申请'))") === false, "Product image upload modal must not require a supplier application");
    await setFileInput(cdp, ".ant-modal input[type=file]", imageFixturePath);
    await clickButtonText(cdp, "上传并绑定", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('等待安全扫描')"), "pending image binding rejected");
    const pendingAttachment = latestUploadedVersion(imageFilename);
    assert(pendingAttachment.scan_status === "pending", "Uploaded image should start in pending scan state");
    console.log("[browser] image upload created pending version scan state", pendingAttachment.file_asset_version_id);

    const imageBindUrl = "/api/backend/workbench/products/" + product.product_id + "/images";
    const bindImage = (assetId, versionId) => cdp.evaluate(
      "(async () => { const r = await fetch(" + JSON.stringify(imageBindUrl) + ", {method:'POST', headers:{'Content-Type':'application/json'}, cache:'no-store', body: JSON.stringify({enterprise_id:" + JSON.stringify(seeded.enterprise_id) + ", file_asset_id:" + JSON.stringify(assetId) + ", file_asset_version_id:" + JSON.stringify(versionId) + ", caption:'Browser product image', sort_order:0, is_primary:true})}); let body=null; try { body = await r.json(); } catch {} return {status:r.status, body}; })()"
    );

    const pendingBind = await bindImage(pendingAttachment.file_asset_id, pendingAttachment.file_asset_version_id);
    assert(pendingBind.status === 409 && /awaiting the security scan/.test(String(pendingBind.body?.detail)), "Pending image binding was not rejected: " + JSON.stringify(pendingBind));

    setVersionScanState(pendingAttachment.file_asset_version_id, "infected", "quarantined");
    const infectedBind = await bindImage(pendingAttachment.file_asset_id, pendingAttachment.file_asset_version_id);
    assert(infectedBind.status === 409 && /quarantined/.test(String(infectedBind.body?.detail)), "Infected image binding was not rejected: " + JSON.stringify(infectedBind));

    setVersionScanState(pendingAttachment.file_asset_version_id, "error", "unavailable");
    const errorBind = await bindImage(pendingAttachment.file_asset_id, pendingAttachment.file_asset_version_id);
    assert(errorBind.status === 409 && /could not be confirmed/.test(String(errorBind.body?.detail)), "Unknown scan state binding was not rejected: " + JSON.stringify(errorBind));

    // Canonical scan state has no "rejected" state (that remains a legacy
    // attachment projection covered by the backend PG16 regression test).
    setVersionScanState(pendingAttachment.file_asset_version_id, "clean", "available");
    const boundImage = await bindImage(pendingAttachment.file_asset_id, pendingAttachment.file_asset_version_id);
    assert(boundImage.status === 201 && boundImage.body?.image_id, "Clean image could not be bound: " + JSON.stringify(boundImage));
    const imageId = boundImage.body.image_id;
    const duplicateImageBind = await bindImage(pendingAttachment.file_asset_id, pendingAttachment.file_asset_version_id);
    assert(duplicateImageBind.status === 409, "Duplicate image binding was not rejected: " + JSON.stringify(duplicateImageBind));

    const boundImages = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products/" + product.product_id + "/images?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(boundImages.status === 200, "Bound image list returned " + boundImages.status);
    const listedImage = boundImages.body.items.find((item) => item.image_id === imageId);
    assert(listedImage && listedImage.file_asset_id === pendingAttachment.file_asset_id, "Bound image missing from product image list: " + JSON.stringify(boundImages.body.items));
    assert(listedImage.file_asset_version_id === pendingAttachment.file_asset_version_id, "Bound image version mismatch");

    const imageContent = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products/" + product.product_id + "/images/" + imageId + "/content?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + "), {cache:'no-store'}); const bytes = await r.arrayBuffer(); return {status:r.status, contentType:r.headers.get('content-type'), bytes:bytes.byteLength}; })()");
    assert(imageContent.status === 200, "Bound image content returned " + imageContent.status);
    assert(imageContent.contentType === "image/png", "Unexpected image content type: " + imageContent.contentType);
    assert(imageContent.bytes === imageFixtureBytes.length, "Image content size mismatch");

    const dbImageState = psqlJson(`
      SELECT json_build_object(
        'image_count', count(*),
        'relation_count', (SELECT count(*) FROM file_asset_relation WHERE product_id = ${sqlLiteral(product.product_id)}::uuid AND file_asset_id = ${sqlLiteral(pendingAttachment.file_asset_id)}::uuid AND relation_type = 'product_image'),
        'scan_status', max(COALESCE(ss.scan_status, a.scan_status))
      )::text
      FROM product_image pi
      JOIN file_asset_version_scan_state ss ON ss.file_asset_version_id = pi.file_asset_version_id
      LEFT JOIN supplier_application_attachment a ON a.file_asset_id = pi.file_asset_id AND a.file_asset_version_id = pi.file_asset_version_id
      WHERE pi.id = ${sqlLiteral(imageId)}::uuid AND pi.product_id = ${sqlLiteral(product.product_id)}::uuid;
    `);
    assert(Number(dbImageState.image_count) === 1, "PostgreSQL product_image row missing");
    assert(Number(dbImageState.relation_count) === 1, "PostgreSQL file_asset_relation missing");
    assert(dbImageState.scan_status === "clean", "Bound image is not backed by a clean scan");

    const outsiderImageBind = await cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(imageBindUrl) + ", {method:'POST', headers:{'Content-Type':'application/json'}, cache:'no-store', body: JSON.stringify({enterprise_id:" + JSON.stringify(seeded.outsider_enterprise_id) + ", file_asset_id:" + JSON.stringify(pendingAttachment.file_asset_id) + ", file_asset_version_id:" + JSON.stringify(pendingAttachment.file_asset_version_id) + "})}); return {status:r.status}; })()");
    assert([403, 404].includes(outsiderImageBind.status), "Cross-enterprise image bind was not denied, got " + outsiderImageBind.status);
    const outsiderImageContent = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products/" + product.product_id + "/images/" + imageId + "/content?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + "), {cache:'no-store'}); return {status:r.status}; })()");
    assert([403, 404].includes(outsiderImageContent.status), "Cross-enterprise image read was not denied, got " + outsiderImageContent.status);

    await closeVisibleModal(cdp, "上传产品图片");
    await cdp.evaluate("window.location.reload()");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('产品中心')"), "product center after image bind");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(updatedProductName) + "))"), "updated product row");
    await cdp.evaluate("(() => { const row = Array.from(document.querySelectorAll('.ant-table-row')).find((item) => item.innerText.includes(" + JSON.stringify(updatedProductName) + ")); row.click(); })()");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-drawer img')).some((img) => img.complete && img.naturalWidth > 0 && img.src.includes(" + JSON.stringify(imageId) + "))"), "product image rendered in detail drawer");
    console.log("[browser] product image upload, scan gate, bind, content and cross-tenant denial passed");

    const outsiderList = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(outsiderList.status === 200, "Authorized second-tenant list returned " + outsiderList.status);
    assert(Array.isArray(outsiderList.body.items) && outsiderList.body.items.length === 0, "Second tenant could enumerate another enterprise product");
    const outsiderDetail = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products/" + product.product_id + "?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + "), {cache:'no-store'}); return {status:r.status}; })()");
    assert(outsiderDetail.status === 404, "Cross-enterprise product detail should be hidden, got " + outsiderDetail.status);
    const outsiderUpdate = await cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify("/api/backend/workbench/products/" + product.product_id) + ", {method:'PUT', headers:{'Content-Type':'application/json'}, body: JSON.stringify({enterprise_id:" + JSON.stringify(seeded.outsider_enterprise_id) + ", product_name:" + JSON.stringify(updatedProductName + " Outsider") + ", category_name:null, description:null, material:null, brand_name:null})}); return {status:r.status}; })()");
    assert(outsiderUpdate.status === 403 || outsiderUpdate.status === 404, "Cross-enterprise product update should be denied, got " + outsiderUpdate.status);
    const afterOutsiderUpdate = await cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(detailUrl) + ", {cache:'no-store'}); if (!r.ok) return null; const body = await r.json(); return { nameMatches: body.product_name === " + JSON.stringify(updatedProductName) + ", modelCode: body.models?.[0]?.model_code, variantCode: body.models?.[0]?.variants?.[0]?.variant_code, specValue: body.models?.[0]?.variants?.[0]?.specifications?.[0]?.attribute_value }; })()");
    assert(afterOutsiderUpdate?.nameMatches === true, "Denied cross-enterprise update unexpectedly changed the product name");
    assert(afterOutsiderUpdate?.modelCode === "BROWSER-MODEL-01" && afterOutsiderUpdate?.variantCode === "BROWSER-VARIANT-10" && afterOutsiderUpdate?.specValue === "10", "Model/variant/spec data changed after denied cross-enterprise update attempt");
    console.log("[browser] product UI CRUD, model/variant/spec persistence and cross-enterprise denial passed");

    // --- File center: authorized list/detail/download and tenant denial ---
    await cdp.evaluate("window.location.assign('/workbench/files')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('文件中心')"), "file center page");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes('NOMI Browser E2E File'))"), "seeded file row");
    assert(await cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes('NOMI Browser E2E Restricted')) === false"), "Restricted partner file leaked into owner list");
    await cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).find((row) => row.innerText.includes('NOMI Browser E2E File'))?.click(); true");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-drawer')).some((item) => item.innerText.includes('NOMI Browser E2E File') && item.innerText.includes('扫描通过'))"), "file detail with clean scan status");
    const cleanDownload = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/files/" + seeded.file_asset_id + "/content?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + ")); return {status:r.status, text: await r.text(), contentType: r.headers.get('content-type')}; })()");
    assert(cleanDownload.status === 200, "Clean file download failed: " + JSON.stringify(cleanDownload));
    assert(cleanDownload.text === "browser-e2e-file", "Clean file content did not round-trip");
    const crossTenantFile = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/files/" + seeded.file_asset_id + "/content?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + ")); return r.status; })()");
    assert(crossTenantFile === 200, "Owner could not read its own file through the BFF");
    const wrongTenantFile = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/files/" + seeded.file_asset_id + "/content?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + ")); return r.status; })()");
    assert(wrongTenantFile === 404, "Cross-tenant file ID was not hidden: " + wrongTenantFile);
    const restrictedFile = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/files/" + seeded.restricted_file_asset_id + "/content?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + ")); return r.status; })()");
    assert(restrictedFile === 403, "Viewer read a restricted file: " + restrictedFile);
    const restrictedSearch = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/global-search?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + ") + '&q=Restricted&entity_type=file', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(restrictedSearch.status === 200, "Viewer internal search failed: " + JSON.stringify(restrictedSearch));
    assert(!restrictedSearch.body.items.some((item) => item.name.includes('Restricted')), "Restricted file leaked into viewer search");
    await cdp.evaluate("document.querySelector('.ant-drawer-close')?.click(); true");
    console.log("[browser] file center list, detail, clean download and cross-tenant/viewer denial passed");

    // --- Internal global search -> real detail navigation ---
    await cdp.evaluate("window.location.assign('/workbench/search')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('工作台搜索')"), "workbench search page");
    await fillInput(cdp, ".search-toolbar input", "NOMI Browser E2E Factory");
    await clickButtonText(cdp, "搜索");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes('NOMI Browser E2E Factory'))"), "internal factory search result");
    await clickButtonInRow(cdp, "NOMI Browser E2E Factory", "打开");
    await waitFor(async () => cdp.evaluate("window.location.pathname === '/workbench/factories' && Array.from(document.querySelectorAll('.ant-drawer')).some((item) => item.innerText.includes('NOMI Browser E2E Factory'))"), "factory detail opened from search");
    await cdp.evaluate("document.querySelector('.ant-drawer-close')?.click(); true");
    await cdp.evaluate("window.location.assign('/workbench/search')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('工作台搜索')"), "workbench search page again");
    await fillInput(cdp, ".search-toolbar input", "NOMI Browser E2E File");
    await clickButtonText(cdp, "搜索");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes('NOMI Browser E2E File'))"), "internal file search result");
    await clickButtonInRow(cdp, "NOMI Browser E2E File", "打开");
    await waitFor(async () => cdp.evaluate("window.location.pathname === '/workbench/files' && Array.from(document.querySelectorAll('.ant-drawer')).some((item) => item.innerText.includes('NOMI Browser E2E File'))"), "file detail opened from search");
    await cdp.evaluate("document.querySelector('.ant-drawer-close')?.click(); true");
    console.log("[browser] internal global search opened real factory and file details");

    // --- Customer/partner bookmark + real persisted business inbox ---
    const outsiderName = seeded.outsider_name;
    const outboundSubject = "Browser outbound inquiry " + RUN_SUFFIX.slice(0, 8);
    const outboundBody = "Please share the current product catalog.";
    const replyBody = "Browser reply " + RUN_SUFFIX.slice(0, 8);

    const crossTenantConversation = await browserFetch(
      cdp,
      "/api/backend/workbench/messages/" + seeded.third_conversation_id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id),
    );
    assert(crossTenantConversation.status === 404, "Non-participant conversation was readable: " + JSON.stringify(crossTenantConversation));

    await cdp.evaluate("window.location.assign('/workbench/search')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('工作台搜索')"), "enterprise search page");
    await cdp.evaluate("(() => { const tab = Array.from(document.querySelectorAll('.ant-tabs-tab')).find((item) => item.innerText.includes('平台企业')); if (tab) tab.click(); return Boolean(tab); })()");
    await fillInput(cdp, ".search-toolbar input", outsiderName);
    await clickButtonText(cdp, "搜索");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + "))"), "directory search result");
    await clickButtonInRow(cdp, outsiderName, "收藏企业");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('已加入合作伙伴收藏')"), "partner bookmark created");

    await cdp.evaluate("window.location.assign('/workbench/partners')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('客户与合作伙伴')"), "partners page");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + "))"), "bookmarked partner row");

    await clickButtonInRow(cdp, outsiderName, "编辑备注");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑伙伴备注'))"), "partner note modal");
    const partnerNote = "Browser partner note " + RUN_SUFFIX.slice(0, 6);
    await fillInviteField(cdp, "编辑伙伴备注", "仅当前企业成员可见", partnerNote, "textarea");
    await clickButtonText(cdp, "保存备注", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('伙伴备注已保存')"), "partner note saved");
    const partnersAfterNote = await browserFetch(cdp, "/api/backend/workbench/partners?enterprise_id=" + encodeURIComponent(seeded.enterprise_id));
    assert(partnersAfterNote.status === 200, "Partner list failed after note update");
    assert(partnersAfterNote.body.items.some((item) => item.note === partnerNote), "Partner note was not persisted");

    await cdp.evaluate("window.location.assign('/workbench/search')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('工作台搜索')"), "internal search after partner bookmark");
    await fillInput(cdp, ".search-toolbar input", outsiderName);
    await clickButtonText(cdp, "搜索");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + ") && row.innerText.includes('客户/伙伴'))"), "internal partner search result");
    await cdp.evaluate("window.location.assign('/workbench/partners')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('客户与合作伙伴')"), "partners page after search");

    await fillInput(cdp, ".search-toolbar input", outsiderName);
    await clickButtonText(cdp, "筛选");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + "))"), "filtered partner row");

    await clickButtonInRow(cdp, outsiderName, "发起消息");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('发起合作消息'))"), "compose message modal");
    await fillInviteField(cdp, "发起合作消息", "主题", outboundSubject);
    await fillInviteField(cdp, "发起合作消息", "内容", outboundBody, "textarea");
    await clickButtonText(cdp, "发送", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('合作消息已发送')"), "outbound conversation created");

    const sentList = await browserFetch(
      cdp,
      "/api/backend/workbench/messages?enterprise_id=" + encodeURIComponent(seeded.enterprise_id) + "&box=sent&limit=50",
    );
    assert(sentList.status === 200, "Sent conversation list failed");
    const outbound = sentList.body.items.find((item) => item.subject === outboundSubject);
    assert(outbound?.id, "Outbound conversation missing from sent list: " + JSON.stringify(sentList.body.items));

    await cdp.evaluate("window.location.assign('/workbench/messages')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('合作消息')"), "messages page");
    await clickText(cdp, "已发送");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-list-item')).some((row) => row.innerText.includes(" + JSON.stringify(outboundSubject) + "))"), "sent conversation row");
    await clickListRow(cdp, outboundSubject);
    await waitFor(async () => cdp.evaluate("Boolean(document.querySelector('.ant-drawer textarea')) && document.querySelector('.ant-drawer').innerText.includes(" + JSON.stringify(outboundBody) + ")"), "sent conversation drawer");
    await fillInput(cdp, ".ant-drawer textarea", replyBody);
    await clickButtonText(cdp, "发送回复", ".ant-drawer");
    await waitFor(async () => {
      const detail = await browserFetch(
        cdp,
        "/api/backend/workbench/messages/" + outbound.id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id),
      );
      return detail.status === 200 && detail.body.messages.some((message) => message.body === replyBody);
    }, "reply persisted");

    await cdp.evaluate("window.location.reload()");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('合作消息')"), "messages page after reload");
    await clickText(cdp, "已发送");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-list-item')).some((row) => row.innerText.includes(" + JSON.stringify(outboundSubject) + "))"), "sent conversation after reload");
    await clickListRow(cdp, outboundSubject);
    await waitFor(async () => cdp.evaluate("document.querySelector('.ant-drawer')?.innerText.includes(" + JSON.stringify(replyBody) + ")"), "reply rendered after reload");

    await cdp.evaluate("window.location.reload()");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('合作消息')"), "inbox after reload");
    const inboxBeforeRead = await browserFetch(
      cdp,
      "/api/backend/workbench/messages?enterprise_id=" + encodeURIComponent(seeded.enterprise_id) + "&box=inbox&limit=50",
    );
    const inbound = inboxBeforeRead.body.items.find((item) => item.id === seeded.inbound_conversation_id);
    assert(inbound?.unread === true, "Seeded inbound conversation was not unread");
    await clickListRow(cdp, "Browser inbound inquiry");
    await waitFor(async () => cdp.evaluate("document.querySelector('.ant-drawer')?.innerText.includes('Please quote the browser fixture product.') && document.querySelector('.ant-drawer')?.innerText.includes('接受请求')"), "inbound conversation drawer");
    await clickButtonText(cdp, "接受请求", ".ant-drawer");
    await waitFor(async () => {
      const detail = await browserFetch(
        cdp,
        "/api/backend/workbench/messages/" + seeded.inbound_conversation_id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id),
      );
      return detail.status === 200 && detail.body.status === "accepted";
    }, "inbound conversation accepted");

    await cdp.evaluate("window.location.assign('/workbench/partners')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('客户与合作伙伴')"), "partners page after accept");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + ") && row.innerText.includes('进行中'))"), "active cooperation relationship");
    await clickButtonInRow(cdp, outsiderName, "结束合作");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('结束合作关系'))"), "end relationship modal");
    await fillInviteField(cdp, "结束合作关系", "结束原因", "Browser acceptance pilot ended", "textarea");
    await clickButtonText(cdp, "确认结束", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('合作关系已结束')"), "relationship ended");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + ") && row.innerText.includes('已结束'))"), "ended relationship row");
    const endedPartners = await browserFetch(
      cdp,
      "/api/backend/workbench/partners?enterprise_id=" + encodeURIComponent(seeded.enterprise_id) + "&include_ended=true",
    );
    assert(endedPartners.body.relationships.some((item) => item.relationship_status === "ended"), "Ended relationship was not persisted");

    // Viewer in the second tenant may read the conversation but may not write.
    await cdp.evaluate("sessionStorage.setItem('nomi:selected-enterprise', " + JSON.stringify(seeded.outsider_enterprise_id) + "); window.location.assign('/workbench/messages');");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('只读身份')"), "viewer read-only message page");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-list-item')).some((row) => row.innerText.includes(" + JSON.stringify(outboundSubject) + "))"), "viewer inbox conversation");
    await clickListRow(cdp, outboundSubject);
    await waitFor(async () => cdp.evaluate("document.querySelector('.ant-drawer')?.innerText.includes(" + JSON.stringify(outboundBody) + ")"), "viewer conversation drawer");
    const viewerWriteControls = await cdp.evaluate("Array.from(document.querySelectorAll('button')).filter((item) => item.getClientRects().length > 0 && /发送回复|接受请求|拒绝请求/.test(item.innerText)).length");
    assert(viewerWriteControls === 0, "Viewer saw write controls");
    const viewerReply = await browserFetch(
      cdp,
      "/api/backend/workbench/messages/" + outbound.id + "/replies",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enterprise_id: seeded.outsider_enterprise_id, body: "Viewer must not write" }),
      },
    );
    assert(viewerReply.status === 403, "Viewer reply was not denied: " + JSON.stringify(viewerReply));
    const viewerDecision = await browserFetch(
      cdp,
      "/api/backend/workbench/messages/" + outbound.id + "/decision",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enterprise_id: seeded.outsider_enterprise_id, decision: "accept" }),
      },
    );
    assert(viewerDecision.status === 403, "Viewer decision was not denied: " + JSON.stringify(viewerDecision));
    console.log("[browser] partner bookmark/note, compose, inbox read/accept, relationship end and viewer denial passed");

    const cookies = await cdp.send("Network.getAllCookies");
    const accessCookie = cookies.cookies.find((cookie) => cookie.name === "nomi_access_token");
    const idTokenCookie = cookies.cookies.find((cookie) => cookie.name === "nomi_id_token");
    assert(accessCookie?.httpOnly === true, "Access token cookie is not HttpOnly");
    assert(accessCookie?.secure === true, "Access token cookie is not Secure in production mode");
    assert(accessCookie?.sameSite === "Lax", "Access token cookie SameSite is not Lax");
    assert(idTokenCookie?.httpOnly === true, "ID token cookie is not HttpOnly");
    assert(!cookies.cookies.some((cookie) => cookie.name.startsWith("nomi_oidc_")), "OIDC flow cookies were not cleared");

    console.log(JSON.stringify({
      result: "PASS",
      scenarios: [
        "browser loads actual NOMI login page",
        "Authorization Code + PKCE redirect and one-time code exchange",
        "state and nonce round-trip",
        "Next.js callback stores HttpOnly Secure SameSite=Lax access-token cookie",
        "ID token kept only as an HttpOnly logout hint",
        "BFF session validates the access token through FastAPI JWKS and PostgreSQL",
        "BFF proxy forwards authenticated request to FastAPI organizations endpoint",
        "browser creates a product linked to an explicitly selected producing factory and production relation",
        "browser persists and reads back model, variant and specification data",
        "browser updates product basics without losing saved model specifications",
        "cross-enterprise product list and detail requests are denied",
        "cross-enterprise product update request is denied and leaves product unchanged",
        "real product workbench modal file input uploads clean image via UI upload-intent/multipart; image stays hidden until production dispatcher claim and signed scan callback before UI bind renders it",
        "rendered clean product image content is readable through BFF and matches server-side SHA-256 checksum",
        "real product workbench modal file input uploads error and malicious verdict images via UI; both remain unbound/not rendered and display server scan failure messages",
        "cross-enterprise viewer is denied product image list, content and upload-intent requests",
        "file center lists, opens and downloads only clean authorized files",
        "cross-tenant file IDs and viewer access to restricted files are denied",
        "internal global search opens real factory, file and partner details",
        "browser finds and bookmarks a partner and persists a private note",
        "browser composes a real conversation, replies and reads the reply back after reload",
        "browser reads and accepts an inbound request, creating a cooperation relationship",
        "browser ends the cooperation relationship and reads the ended state back",
        "viewer sees no write controls and is denied by reply/decision APIs",
        "non-participant conversation detail is hidden across tenants",
      ],
      accountEmail: session.body.account.email,
      mediaUiEvidence: mediaEvidence,
      mediaCrossEnterpriseStatus: crossEnterpriseMedia,
      organizationCount: organizations.body.items.length,
    }, null, 2));
  } finally {
    cdp?.close();
    // The group signal reaches Chrome's helper processes on POSIX (CI); Windows
    // has no process groups, so it needs the direct kill or Chrome outlives the
    // test and keeps Node's event loop alive.
    try { process.kill(-chrome.pid, "SIGTERM"); } catch {}
    try { chrome.kill(); } catch {}
    issuerServer.close();
    issuerServer.closeAllConnections?.();
    await Promise.race([
      new Promise((resolve) => chrome.once("exit", resolve)),
      sleep(5000),
    ]);
    try { process.kill(-chrome.pid, "SIGKILL"); } catch {}
    try { chrome.kill("SIGKILL"); } catch {}
    await sleep(300);
    try {
      rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
    } catch (cleanupError) {
      console.warn("Browser profile cleanup warning:", cleanupError?.message || cleanupError);
    }
    try {
      rmSync(fixtureDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
    } catch (cleanupError) {
      console.warn("Browser fixture cleanup warning:", cleanupError?.message || cleanupError);
    }
    cleanupBrowserFixture(seeded);
    for (const storagePath of fixtureStoragePaths) {
      try {
        rmSync(storagePath, { force: true });
      } catch (cleanupError) {
        console.warn("Browser storage fixture cleanup warning:", cleanupError?.message || cleanupError);
      }
    }
    if (mediaDir) {
      try {
        rmSync(mediaDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
      } catch (cleanupError) {
        console.warn("Media fixture cleanup warning:", cleanupError?.message || cleanupError);
      }
    }
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
