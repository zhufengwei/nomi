/**
 * NOMI API access-token custom JWT claims for Logto 1.40.1.
 *
 * Logto's default API access token does NOT include user profile claims such as
 * optional profile claims. NOMI's FastAPI authenticates by the signed `sub`
 * and never requires email claims. This script is installed as the Logto
 * `jwt.accessToken` customizer so the claims are cryptographically bound to
 * the access token Logto issues for the NOMI API resource.
 *
 * Username is the end-user sign-in identifier. Email remains optional profile
 * data; its verification state is mirrored only when a primary email exists.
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
  if (user.name || user.username) {
    claims.name = user.name || user.username;
  }
  if (user.username) {
    claims.preferred_username = user.username;
  }
  return claims;
};`;
