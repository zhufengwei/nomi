/** Feed G-06 REAL HTTP enum responses through the shipped frontend contract module. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  MEDIA_BIND_RETRY_ENABLED,
  classifyMediaBindFailure,
  mediaBindErrorMessage,
  mediaBindMessageLevel,
} from "../frontend/src/lib/product-media-bind-error.ts";

const lines = readFileSync(
  new URL("../evidence/27-g06-enum-responses.jsonl", import.meta.url), "utf8",
).trim().split("\n").filter(Boolean);
let checked = 0;
const seen = new Set<string>();
for (const line of lines) {
  const row = JSON.parse(line) as { case: string; status: number; body: Record<string, unknown>; expected: string };
  assert.equal(row.status, 409, `${row.case} must be 409`);
  const err = { status: row.status, detail: row.body.detail };
  const kind = classifyMediaBindFailure(err);
  const detail = typeof row.body.detail === "string" ? row.body.detail : null;
  const text = mediaBindErrorMessage(kind, detail);
  assert.equal(kind, row.expected, `${row.case} classification`);
  assert.equal(MEDIA_BIND_RETRY_ENABLED, false, "no auto retry");
  if (kind === "awaiting_scan") {
    assert.equal(mediaBindMessageLevel(kind), "info");
    assert.match(text, /等待安全扫描/);
  } else {
    assert.notEqual(mediaBindMessageLevel(kind), "info");
    assert.doesNotMatch(text, /等待安全扫描/);
    assert.doesNotMatch(text, /重试绑定/);
  }
  seen.add(kind);
  checked += 1;
  console.log(`${row.case} | HTTP ${row.status} | kind=${kind} | level=${mediaBindMessageLevel(kind)} | detail=${detail}`);
}
assert.equal(checked, 8);
console.log(`G06_ENUM_CLASSIFY_ASSERTIONS=${checked}/8 PASS`);
console.log(`KINDS_SEEN=${[...seen].sort().join(",")}`);
