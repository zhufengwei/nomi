import { timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

function clearFlowCookies(response: NextResponse) {
  for (const name of ["nomi_oidc_state", "nomi_oidc_nonce", "nomi_oidc_verifier"]) {
    response.cookies.set(name, "", { httpOnly: true, path: "/api/auth", maxAge: 0 });
  }
}

function sameSecret(left: string, right: string) {
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && timingSafeEqual(a, b);
}

function decodeJwtPayload(token: string): Record<string, unknown> | null {
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    return JSON.parse(Buffer.from(part, "base64url").toString("utf8")) as Record<string, unknown>;
  } catch {
    return null;
  }
}

function fail(request: NextRequest, code: string) {
  const response = NextResponse.redirect(new URL("/login?error=" + code, request.url));
  clearFlowCookies(response);
  return response;
}

export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const code = params.get("code");
  const state = params.get("state");
  const expectedState = request.cookies.get("nomi_oidc_state")?.value;
  const nonce = request.cookies.get("nomi_oidc_nonce")?.value;
  const verifier = request.cookies.get("nomi_oidc_verifier")?.value;
  if (params.get("error")) return fail(request, "identity_provider_error");
  if (!code || !state || !expectedState || !nonce || !verifier || !sameSecret(state, expectedState)) {
    return fail(request, "invalid_auth_state");
  }

  const tokenEndpoint = process.env.NOMI_OIDC_TOKEN_ENDPOINT;
  const clientId = process.env.NOMI_OIDC_CLIENT_ID;
  const redirectUri = process.env.NOMI_OIDC_REDIRECT_URI;
  if (!tokenEndpoint || !clientId || !redirectUri) return fail(request, "oidc_not_configured");

  try {
    const body = new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: redirectUri,
      client_id: clientId,
      code_verifier: verifier,
    });
    const tokenResponse = await fetch(tokenEndpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
      cache: "no-store",
    });
    if (!tokenResponse.ok) return fail(request, "token_exchange_failed");
    const tokens = await tokenResponse.json() as { id_token?: string };
    if (!tokens.id_token) return fail(request, "missing_identity_token");

    // The backend verifies the ID-token signature, issuer, audience and expiry on every API call.
    // This BFF additionally binds the returned token to the one-time login nonce.
    const claims = decodeJwtPayload(tokens.id_token);
    if (!claims || claims.nonce !== nonce || typeof claims.exp !== "number" || claims.exp <= Math.floor(Date.now() / 1000)) {
      return fail(request, "invalid_identity_token");
    }
    if (process.env.NOMI_OIDC_ISSUER && claims.iss !== process.env.NOMI_OIDC_ISSUER) {
      return fail(request, "invalid_identity_issuer");
    }
    const audience = claims.aud;
    if (!(audience === clientId || (Array.isArray(audience) && audience.includes(clientId)))) {
      return fail(request, "invalid_identity_audience");
    }

    const maxAge = Math.min(3600, Math.max(60, claims.exp - Math.floor(Date.now() / 1000)));
    const response = NextResponse.redirect(new URL("/workbench", request.url));
    response.cookies.set("nomi_id_token", tokens.id_token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge,
    });
    clearFlowCookies(response);
    return response;
  } catch {
    return fail(request, "token_exchange_failed");
  }
}
