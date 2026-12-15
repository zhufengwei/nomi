import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, apiErrorMessage } from "../src/lib/api.ts";
import {
  EnterpriseProfileRequestController,
  enterpriseProfileView,
} from "../src/lib/enterprise-profile-request.ts";

interface Profile {
  enterprise_id: string;
  legal_name: string;
}

const profileA: Profile = { enterprise_id: "A", legal_name: "Alpha Co" };
const profileB: Profile = { enterprise_id: "B", legal_name: "Beta Co" };

test("500 failure leaves loading and exposes a visible terminal error with retry that succeeds", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();

  const firstAttempt = controller.start("A");
  assert.ok(firstAttempt);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  const failure = apiErrorMessage(new ApiError(500, "Backend unavailable"));
  assert.equal(controller.fail(firstAttempt, failure), true);

  const failedView = enterpriseProfileView(controller.getState(), "A");
  assert.equal(failedView.loading, false, "failure must be a terminal state, not permanent loading");
  assert.equal(failedView.profile, null);
  assert.equal(failedView.error, "Backend unavailable");
  assert.equal(failedView.canRetry, true);

  const retryAttempt = controller.start("A");
  assert.ok(retryAttempt);
  assert.notEqual(retryAttempt.attempt, firstAttempt.attempt);
  assert.equal(enterpriseProfileView(controller.getState(), "A").loading, true);
  assert.equal(enterpriseProfileView(controller.getState(), "A").error, "");

  assert.equal(controller.succeed(retryAttempt, profileA), true);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: false,
    profile: profileA,
    error: "",
    canRetry: false,
  });
});

test("switching enterprise A to B shows only B and does not expose A data or errors", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const tokenA = controller.start("A");
  assert.ok(tokenA);
  controller.fail(tokenA, "A failed");

  const tokenB = controller.start("B");
  assert.ok(tokenB);
  const loadingB = enterpriseProfileView(controller.getState(), "B");
  assert.deepEqual(loadingB, { loading: true, profile: null, error: "", canRetry: false });

  assert.equal(controller.succeed(tokenB, profileB), true);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "B"), {
    loading: false,
    profile: profileB,
    error: "",
    canRetry: false,
  });
});

test("a slow response for enterprise A arriving after B cannot overwrite B or clear B loading", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const tokenA = controller.start("A");
  assert.ok(tokenA);
  const tokenB = controller.start("B");
  assert.ok(tokenB);

  // A arrives late while B is still loading: ignored, B stays loading.
  assert.equal(controller.succeed(tokenA, profileA), false);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "B"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  assert.equal(controller.succeed(tokenB, profileB), true);
  // A's stale success or stale error after B loaded must not replace B.
  assert.equal(controller.succeed(tokenA, profileA), false);
  assert.equal(controller.fail(tokenA, "A failed late"), false);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "B"), {
    loading: false,
    profile: profileB,
    error: "",
    canRetry: false,
  });
});

test("a stale response from a prior attempt of the same enterprise cannot override a retry", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const firstAttempt = controller.start("A");
  assert.ok(firstAttempt);
  const retryAttempt = controller.start("A");
  assert.ok(retryAttempt);

  assert.equal(controller.fail(firstAttempt, "stale failure"), false);
  assert.equal(enterpriseProfileView(controller.getState(), "A").loading, true);
  assert.equal(enterpriseProfileView(controller.getState(), "A").error, "");

  assert.equal(controller.succeed(firstAttempt, profileA), false);
  assert.equal(controller.succeed(retryAttempt, { ...profileA, legal_name: "Alpha Retry" }), true);
  assert.equal(enterpriseProfileView(controller.getState(), "A").profile?.legal_name, "Alpha Retry");
});

test("switching selection hides previous enterprise data or error before the new request starts", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const tokenA = controller.start("A");
  assert.ok(tokenA);
  controller.succeed(tokenA, profileA);

  // Before React runs the effect for B, the selected ID is B while state still holds A.
  assert.deepEqual(enterpriseProfileView(controller.getState(), "B"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  const tokenA2 = controller.start("A");
  assert.ok(tokenA2);
  controller.fail(tokenA2, "A failed");
  assert.deepEqual(enterpriseProfileView(controller.getState(), "B"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });
});

test("dispose suppresses stale updates after unmount and activate restores after Strict Mode replay", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const tokenA = controller.start("A");
  assert.ok(tokenA);
  controller.dispose();

  assert.equal(controller.succeed(tokenA, profileA), false);
  assert.equal(controller.fail(tokenA, "late failure"), false);
  assert.equal(controller.start("B"), null);

  controller.activate();
  const tokenB = controller.start("B");
  assert.ok(tokenB);
  assert.equal(controller.succeed(tokenB, profileB), true);
  assert.equal(enterpriseProfileView(controller.getState(), "B").profile, profileB);
});

test("save result only updates the currently loaded enterprise", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const tokenA = controller.start("A");
  assert.ok(tokenA);
  controller.succeed(tokenA, profileA);

  assert.equal(controller.updateProfile("A", { ...profileA, legal_name: "Alpha Saved" }), true);
  assert.equal(enterpriseProfileView(controller.getState(), "A").profile?.legal_name, "Alpha Saved");
  assert.equal(controller.updateProfile("B", profileB), false);
  assert.equal(enterpriseProfileView(controller.getState(), "A").profile?.legal_name, "Alpha Saved");
});
