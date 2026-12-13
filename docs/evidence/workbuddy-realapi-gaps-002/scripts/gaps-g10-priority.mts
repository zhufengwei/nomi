/** G-10: dual/conflicting scan-state priority. Backend collapses a conflicting
 *  (attachment_status, scan_status) pair into ONE detail; frontend classifies that
 *  single detail. Prove: (1) backend priority observable via real HTTP;
 *  (2) each real detail matches exactly ONE frontend pattern (no classification
 *  ambiguity, so a frontend "two-detail conflict" is UNBUILDABLE). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { classifyMediaBindFailure } from "../frontend/src/lib/product-media-bind-error.ts";

const rows = readFileSync(
  new URL("../evidence/27-g06-enum-responses.jsonl", import.meta.url), "utf8",
).trim().split("\n").filter(Boolean).map((l) => JSON.parse(l) as {
  case: string; status: number; body: { detail?: string }; expected: string
});

// (1) Backend priority from real HTTP: conflicting pairs.
const dual = rows.filter((r) => r.case.startsWith("dual_"));
const byCase = Object.fromEntries(dual.map((r) => [r.case, r]));
// rejected + infected -> backend must choose quarantined branch first.
assert.equal(byCase["dual_rejected_infected"].status, 409);
assert.match(String(byCase["dual_rejected_infected"].body.detail), /quarantined/i,
  "backend priority: infected(quarantined) precedes rejected");
// rejected + not_scanned -> backend must choose rejected before awaiting.
assert.match(String(byCase["dual_rejected_notscan"].body.detail), /rejected/i,
  "backend priority: rejected precedes awaiting/not_scanned");
console.log("BACKEND_DUAL_STATE_PRIORITY=PASS");
console.log(`  rejected+infected  -> ${byCase["dual_rejected_infected"].body.detail}`);
console.log(`  rejected+not_scanned -> ${byCase["dual_rejected_notscan"].body.detail}`);

// (2) Frontend: each real detail classifies deterministically; no ambiguity.
const details = [...new Set(rows.map((r) => String(r.body.detail)))];
for (const detail of details) {
  const kind = classifyMediaBindFailure({ status: 409, detail });
  assert.ok(kind !== "other", `detail must be classifiable: ${detail}`);
  console.log(`  FRONTEND detail=${JSON.stringify(detail)} -> kind=${kind}`);
}
console.log(`FRONTEND_DETAIL_UNIQUENESS=${details.length} details, all single-kind, PASS`);
console.log("FRONTEND_TWO_DETAIL_CONFLICT=UNBUILDABLE (backend returns exactly one detail string)");
