import assert from "node:assert/strict";
import test from "node:test";

import { ApiError } from "../src/lib/api.ts";
import { productVersionConflict } from "../src/lib/product-conflict.ts";

test("recognises the backend product_version_conflict payload", () => {
  const conflict = productVersionConflict(new ApiError(409, {
    code: "product_version_conflict",
    message: "Product configuration changed; reload before saving",
    current_configuration_version: 7,
  }));

  assert.deepEqual(conflict, {
    message: "Product configuration changed; reload before saving",
    currentConfigurationVersion: 7,
  });
});

test("other 409 conflicts are not presented as product version conflicts", () => {
  assert.equal(productVersionConflict(new ApiError(409, {
    code: "model_referenced",
    message: "Model is referenced by a group production and cannot be deleted",
  })), null);
  assert.equal(productVersionConflict(new ApiError(409, "File is already linked to this target")), null);
});

test("only a 409 ApiError can be a version conflict", () => {
  const conflictPayload = {
    code: "product_version_conflict",
    message: "changed",
    current_configuration_version: 2,
  };
  assert.equal(productVersionConflict(new ApiError(403, conflictPayload)), null);
  assert.equal(productVersionConflict(new Error("network failed")), null);
  assert.equal(productVersionConflict(conflictPayload), null);
  assert.equal(productVersionConflict(null), null);
});

test("a missing current version is tolerated", () => {
  const conflict = productVersionConflict(new ApiError(409, {
    code: "product_version_conflict",
    message: "   ",
  }));

  assert.deepEqual(conflict, {
    message: "Product configuration changed; reload before saving",
    currentConfigurationVersion: null,
  });
});
