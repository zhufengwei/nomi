/**
 * NOMI API access-token custom JWT claims for Logto 1.40.1.
 *
 * Logto's default API access token does NOT include user profile claims such as
 * email/name. NOMI's FastAPI verifies the signed access token and relies on
 * `email` + `email_verified` from that signed token (never on browser headers
 * or an unverified ID token). This script is installed as the Logto
 * `jwt.accessToken` customizer so the claims are cryptographically bound to
 * the access token Logto issues for the NOMI API resource.
 *
 * Logto's own OIDC `email_verified` claim is `Boolean(user.primaryEmail)` (in
 * Logto, a primary email only exists after the sign-up/verification flow has
 * verified it). We mirror that mapping explicitly and never emit `true`
 * without a primary email. SMS/phone verification is intentionally not
 * supported by NOMI and is never emitted here.
 *
 * Contract for Logto 1.40.1 (`JwtCustomizerLibrary.runScriptInLocalVm`):
 * the script must define a top-level `getCustomJwtClaims` function and return
 * a plain object merged into the signed access token. Default token claims are
 * preserved and cannot be overridden.
 */
export const NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT = `const getCustomJwtClaims = async ({ context }) => {
  const user = (context && context.user) || {};
  const claims = {};
  if (user.primaryEmail) {
    claims.email = user.primaryEmail;
    claims.email_verified = true;
  } else {
    claims.email_verified = false;
  }
  if (user.name) {
    claims.name = user.name;
  }
  return claims;
};`;
