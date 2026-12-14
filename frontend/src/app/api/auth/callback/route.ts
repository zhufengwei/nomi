import { timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { validateAccessToken, validateIdToken } from "@/lib/oidc-claims";
import { setTokenCookies } from "@/lib/oidc-cookies";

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
  const issuer = process.env.NOMI_OIDC_ISSUER;
  if (!tokenEndpoint || !clientId || !redirectUri) return fail(request, "oidc_not_configured");

  try {
    const body = new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: redirectUri,
      client_id: clientId,
      code_verifier: verifier,
    });
    const clientSecret = process.env.NOMI_OIDC_CLIENT_SECRET;
    if (clientSecret) body.set("client_secret", clientSecret);
    const requestedResource = process.env.NOMI_OIDC_RESOURCE;
    if (requestedResource) body.set("resource", requestedResource);
    const tokenResponse = await fetch(tokenEndpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
      cache: "no-store",
    });
    if (!tokenResponse.ok) return fail(request, "token_exchange_failed");
    const tokens = await tokenResponse.json() as {
      access_token?: string;
      id_token?: string;
      refresh_token?: string;
    };
    if (!tokens.access_token) return fail(request, "missing_access_token");
    if (!tokens.id_token) return fail(request, "missing_identity_token");

    // The ID token only binds the login nonce and serves as the logout hint.
    // The API credential is the access token: FastAPI verifies its signature,
    // issuer, audience and expiry against Logto's JWKS on every request, so an
    // ID token (audience = client ID) can never be replayed as API access.
    const idToken = validateIdToken(tokens.id_token, { issuer, clientId, nonce });
    if (!idToken.ok) return fail(request, "invalid_identity_token");

    const resource = process.env.NOMI_OIDC_RESOURCE;
    const accessToken = validateAccessToken(tokens.access_token, {
      issuer,
      audience: resource || clientId,
      clientId,
    });
    if (!accessToken.ok) return fail(request, "invalid_access_token");

    const response = NextResponse.redirect(new URL("/workbench", request.url));
    setTokenCookies(response, tokens);
    clearFlowCookies(response);
    return response;
  } catch {
    return fail(request, "token_exchange_failed");
  }
}
