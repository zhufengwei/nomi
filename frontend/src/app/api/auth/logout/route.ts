import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

import { ID_TOKEN_COOKIE, clearTokenCookies } from "@/lib/oidc-cookies";
import {
  checkWriteOrigin,
  resolveRequestPublicOrigin,
} from "@/lib/public-origin";

export const runtime = "nodejs";

function logoutUrl(idToken?: string) {
  const endSessionEndpoint = process.env.NOMI_OIDC_END_SESSION_ENDPOINT;
  if (!endSessionEndpoint) return null;

  const url = new URL(endSessionEndpoint);
  const clientId = process.env.NOMI_OIDC_CLIENT_ID;
  if (clientId) url.searchParams.set("client_id", clientId);
  const postLogoutRedirectUri = process.env.NOMI_OIDC_POST_LOGOUT_REDIRECT_URI;
  if (postLogoutRedirectUri) url.searchParams.set("post_logout_redirect_uri", postLogoutRedirectUri);
  // The hint lets Logto end the provider session without an extra confirmation.
  // It is a short-lived ID token, never an API credential, and is only placed
  // in the top-level navigation URL.
  if (idToken) url.searchParams.set("id_token_hint", idToken);
  return url.toString();
}

/**
 * RP-initiated logout. The browser navigates here so the Logto session is
 * ended too; local cookies are cleared before the redirect.
 */
export async function GET(request: NextRequest) {
  const originResult = resolveRequestPublicOrigin(request);
  if (!originResult.ok) {
    return NextResponse.json(
      { detail: "Untrusted public origin", reason: originResult.reason },
      { status: originResult.status, headers: { "Cache-Control": "no-store" } },
    );
  }
  const idToken = (await cookies()).get(ID_TOKEN_COOKIE)?.value;
  const target = logoutUrl(idToken);
  const response = NextResponse.redirect(target ?? `${originResult.origin}/login`);
  clearTokenCookies(response);
  return response;
}

/**
 * Programmatic logout used by the SPA shell. It only clears NOMI cookies and
 * returns the provider logout URL without the ID-token hint, so no token is
 * exposed to client-side JavaScript. Writes are same-origin guarded.
 */
export async function POST(request: NextRequest) {
  const originResult = resolveRequestPublicOrigin(request);
  if (!originResult.ok) {
    return NextResponse.json(
      { detail: "Untrusted public origin", reason: originResult.reason },
      { status: originResult.status },
    );
  }
  const originCheck = checkWriteOrigin(request, originResult.origin);
  if (!originCheck.ok) {
    return NextResponse.json(
      { detail: "Cross-origin request rejected", reason: originCheck.reason },
      { status: 403 },
    );
  }
  const response = NextResponse.json({ ok: true, logout_url: logoutUrl() });
  clearTokenCookies(response);
  return response;
}
