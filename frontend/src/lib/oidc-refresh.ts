export type TokenSet = {
  access_token?: string;
  id_token?: string;
  refresh_token?: string;
  expires_in?: number;
  token_type?: string;
};

export type RefreshResult =
  | { ok: true; tokens: TokenSet }
  | { ok: false; reason: string };

function tokenExpiry(token: string): number | null {
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    const claims = JSON.parse(Buffer.from(part, "base64url").toString("utf8")) as {
      exp?: unknown;
    };
    return typeof claims.exp === "number" && Number.isFinite(claims.exp) ? claims.exp : null;
  } catch {
    return null;
  }
}

/** True when the access token is missing, malformed or about to expire. */
export function isAccessTokenExpired(token: string | undefined, skewSeconds = 30): boolean {
  if (!token) return true;
  const exp = tokenExpiry(token);
  if (exp === null) return true;
  return exp <= Math.floor(Date.now() / 1000) + skewSeconds;
}

/**
 * Refresh an access token with Logto's rotating refresh-token grant.
 *
 * Logto issues refresh tokens to this application only when its settings allow
 * it; when no refresh token is available the caller falls back to a full login
 * redirect. The client secret is optional because the NOMI application is a
 * public SPA client using PKCE.
 */
export async function exchangeRefreshToken(refreshToken: string): Promise<RefreshResult> {
  const tokenEndpoint = process.env.NOMI_OIDC_TOKEN_ENDPOINT;
  const clientId = process.env.NOMI_OIDC_CLIENT_ID;
  if (!tokenEndpoint || !clientId || !refreshToken) {
    return { ok: false, reason: "refresh_not_configured" };
  }

  const body = new URLSearchParams({
    grant_type: "refresh_token",
    refresh_token: refreshToken,
    client_id: clientId,
  });
  const clientSecret = process.env.NOMI_OIDC_CLIENT_SECRET;
  if (clientSecret) body.set("client_secret", clientSecret);
  const resource = process.env.NOMI_OIDC_RESOURCE;
  if (resource) body.set("resource", resource);

  try {
    const response = await fetch(tokenEndpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
      cache: "no-store",
    });
    if (!response.ok) return { ok: false, reason: "refresh_rejected" };
    const tokens = (await response.json()) as TokenSet;
    if (!tokens.access_token) return { ok: false, reason: "refresh_missing_access_token" };
    return { ok: true, tokens };
  } catch {
    return { ok: false, reason: "refresh_unavailable" };
  }
}
