/**
 * Cryptographic verification of OIDC ID tokens in the Next.js BFF.
 *
 * ID tokens are verified with the identity provider's JWKS (signature,
 * issuer, audience, expiry/nbf) before the login is accepted. The nonce bound
 * to the authorization request is checked against the verified payload.
 *
 * Access tokens are NOT verified here; FastAPI verifies the access token
 * signature and claims against the provider JWKS on every API request.
 */

import { createRemoteJWKSet, jwtVerify, errors as joseErrors } from "jose";

export type IdTokenExpectation = {
  issuer: string;
  clientId: string;
  nonce: string;
  jwksUrl?: string;
  /** Test hook: a local key set or key resolver. */
  jwks?: Parameters<typeof jwtVerify>[1];
  nowSeconds?: number;
  clockSkewSeconds?: number;
};

export type IdTokenVerification =
  | { ok: true; claims: Record<string, unknown>; expiresAt: number }
  | { ok: false; reason: string };

const ALLOWED_ALGORITHMS = [
  "RS256",
  "RS384",
  "RS512",
  "PS256",
  "PS384",
  "PS512",
  "ES256",
  "ES384",
  "ES512",
  "EdDSA",
];

const remoteJwksCache = new Map<string, ReturnType<typeof createRemoteJWKSet>>();

function remoteJwks(jwksUrl: string) {
  let cached = remoteJwksCache.get(jwksUrl);
  if (!cached) {
    cached = createRemoteJWKSet(new URL(jwksUrl));
    remoteJwksCache.set(jwksUrl, cached);
  }
  return cached;
}

function failureReason(error: unknown): string {
  if (error instanceof joseErrors.JWTExpired) return "identity_token_expired";
  if (error instanceof joseErrors.JWTClaimValidationFailed) {
    if (error.claim === "iss") return "identity_token_issuer_mismatch";
    if (error.claim === "aud") return "identity_token_audience_mismatch";
    if (error.claim === "exp") return "identity_token_expired";
    if (error.claim === "nbf") return "identity_token_not_yet_valid";
    return "identity_token_claim_invalid";
  }
  if (error instanceof joseErrors.JWSSignatureVerificationFailed) {
    return "identity_token_signature_invalid";
  }
  if (error instanceof joseErrors.JWKSNoMatchingKey) {
    return "identity_token_key_not_found";
  }
  if (
    error instanceof joseErrors.JWSInvalid ||
    error instanceof joseErrors.JWTInvalid ||
    error instanceof joseErrors.JOSEAlgNotAllowed
  ) {
    return "identity_token_malformed";
  }
  return "identity_token_invalid";
}

export async function verifyIdToken(
  token: string,
  expectation: IdTokenExpectation,
): Promise<IdTokenVerification> {
  if (typeof token !== "string" || token.split(".").length !== 3) {
    return { ok: false, reason: "identity_token_malformed" };
  }
  if (!expectation.issuer) {
    return { ok: false, reason: "identity_issuer_not_configured" };
  }
  if (!expectation.clientId) {
    return { ok: false, reason: "identity_client_not_configured" };
  }

  let key: Parameters<typeof jwtVerify>[1];
  if (expectation.jwks) {
    key = expectation.jwks;
  } else {
    const jwksUrl =
      expectation.jwksUrl ||
      process.env.NOMI_OIDC_JWKS_URL ||
      `${expectation.issuer.replace(/\/+$/, "")}/jwks`;
    try {
      // Validate the URL early so misconfiguration does not look like a bad token.
      new URL(jwksUrl);
    } catch {
      return { ok: false, reason: "identity_jwks_not_configured" };
    }
    key = remoteJwks(jwksUrl);
  }

  try {
    const now = expectation.nowSeconds ?? Math.floor(Date.now() / 1000);
    const { payload, protectedHeader } = await jwtVerify(token, key, {
      issuer: expectation.issuer,
      audience: expectation.clientId,
      algorithms: ALLOWED_ALGORITHMS,
      clockTolerance: expectation.clockSkewSeconds ?? 0,
      currentDate: new Date(now * 1000),
      requiredClaims: ["sub", "exp", "iss", "aud"],
    });

    if (!protectedHeader.alg || protectedHeader.alg.toLowerCase() === "none") {
      return { ok: false, reason: "identity_token_malformed" };
    }
    if (typeof payload.nonce !== "string" || payload.nonce !== expectation.nonce) {
      return { ok: false, reason: "identity_token_nonce_mismatch" };
    }
    if (typeof payload.sub !== "string" || !payload.sub) {
      return { ok: false, reason: "identity_token_subject_missing" };
    }
    if (typeof payload.exp !== "number" || !Number.isFinite(payload.exp)) {
      return { ok: false, reason: "identity_token_expired" };
    }

    return {
      ok: true,
      claims: payload as Record<string, unknown>,
      expiresAt: payload.exp,
    };
  } catch (error) {
    return { ok: false, reason: failureReason(error) };
  }
}
