import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT } from "../../scripts/logto-access-token-claims.mjs";

async function runClaims(context: unknown) {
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
  return JSON.parse(JSON.stringify(result));
}

test("Logto API custom claims expose username for username-only accounts", async () => {
  const claims = await runClaims({
    user: { username: "nomi_buyer_01", name: "" },
  });
  assert.deepEqual(claims, {
    name: "nomi_buyer_01",
    preferred_username: "nomi_buyer_01",
  });
});

test("Logto API custom claims do not emit email or email_verified", async () => {
  assert.deepEqual(await runClaims({ user: {} }), {});
  assert.deepEqual(
    await runClaims({ user: { primaryEmail: "legacy@example.test", username: "legacy_user" } }),
    { name: "legacy_user", preferred_username: "legacy_user" },
  );
  assert.deepEqual(await runClaims({}), {});
});
