import { createHash, randomBytes } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { requestOrigin } from "@/lib/platform-admin-http";
import {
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

function fail(request: NextRequest, code: string) {
  return NextResponse.redirect(
    new URL(`/platform-admin/login?error=${code}`, requestOrigin(request)),
  );
}

export async function GET(request: NextRequest) {
  const settings = oidcSettings();
  if (!settings.authorizationEndpoint || !settings.clientId || !settings.redirectUri) {
    return fail(request, "oidc_not_configured");
  }

  const state = randomBytes(32).toString("base64url");
  const nonce = randomBytes(32).toString("base64url");
  const verifier = randomBytes(48).toString("base64url");
  const challenge = createHash("sha256").update(verifier).digest("base64url");
  const returnTo = safeReturnTo(request.nextUrl.searchParams.get("returnTo"));

  const url = new URL(settings.authorizationEndpoint);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("client_id", settings.clientId);
  url.searchParams.set("redirect_uri", settings.redirectUri);
  url.searchParams.set("scope", settings.scope);
  url.searchParams.set("state", state);
  url.searchParams.set("nonce", nonce);
  url.searchParams.set("code_challenge", challenge);
  url.searchParams.set("code_challenge_method", "S256");
  if (settings.resource) {
    url.searchParams.set("resource", settings.resource);
  }

  const response = NextResponse.redirect(url);
  response.cookies.set(STATE_COOKIE, state, sessionCookieOptions(600));
  response.cookies.set(NONCE_COOKIE, nonce, sessionCookieOptions(600));
  response.cookies.set(VERIFIER_COOKIE, verifier, sessionCookieOptions(600));
  response.cookies.set(RETURN_TO_COOKIE, returnTo, sessionCookieOptions(600));
  return response;
}
