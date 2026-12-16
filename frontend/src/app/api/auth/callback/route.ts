import { timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { validateAccessToken } from "@/lib/oidc-claims";
import { setTokenCookies } from "@/lib/oidc-cookies";
import { verifyIdToken } from "@/lib/oidc-id-token";
import { resolveRequestPublicOrigin, sanitizeReturnTo } from "@/lib/public-origin";

export const runtime = "nodejs";

const RETURN_TO_COOKIE = "nomi_return_to";

function clearFlowCookies(response: NextResponse) {
  for (const name of [
    "nomi_oidc_state",
    "nomi_oidc_nonce",
    "nomi_oidc_verifier",
    RETURN_TO_COOKIE,
  ]) {
    response.cookies.set(name, "", { httpOnly: true, path: "/api/auth", maxAge: 0 });
  }
}

function sameSecret(left: string, right: string) {
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && timingSafeEqual(a, b);
}

function failure(
  origin: string,
  returnTo: string,
  code: string,
  status = 307,
): NextResponse {
  const base = returnTo.startsWith("/platform-admin")
    ? "/platform-admin/login"
    : "/login";
  const response = NextResponse.redirect(`${origin}${base}?error=${code}`, status);
  clearFlowCookies(response);
  return response;
}

export async function GET(request: NextRequest) {
  const originResult = resolveRequestPublicOrigin(request);
  if (!originResult.ok) {
    return NextResponse.json(
      { detail: "Untrusted public origin", reason: originResult.reason },
      { status: originResult.status, headers: { "Cache-Control": "no-store" } },
    );
  }
  const origin = originResult.origin;
  const returnTo = sanitizeReturnTo(request.cookies.get(RETURN_TO_COOKIE)?.value);

  const params = request.nextUrl.searchParams;
  const code = params.get("code");
  const state = params.get("state");
  const expectedState = request.cookies.get("nomi_oidc_state")?.value;
  const nonce = request.cookies.get("nomi_oidc_nonce")?.value;
  const verifier = request.cookies.get("nomi_oidc_verifier")?.value;
  if (params.get("error")) return failure(origin, returnTo, "identity_provider_error");
  if (!code || !state || !expectedState || !nonce || !verifier || !sameSecret(state, expectedState)) {
    return failure(origin, returnTo, "invalid_auth_state");
  }

  const tokenEndpoint = process.env.NOMI_OIDC_TOKEN_ENDPOINT;
  const clientId = process.env.NOMI_OIDC_CLIENT_ID;
  const redirectUri = process.env.NOMI_OIDC_REDIRECT_URI;
  const issuer = process.env.NOMI_OIDC_ISSUER;
  if (!tokenEndpoint || !clientId || !redirectUri || !issuer) {
    return failure(origin, returnTo, "oidc_not_configured");
  }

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
    if (!tokenResponse.ok) return failure(origin, returnTo, "token_exchange_failed");
    const tokens = await tokenResponse.json() as {
      access_token?: string;
      id_token?: string;
      refresh_token?: string;
      expires_in?: number;
      token_type?: string;
    };
    if (!tokens.access_token) return failure(origin, returnTo, "missing_access_token");
    if (!tokens.id_token) return failure(origin, returnTo, "missing_identity_token");

    // The ID token is cryptographically verified here: signature via the
    // provider JWKS, issuer, audience (client ID), expiry and the login nonce.
    // Decoded claims are never accepted without verification.
    const idToken = await verifyIdToken(tokens.id_token, {
      issuer,
      clientId,
      nonce,
      jwksUrl: process.env.NOMI_OIDC_JWKS_URL,
    });
    if (!idToken.ok) {
      return failure(origin, returnTo, "invalid_identity_token");
    }

    // The API credential is the access token: FastAPI verifies its signature,
    // issuer, audience and expiry against Logto's JWKS on every request, so an
    // ID token (audience = client ID) can never be replayed as API access.
    const resource = process.env.NOMI_OIDC_RESOURCE;
    const accessToken = validateAccessToken(tokens.access_token, {
      issuer,
      audience: resource || clientId,
      clientId,
    });
    if (!accessToken.ok) return failure(origin, returnTo, "invalid_access_token");

    const response = NextResponse.redirect(`${origin}${returnTo}`);
    setTokenCookies(response, tokens);
    clearFlowCookies(response);
    return response;
  } catch {
    return failure(origin, returnTo, "token_exchange_failed");
  }
}
