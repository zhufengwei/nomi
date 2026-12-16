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

test("clearing selection publishes idle immediately and reselecting A publishes loading before the new request resolves", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const snapshots: Array<ReturnType<typeof controller.getState>> = [];
  const unsubscribe = controller.subscribe(() => snapshots.push(controller.getState()));

  const firstA = controller.start("A");
  assert.ok(firstA);
  assert.equal(controller.succeed(firstA, profileA), true);

  // Selection cleared: reset must publish idle synchronously so React cannot keep A/loaded.
  controller.reset();
  assert.equal(controller.getState().profile, null);
  assert.equal(controller.getState().status, "idle");
  assert.equal(snapshots.at(-1)?.status, "idle");
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  // Re-select A: start publishes the new loading attempt synchronously, before any response.
  const secondA = controller.start("A");
  assert.ok(secondA);
  assert.notEqual(secondA.attempt, firstA.attempt);
  assert.equal(snapshots.at(-1)?.enterpriseId, "A");
  assert.equal(snapshots.at(-1)?.status, "loading");
  assert.equal(snapshots.at(-1)?.profile, null);
  assert.equal(snapshots.at(-1)?.attempt, secondA.attempt);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  // Old A response from the previous selection/attempt is stale; only the fresh response renders.
  assert.equal(controller.succeed(firstA, profileA), false);
  assert.equal(enterpriseProfileView(controller.getState(), "A").profile, null);
  assert.equal(controller.succeed(secondA, { ...profileA, legal_name: "Alpha Re-selected" }), true);
  assert.equal(enterpriseProfileView(controller.getState(), "A").profile?.legal_name, "Alpha Re-selected");

  unsubscribe();
  const publishedBeforeUnsubscribe = snapshots.length;
  controller.reset();
  assert.equal(snapshots.length, publishedBeforeUnsubscribe);
});

test("A → B → A ignores delayed old A and B responses and never renders the old A profile", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const oldA = controller.start("A");
  assert.ok(oldA);
  assert.equal(controller.succeed(oldA, profileA), true);

  // Switch A → B; B request starts and is still pending when switching back to A.
  const pendingB = controller.start("B");
  assert.ok(pendingB);
  const loadingB = enterpriseProfileView(controller.getState(), "B");
  assert.deepEqual(loadingB, { loading: true, profile: null, error: "", canRetry: false });

  const newA = controller.start("A");
  assert.ok(newA);
  assert.notEqual(newA.attempt, oldA.attempt);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  // Delayed old A and pending B responses/errors are stale and must not overwrite the new A loading state.
  assert.equal(controller.succeed(oldA, profileA), false);
  assert.equal(controller.fail(pendingB, "B failed late"), false);
  assert.equal(controller.succeed(pendingB, profileB), false);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  // Fresh A response reflects the current membership/profile state after reselection.
  assert.equal(controller.succeed(newA, { ...profileA, legal_name: "Alpha Post-Permission Change" }), true);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: false,
    profile: { ...profileA, legal_name: "Alpha Post-Permission Change" },
    error: "",
    canRetry: false,
  });
});

test("A → loaded B → A hides the previously loaded A profile while the new A request is pending", () => {
  const controller = new EnterpriseProfileRequestController<Profile>();
  const oldA = controller.start("A");
  assert.ok(oldA);
  assert.equal(controller.succeed(oldA, profileA), true);

  const tokenB = controller.start("B");
  assert.ok(tokenB);
  assert.equal(controller.succeed(tokenB, profileB), true);
  assert.equal(enterpriseProfileView(controller.getState(), "B").profile?.legal_name, "Beta Co");

  // Re-select A: B start already cleared the old A profile from the store; new A starts loading.
  const newA = controller.start("A");
  assert.ok(newA);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  // A delayed B success/failure and the original A token must not resurrect old data or errors.
  assert.equal(controller.succeed(tokenB, profileB), false);
  assert.equal(controller.fail(tokenB, "B late failure"), false);
  assert.equal(controller.succeed(oldA, profileA), false);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: true,
    profile: null,
    error: "",
    canRetry: false,
  });

  assert.equal(controller.fail(newA, "A reload failed"), true);
  assert.deepEqual(enterpriseProfileView(controller.getState(), "A"), {
    loading: false,
    profile: null,
    error: "A reload failed",
    canRetry: true,
  });
});
