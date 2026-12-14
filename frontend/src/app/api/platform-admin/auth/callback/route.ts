import { timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { requestOrigin } from "@/lib/platform-admin-http";
import {
  ACCESS_TOKEN_COOKIE,
  ID_TOKEN_COOKIE,
  NONCE_COOKIE,
  RETURN_TO_COOKIE,
  STATE_COOKIE,
  VERIFIER_COOKIE,
  oidcSettings,
  safeReturnTo,
  sessionCookieOptions,
} from "@/lib/platform-admin-config";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function clearFlowCookies(response: NextResponse) {
  for (const name of [STATE_COOKIE, NONCE_COOKIE, VERIFIER_COOKIE, RETURN_TO_COOKIE]) {
    response.cookies.set(name, "", { ...sessionCookieOptions(0), maxAge: 0 });
  }
}

function fail(request: NextRequest, code: string) {
  const response = NextResponse.redirect(
    new URL(`/platform-admin/login?error=${code}`, requestOrigin(request)),
  );
  clearFlowCookies(response);
  return response;
}

function sameSecret(left: string, right: string) {
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && timingSafeEqual(a, b);
}

function decodeJwtPayload(token: string): Record<string, unknown> | null {
  try {
    const parts = token.split(".");
    if (parts.length < 2) return null;
    return JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8")) as Record<
      string,
      unknown
    >;
  } catch {
    return null;
  }
}

export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  if (params.get("error")) return fail(request, "identity_provider_error");

  const code = params.get("code");
  const state = params.get("state");
  const expectedState = request.cookies.get(STATE_COOKIE)?.value;
  const nonce = request.cookies.get(NONCE_COOKIE)?.value;
  const verifier = request.cookies.get(VERIFIER_COOKIE)?.value;
  if (!code || !state || !expectedState || !nonce || !verifier) {
    return fail(request, "invalid_auth_state");
  }
  if (!sameSecret(state, expectedState)) return fail(request, "invalid_auth_state");

  const settings = oidcSettings();
  if (!settings.tokenEndpoint || !settings.clientId || !settings.redirectUri) {
    return fail(request, "oidc_not_configured");
  }

  let tokens: { access_token?: string; id_token?: string };
  try {
    const body = new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: settings.redirectUri,
      client_id: settings.clientId,
      code_verifier: verifier,
    });
    if (settings.clientSecret) body.set("client_secret", settings.clientSecret);
    if (settings.resource) body.set("resource", settings.resource);

    const tokenResponse = await fetch(settings.tokenEndpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
      cache: "no-store",
    });
    if (!tokenResponse.ok) return fail(request, "token_exchange_failed");
    tokens = (await tokenResponse.json()) as typeof tokens;
  } catch {
    return fail(request, "token_exchange_failed");
  }

  if (!tokens.access_token || !tokens.id_token) {
    return fail(request, "missing_token");
  }

  // The ID token binds this browser flow to the nonce we issued. The API
  // credential is the access token; FastAPI verifies its signature, issuer,
  // audience and expiry against the OIDC JWKS on every request.
  const idClaims = decodeJwtPayload(tokens.id_token);
  if (!idClaims) return fail(request, "invalid_identity_token");
  if (idClaims.nonce !== nonce) return fail(request, "invalid_identity_token");
  if (settings.issuer && idClaims.iss !== settings.issuer) {
    return fail(request, "invalid_identity_token");
  }
  if (settings.clientId) {
    const audience = idClaims.aud;
    const audiences = Array.isArray(audience) ? audience : [audience];
    if (!audiences.includes(settings.clientId)) {
      return fail(request, "invalid_identity_token");
    }
  }

  const returnTo = safeReturnTo(request.cookies.get(RETURN_TO_COOKIE)?.value);
  const response = NextResponse.redirect(new URL(returnTo, requestOrigin(request)));
  response.cookies.set(ACCESS_TOKEN_COOKIE, tokens.access_token, sessionCookieOptions(3600));
  response.cookies.set(ID_TOKEN_COOKIE, tokens.id_token, sessionCookieOptions(3600));
  clearFlowCookies(response);
  return response;
}
