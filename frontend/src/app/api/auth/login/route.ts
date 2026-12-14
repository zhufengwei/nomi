import { createHash, randomBytes } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { resolveRequestPublicOrigin, sanitizeReturnTo } from "@/lib/public-origin";

export const runtime = "nodejs";

export const RETURN_TO_COOKIE = "nomi_return_to";

function cookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path: "/api/auth",
    maxAge,
  };
}

export async function GET(request: NextRequest) {
  const originResult = resolveRequestPublicOrigin(request);
  if (!originResult.ok) {
    return NextResponse.json(
      { detail: "Untrusted public origin", reason: originResult.reason },
      { status: originResult.status, headers: { "Cache-Control": "no-store" } },
    );
  }

  const authorizationEndpoint = process.env.NOMI_OIDC_AUTHORIZATION_ENDPOINT;
  const clientId = process.env.NOMI_OIDC_CLIENT_ID;
  const redirectUri = process.env.NOMI_OIDC_REDIRECT_URI;
  if (!authorizationEndpoint || !clientId || !redirectUri) {
    return NextResponse.redirect(`${originResult.origin}/login?error=oidc_not_configured`);
  }

  const returnTo = sanitizeReturnTo(request.nextUrl.searchParams.get("returnTo"));
  const state = randomBytes(32).toString("base64url");
  const nonce = randomBytes(32).toString("base64url");
  const verifier = randomBytes(48).toString("base64url");
  const challenge = createHash("sha256").update(verifier).digest("base64url");
  const url = new URL(authorizationEndpoint);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("client_id", clientId);
  url.searchParams.set("redirect_uri", redirectUri);
  url.searchParams.set("scope", process.env.NOMI_OIDC_SCOPE || "openid profile email");
  url.searchParams.set("state", state);
  url.searchParams.set("nonce", nonce);
  url.searchParams.set("code_challenge", challenge);
  url.searchParams.set("code_challenge_method", "S256");
  // Logto only issues a JWT whose `aud` is the API resource indicator when the
  // authorization request asks for that resource. FastAPI verifies `aud`, so
  // without this the backend would correctly reject the resulting token.
  const resource = process.env.NOMI_OIDC_RESOURCE;
  if (resource) url.searchParams.set("resource", resource);

  const response = NextResponse.redirect(url);
  response.cookies.set("nomi_oidc_state", state, cookieOptions(600));
  response.cookies.set("nomi_oidc_nonce", nonce, cookieOptions(600));
  response.cookies.set("nomi_oidc_verifier", verifier, cookieOptions(600));
  response.cookies.set(RETURN_TO_COOKIE, returnTo, cookieOptions(600));
  return response;
}
