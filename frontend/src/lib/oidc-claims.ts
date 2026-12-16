/**
 * Pure claim pre-checks for OIDC access tokens in the Next.js BFF.
 *
 * This module intentionally does NOT verify signatures. FastAPI verifies the
 * access token signature, issuer, audience and expiry against the provider
 * JWKS on every API call. ID tokens are cryptographically verified by the BFF
 * with jose in `oidc-id-token.ts` (signature, issuer, audience, expiry, nonce),
 * so decoded ID token claims are never treated as validated.
 *
 * Logto access tokens use the API resource indicator as `aud`; ID tokens use
 * the application client ID. Validating the audience in both places is what
 * keeps an ID token from being used as an API credential.
 */

export type AccessTokenExpectation = {
  issuer?: string;
  /** API resource indicator. Falls back to the client ID for the legacy flow. */
  audience?: string;
  clientId?: string;
  nowSeconds?: number;
  clockSkewSeconds?: number;
};

export type ClaimsCheck =
  | { ok: true; claims: Record<string, unknown>; expiresAt: number }
  | { ok: false; reason: string };

export function decodeJwtClaims(token: string): Record<string, unknown> | null {
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    const parsed = JSON.parse(Buffer.from(part, "base64url").toString("utf8"));
    return parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function audienceIncludes(audience: unknown, expected: string): boolean {
  if (typeof audience === "string") return audience === expected;
  return Array.isArray(audience) && audience.includes(expected);
}

function numericDate(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function validateAccessToken(
  token: string,
  expectation: AccessTokenExpectation,
): ClaimsCheck {
  const claims = decodeJwtClaims(token);
  if (!claims) return { ok: false, reason: "invalid_access_token" };

  const now = expectation.nowSeconds ?? Math.floor(Date.now() / 1000);
  const skew = expectation.clockSkewSeconds ?? 0;
  const expiresAt = numericDate(claims.exp);
  if (expiresAt === null || expiresAt <= now - skew) {
    return { ok: false, reason: "access_token_expired" };
  }
  if (expectation.issuer && claims.iss !== expectation.issuer) {
    return { ok: false, reason: "access_token_issuer_mismatch" };
  }

  const expectedAudience = expectation.audience || expectation.clientId;
  if (expectedAudience && !audienceIncludes(claims.aud, expectedAudience)) {
    return { ok: false, reason: "access_token_audience_mismatch" };
  }
  // Logto stamps the client that requested the token. When present it must be
  // this application; a token minted for another client is not accepted even
  // if the audience happens to match.
  if (
    expectation.clientId &&
    typeof claims.client_id === "string" &&
    claims.client_id !== expectation.clientId
  ) {
    return { ok: false, reason: "access_token_client_mismatch" };
  }
  if (typeof claims.sub !== "string" || !claims.sub) {
    return { ok: false, reason: "access_token_subject_missing" };
  }
  return { ok: true, claims, expiresAt };
}
