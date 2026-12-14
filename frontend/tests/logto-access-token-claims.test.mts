import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT } from "../../scripts/logto-access-token-claims.mjs";

async function runClaims(context: unknown) {
  // Mirrors Logto 1.40.1 `runScriptFunctionInLocalVm(script, "getCustomJwtClaims", payload)`.
  const getCustomJwtClaims = runInNewContext(
    `${NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT};getCustomJwtClaims;`,
    {},
  );
  assert.equal(typeof getCustomJwtClaims, "function");
  const result = await runInNewContext(
    "(async () => getCustomJwtClaims(payload))()",
    { getCustomJwtClaims, payload: { context } },
    { timeout: 3000 },
  );
  // Objects created inside node:vm have a different realm prototype; mimic
  // Logto serializing the returned claims into the signed JWT payload.
  return JSON.parse(JSON.stringify(result));
}

test("Logto API custom claims emit verified email and name for verified users", async () => {
  const claims = await runClaims({
    user: { primaryEmail: "verified@example.test", name: "Verified User" },
  });
  assert.deepEqual(claims, {
    email: "verified@example.test",
    email_verified: true,
    name: "Verified User",
  });
});

test("Logto API custom claims never assert email_verified=true without a primary email", async () => {
  assert.deepEqual(await runClaims({ user: {} }), { email_verified: false });
  assert.deepEqual(await runClaims({ user: { primaryEmail: "", name: "No Email" } }), {
    email_verified: false,
    name: "No Email",
  });
  assert.deepEqual(await runClaims({}), { email_verified: false });
});
