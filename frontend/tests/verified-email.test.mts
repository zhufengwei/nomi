import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, apiErrorMessage } from "../src/lib/api.ts";

test("verified_email_required 403 shows the specific email-verification message", () => {
  const error = new ApiError(403, {
    code: "verified_email_required",
    message:
      "A verified email address is required to create an enterprise. Verify your email with the identity provider and sign in again. SMS/phone verification is not supported.",
  });
  const message = apiErrorMessage(error);
  assert.match(message, /未完成邮箱验证/);
  assert.match(message, /不支持短信或手机号验证/);
  assert.doesNotMatch(message, /没有执行此操作的权限/);
});

test("other 403 ApiErrors keep the generic permission message", () => {
  assert.equal(
    apiErrorMessage(new ApiError(403, "Active enterprise membership required")),
    "当前账号没有执行此操作的权限。",
  );
});
