export const ACCESS_TOKEN_COOKIE = "nomi_pa_access_token";
export const ID_TOKEN_COOKIE = "nomi_pa_id_token";
export const STATE_COOKIE = "nomi_pa_oidc_state";
export const NONCE_COOKIE = "nomi_pa_oidc_nonce";
export const VERIFIER_COOKIE = "nomi_pa_oidc_verifier";
export const RETURN_TO_COOKIE = "nomi_pa_return_to";

export const API_PREFIX = "/api/v1";

export function apiBaseUrl(): string {
  return (process.env.NOMI_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
}

export function oidcSettings() {
  return {
    issuer: process.env.NOMI_OIDC_ISSUER,
    authorizationEndpoint: process.env.NOMI_OIDC_AUTHORIZATION_ENDPOINT,
    tokenEndpoint: process.env.NOMI_OIDC_TOKEN_ENDPOINT,
    endSessionEndpoint: process.env.NOMI_OIDC_END_SESSION_ENDPOINT,
    clientId: process.env.NOMI_OIDC_CLIENT_ID,
    clientSecret: process.env.NOMI_OIDC_CLIENT_SECRET,
    redirectUri: process.env.NOMI_OIDC_REDIRECT_URI,
    scope: process.env.NOMI_OIDC_SCOPE || "openid profile email",
    resource: process.env.NOMI_OIDC_RESOURCE,
  };
}

export function sessionCookieOptions(maxAge: number) {
  const secureEnv = process.env.NOMI_SESSION_COOKIE_SECURE;
  return {
    httpOnly: true,
    secure: secureEnv ? secureEnv === "true" : process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path: "/api/platform-admin",
    maxAge,
  };
}

export function safeReturnTo(value: string | null | undefined): string {
  if (value && value.startsWith("/platform-admin/") && !value.startsWith("//")) {
    return value;
  }
  return "/platform-admin/overview";
}
