import assert from "node:assert/strict";
import test from "node:test";

import { ProductDetailRequestTracker } from "../src/lib/product-detail-tracker.ts";

test("a delayed response for product A cannot overwrite the newer product B", () => {
  const tracker = new ProductDetailRequestTracker<string>();
  tracker.select("A");
  tracker.select("B");

  assert.deepEqual(tracker.resolve("B", "detail-b"), {
    productId: "B",
    detail: "detail-b",
  });
  assert.equal(tracker.resolve("A", "detail-a"), null);
  assert.equal(tracker.fail("A"), false);
  assert.equal(tracker.fail("B"), true);
});

test("disposing the tracker suppresses stale state and error updates", () => {
  const tracker = new ProductDetailRequestTracker<string>();
  tracker.select("A");
  tracker.dispose();

  assert.equal(tracker.resolve("A", "detail-a"), null);
  assert.equal(tracker.fail("A"), false);
});

test("reset clears the selection until a new product is chosen", () => {
  const tracker = new ProductDetailRequestTracker<string>();
  tracker.select("A");
  tracker.reset();

  assert.equal(tracker.resolve("A", "detail-a"), null);
  tracker.select("B");
  assert.deepEqual(tracker.resolve("B", "detail-b"), {
    productId: "B",
    detail: "detail-b",
  });
});

test("activate restores a tracker after a React Strict Mode effect replay", () => {
  const tracker = new ProductDetailRequestTracker<string>();
  tracker.dispose();
  tracker.activate();
  tracker.select("A");

  assert.equal(tracker.resolve("A", "detail-a")?.productId, "A");
});
