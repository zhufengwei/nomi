import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, apiErrorMessage } from "../src/lib/api.ts";

test("username-only account permission errors remain explicit and generic", () => {
  assert.equal(
    apiErrorMessage(new ApiError(403, "Active enterprise membership required")),
    "当前账号没有执行此操作的权限。",
  );
});

test("legacy email-verification policy errors are no longer treated as a NOMI gate", () => {
  const error = new ApiError(403, { code: "verified_email_required", message: "Legacy provider policy" });
  assert.equal(apiErrorMessage(error), "当前账号没有执行此操作的权限。");
});
