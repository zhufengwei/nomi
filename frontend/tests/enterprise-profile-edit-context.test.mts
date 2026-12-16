import assert from "node:assert/strict";
import test from "node:test";

import { isEnterpriseEditCurrent } from "../src/lib/enterprise-profile-edit-context.ts";

test("edit context is current only for the same selected enterprise", () => {
  assert.equal(isEnterpriseEditCurrent("enterprise-a", "enterprise-a"), true);
  assert.equal(isEnterpriseEditCurrent("enterprise-a", "enterprise-b"), false);
  assert.equal(isEnterpriseEditCurrent("enterprise-a", null), false);
  assert.equal(isEnterpriseEditCurrent(null, "enterprise-a"), false);
  assert.equal(isEnterpriseEditCurrent(null, null), false);
  assert.equal(isEnterpriseEditCurrent("", ""), false);
  assert.equal(isEnterpriseEditCurrent("enterprise-a", ""), false);
  assert.equal(isEnterpriseEditCurrent(" ", " "), false);
});
