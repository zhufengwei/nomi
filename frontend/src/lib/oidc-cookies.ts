import type { NextResponse } from "next/server";

import { decodeJwtClaims } from "./oidc-claims";
import type { TokenSet } from "./oidc-refresh";

export const ACCESS_TOKEN_COOKIE = "nomi_access_token";
export const ID_TOKEN_COOKIE = "nomi_id_token";
export const REFRESH_TOKEN_COOKIE = "nomi_refresh_token";

const ACCESS_TOKEN_MAX_AGE = 3600;
const REFRESH_TOKEN_MAX_AGE = 14 * 24 * 60 * 60;

function baseOptions(maxAge: number) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path: "/",
    maxAge,
  };
}

function lifetimeSeconds(token: string | undefined, fallback: number) {
  if (!token) return fallback;
  const exp = decodeJwtClaims(token)?.exp;
  if (typeof exp !== "number" || !Number.isFinite(exp)) return fallback;
  const remaining = exp - Math.floor(Date.now() / 1000);
  return Math.min(fallback, Math.max(60, remaining));
}

/**
 * Store the Logto access token (used as the API bearer credential), the ID
 * token (kept only for the RP-initiated logout hint) and, when Logto returns
 * one, the rotating refresh token. None of these are readable by client-side
 * JavaScript.
 */
export function setTokenCookies(response: NextResponse, tokens: TokenSet) {
  if (tokens.access_token) {
    response.cookies.set(
      ACCESS_TOKEN_COOKIE,
      tokens.access_token,
      baseOptions(lifetimeSeconds(tokens.access_token, ACCESS_TOKEN_MAX_AGE)),
    );
  }
  if (tokens.id_token) {
    response.cookies.set(
      ID_TOKEN_COOKIE,
      tokens.id_token,
      baseOptions(lifetimeSeconds(tokens.id_token, ACCESS_TOKEN_MAX_AGE)),
    );
  }
  if (tokens.refresh_token) {
    response.cookies.set(
      REFRESH_TOKEN_COOKIE,
      tokens.refresh_token,
      baseOptions(REFRESH_TOKEN_MAX_AGE),
    );
  }
}

export function clearTokenCookies(response: NextResponse) {
  for (const name of [ACCESS_TOKEN_COOKIE, ID_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE]) {
    response.cookies.set(name, "", { httpOnly: true, path: "/", maxAge: 0 });
  }
}
