import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import {
  ACCESS_TOKEN_COOKIE,
  REFRESH_TOKEN_COOKIE,
  clearTokenCookies,
  setTokenCookies,
} from "@/lib/oidc-cookies";
import {
  exchangeRefreshToken,
  isAccessTokenExpired,
  type TokenSet,
} from "@/lib/oidc-refresh";

export const runtime = "nodejs";

function unauthenticated(clear: boolean, error?: string) {
  const response = NextResponse.json(
    { authenticated: false, account: null, ...(error ? { error } : {}) },
    { headers: { "Cache-Control": "no-store" } },
  );
  if (clear) clearTokenCookies(response);
  return response;
}

export async function GET() {
  const cookieStore = await cookies();
  let token = cookieStore.get(ACCESS_TOKEN_COOKIE)?.value;
  let refreshed: TokenSet | null = null;

  if (isAccessTokenExpired(token)) {
    const refreshToken = cookieStore.get(REFRESH_TOKEN_COOKIE)?.value;
    if (refreshToken) {
      const result = await exchangeRefreshToken(refreshToken);
      if (result.ok) {
        refreshed = result.tokens;
        token = result.tokens.access_token;
      }
    }
  }

  if (!token || isAccessTokenExpired(token, 0)) return unauthenticated(true);

  const base = process.env.NOMI_API_BASE_URL;
  if (!base) return unauthenticated(false, "api_not_configured");

  try {
    const response = await fetch(new URL("/api/v1/auth/me", base), {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (!response.ok) {
      // A token that the API itself rejects cannot be rescued by refreshing.
      return unauthenticated(response.status === 401 || response.status === 403);
    }
    const account = await response.json();
    const result = NextResponse.json(
      { authenticated: true, account },
      { headers: { "Cache-Control": "no-store" } },
    );
    if (refreshed) setTokenCookies(result, refreshed);
    return result;
  } catch {
    return unauthenticated(false, "api_unavailable");
  }
}
