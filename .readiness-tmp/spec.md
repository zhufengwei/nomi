# Enterprise Upload Lifecycle V1 — Security Acceptance Specification

> **Status: DESIGN-LEVEL ACCEPTANCE SPECIFICATION — NOT IMPLEMENTED, NOT TESTED, NOT MIGRATED.**
>
> **Revision 9** — baselines: PR #8 head `2c49117` (COORD-012/013 B.2 blocker metric, §11.28) on PR #6
> `71a1342` (OWN-044). Supersedes revision 8 (`4fe4eac`), revision 7 (`2cf916e`), revision 6
> (`d78d612`), revision 5 (`f5ae09e`), revision 4 (`c24b927`) and revision 3 (`1ceae75`). Revision 9
> adds the standalone `version_metadata.precheck_multiple_pairs` metric: a B.2 global blocker view over
> **all** versions, deliberately outside the D.2 partition (it may overlap `partial_metadata`), plus the
> #99 fixture that proves the overlap and that the partition equations are unchanged.
>
> This document does **not** restate or replace the design. It converts the security requirements
> already described in `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` (Revision 5 + OWN-029 addendum) and
> `ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql` into executable, individually verifiable acceptance
> criteria, and records what is **not** yet covered.
>
> **Verified baseline of this revision**
> - Design head: **`2c4911793bd0eea350436aa9e28fce2097a34613`**
>   (`design/enterprise-upload-lifecycle-v1`). Design doc **205,605 B**; DDL draft **222,883 B**;
>   read-only preview `ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql` **13,121 B** (all STATUS:
>   DESIGN ONLY / NOT EXECUTED)
> - Parent baseline: PR #6 `fix/nomi-core-acceptance-v1` @ **`71a1342ac4e037726832fcb3749ec7626006d340`**
>   (PR #8's recorded base is still the merge-base `9de9b20`; the branch tree intentionally does not
>   vendor PR #6 implementation code — see §7.1)
> - PR #2 head `4610327fa8f9c47b57696e0370f18be96603bfa2`
> - Superseded baselines kept only in the delta log (§7): `72bcfc2`, `2ac0611`, `d78d612`, `f5ae09e`,
>   `c24b927`, `dfcb8e2`, `8dcc548`, `87614bd`, `3c0de0f`, `44cd17b`, `50e4e74`
>
> Scope: enterprise-owned uploads for product media and future enterprise file use cases.
> References: Issue #7 (product-media decoupling), PR #8 (design proposal), Issue #9 (AUDIT-001).
> Every § reference and line number below was read from `2c49117`, not from an earlier commit.
> Revision 8 → 9 baseline change is docs-only: PR #8 `72bcfc2` → `2c49117` touches the design doc and
> the preview script only (DDL unchanged at 4,922 lines); no existing § or DDL anchor moved.
> PR #6 remains `71a1342`; the PR #6 file facts in §6 are unchanged.

---

## 0. How to read this spec

- **AC** = acceptance criterion; a single, checkable requirement. Each AC names its **risk**,
  **acceptance criteria**, **required tests**, **source (§ / DDL line)** and **status**.
- **Status vocabulary** (never mixed, never upgraded by prose):

  | Status | Meaning |
  |---|---|
  | `DESIGN ADDRESSED` | The design/DDL text covers it. No application code exists. |
  | `TEST DEFINED — NOT RUN` | A test exists on paper. No CI run id is linked. |
  | `SUBMITTER REPORTED` | The design document points at a report by the change author. **Not independent reproduction.** |
  | `IMPLEMENTED (branch)` | Code exists on an unmerged branch. Branch + SHA must be named. |
  | `CODE SUBMITTED — NOT ACCEPTED` | Code exists on a branch (here: an upstream/base branch in this tree) but has **not** been independently reviewed or accepted. It does not close the risk. |
  | `VERIFIED` | Reproduced independently with a linked run id, the exact command, its output and its exit code. |
  | `GAP` | Not covered anywhere yet. Blocks acceptance. |

- **Rule 1.** No AC may be marked `VERIFIED` without a run id, a reproducible command, its output and
  its exit code. A design statement is never evidence of implementation.
- **Rule 2.** A sentence in a design document saying "probes were executed and recorded in report X" is
  `SUBMITTER REPORTED`, never `VERIFIED`. This applies to the PG16 evidence in §11.26 and §11.27.
- **Rule 3.** `IMPLEMENTED (branch)` requires a named branch and SHA. "Plans to change PR #6" is a plan,
  not an implementation.
- **Rule 4.** A green CI run is evidence **only** for what that run executes. PR #6 workflows validate
  PR #6 branch code (role bootstrap, grant precheck, ACL/fixture gates); they never execute the PR #8
  design DDL. See §6.1.
- **Rule 5.** **A table-level privilege matrix is not a complete least-privilege proof.** Schema-level
  `CREATE` is a separate boundary: every `has_table_privilege` check can be green while `nomi_runtime`
  still holds effective `CREATE` on a business schema, directly or through `PUBLIC`, and can install
  objects there. Every ACL claim must state which boundary it proves (AC-12).

---

## 1. Coverage map

| # | Dimension | Source | AC | Overall status |
|---|---|---|---|---|
| 1 | Upload-token storage & trust boundary | §4.3, §11.18, §11.25 (L1351) | AC-01 | DESIGN ADDRESSED; tests NOT RUN |
| 2 | Member permission & concurrent de-authorization at completion | §4.1, §11.26 (L1392), §11.27 (L1437) | AC-02 | DESIGN ADDRESSED; tests 61–70 NOT RUN |
| 3 | Consumed-session replay, revocation, idempotency | §4.3, §4.8, §11.25, §11.26.3 | AC-03 | DESIGN ADDRESSED; tests NOT RUN |
| 4 | File-asset enterprise ownership & cross-tenant isolation | §9.1, §10.3; DDL L701 | AC-04 | DESIGN ADDRESSED; tests 109–114, 117–122 NOT RUN |
| 5 | Scan state, download authorization, legacy attachment compatibility | §9.2, §9.5, §10.5–10.8; DDL L835 | AC-05 | DESIGN ADDRESSED; tests 105–108, 115–116 NOT RUN |
| 6 | Least privilege: runtime / scanner / maintenance | §11.12, §11.16–11.23; DDL L3683 | AC-06 | **PARTIAL** — role attributes / membership / table ACL `IMPLEMENTED (branch 71a1342)` + green CI; **schema CREATE is OPEN** until AC-12 runs |
| 7 | PG16 negative & concurrency tests, post-deploy re-check | §6, §10.13, §11.19, §11.23, §11.27 | AC-07 | TEST DEFINED — NOT RUN |
| — | **Schema CREATE effective privilege** | **OWN-045**; DDL L3847/L3854/L3859, L4382/L4389/L4394 | **AC-12** | DESIGN ADDRESSED; PR #6 side `CODE SUBMITTED — NOT ACCEPTED`; tests 92–97 NOT RUN |
| — | **Migration / backfill recovery & idempotent rerun** | PART B/D/H; §11.2; §11.28 preview | **AC-13** | TEST DEFINED — NOT RUN; tests 98–104 |
| — | OWN-018 upload-session token capability | §11.25 | AC-01, AC-03 | DESIGN ADDRESSED |
| — | OWN-019 completion vs membership revocation | §11.26 | AC-02, AC-03 | DESIGN ADDRESSED |
| — | **OWN-022 application gate before replay** | **§11.27 P2-A**; DDL L1717 | **AC-09** | DESIGN ADDRESSED; tests 81–84 NOT RUN |
| — | **OWN-024 membership write ACL** | **§11.27 P2-B**; DDL L3293, L3683 | **AC-10** | DESIGN ADDRESSED; tests 71–80 NOT RUN |
| — | **OWN-029 complete-set gate (4 E.11 writers)** | **§11.27 (OWN-029)**; DDL L4137, L4487/L4488 | **AC-11** | DESIGN ADDRESSED; tests 85–91 NOT RUN |

Revision-1 corrections carried forward: OWN-019 is **recorded** (§11.26), not a gap; replay is not a
revocation-proof capability; a design claim of executed probes is not test evidence.
Revision-2 corrections carried forward: the **canonical lock order is enterprise before membership**,
and OWN-022 / OWN-024 / OWN-029 are independently testable requirements.
Revision-3 change: no design semantics changed (the two upstream steps were comment-only); the baseline
and every DDL anchor were re-verified, and the CI evidence is now attributed per workflow (§6.1).
Revision-4 change (remote `c24b927`, superseded here): schema CREATE became standalone AC-12 pinned to
`dfcb8e2`, Rule 5 and R-17 were added, AC-06 was narrowed to PARTIAL, and the PR #10 CI snapshot was
corrected to "0 `pull_request` checks, 3 `push` runs".
Revision-5 change: the base follows PR #8 `381d3da` / PR #6 `71a1342`, every DDL and PR #6 anchor is
re-grepped there, AC-12 is extended to tests 92–97, and AC-13 plus numbered legacy/owner/cross-tenant
tests close the remaining acceptance gaps. No design semantics changed.
Revision-6 change: fixes the §3 drift-number contradiction and completes the matrices that revision 5
left descriptive — legacy `pending`/`error` mapping and denial (115–116), shared positive control with
three-condition revocation (117–120), and authorized/unauthorized maintenance owner change (121–122).
No design semantics changed; no test was run.
Revision-7 change: replaces the non-existent "dry-run switch" assumption with the §11.28 read-only
preview contract (tests 99/100/102 executable), narrows #115 to the D.3 mapping table (two `error`
source rows map to `unknown`), defines the F.5b anchor (IF L4487 / FOREACH L4488 / comment L4473), and
records the PR #8↔PR #6 dependency boundary. No design semantics changed; no test was run.
Revision-8 change: applies COORD-011's pre-submission review — pure SELECT/CTE statement rule and psql
exit behavior, mutually exclusive per-stage partitions, #99 `alembic_version` assertion, #102
re-preview/quiescent-DB caveat, and the explicit no-rebase deployment precondition. No design semantics
changed; no test was run.
Revision-9 change: applies COORD-012/013 — adds `version_metadata.precheck_multiple_pairs` (distinct
versions with >1 distinct legacy pair, mirroring B.2, over all versions), states that it is outside the
D.2 partition and may overlap `partial_metadata`, and adds the #99 B.2 equality assertion plus the
partial+duplicate fixture. No design semantics changed; no test was run.

---

## 2. Acceptance criteria

### AC-01 — Upload token is stored non-reversibly and is not a bearer credential
**Risk.** If `token_hash` were usable as the token, anyone with SELECT on `upload_session` (runtime has
SELECT) could consume another account's session; a shared runtime login cannot authenticate an end user.

**Acceptance criteria.**
- **AC-01.1** The completion function takes only a raw client token and hashes it **inside** the
  SECURITY DEFINER body; the stored digest is never accepted as input.
  DDL L1611 (`nomi_complete_upload_session(p_raw_token text, …)`), digest at **L1655**
  (`v_token_hash := encode(sha256(convert_to(p_raw_token,'UTF8')),'hex')`). (§11.25.1–2)
- **AC-01.2** The raw token is high-entropy, never persisted, never returned, never logged; the API must
  not log the token header. (§11.25.3)
- **AC-01.3** `p_account_id` is an application assertion, not authentication; the DB only proves it
  equals `created_by_account_id` and that the recorded membership is an active writer. (§11.18, §11.26.1)
- **AC-01.4** The §11.25 threat-model rows are reproduced as explicit expectations: wrong / consumed /
  revoked / expired token rejected; hash-passed-as-token rejected; a fully compromised runtime is
  explicitly out of DB scope.
- **AC-01.5** The same token contract holds for **applicant-owned** sessions (no enterprise, no
  membership): account equality plus application binding replace the membership gate. (§11.27 P2-A)

**Required tests (NOT RUN).** §11.25 items 53–60.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-02 — Member permission and concurrent de-authorization at completion
**Risk.** A writer whose membership is revoked mid-flight could still complete; a viewer could complete;
completion could authorize against a stale snapshot after the revocation already committed.

**Acceptance criteria.**
- **AC-02.1** Writer role re-checked at **both** creation (E.3a) and consumption (E.4); viewer /
  inactive / non-member / other-tenant denied at both. (§4.1, §6)
- **AC-02.2** Creation locks the session's recorded membership row and the enterprise row `FOR SHARE`,
  then validates status/role **under the lock**. (§11.26.1)
- **AC-02.3** Completion locks the session row `FOR UPDATE` first, then the enterprise and membership
  rows `FOR SHARE`, then re-validates. **No unlocked authorization read path may exist** in creation,
  completion or replay. (§11.26.2; DDL L1688)
- **AC-02.4** Enterprise suspension is locked `FOR SHARE` at completion: completion must not succeed
  after a committed suspension. (§11.26.5)
- **AC-02.5 — canonical lock order (re-verified at this baseline).**
  The order is **`upload_session → enterprise → enterprise_membership → supplier_application → file_asset`**.
  The enterprise row is taken **before** membership because the E.11 membership writers and the deferred
  owner guard lock the enterprise row first. Revision 1 of this spec stated
  `upload_session → enterprise_membership → enterprise → …`; that order is **wrong** at this baseline and
  would reintroduce the deadlock inversion the design is meant to avoid.
  Sources: §11.26 (lock order), §11.27 ("Lock order is enterprise first, then memberships"),
  DDL **L1316** (lock policy), **L1318** (canonical order), **L1688**, **L3309** (E.11 note).
- **AC-02.6** A bulk job touching membership **and** session rows must take session rows first; no
  inversion is permitted. (§11.26 deadlock analysis)
- **AC-02.7** Each denial path raises a stable, distinct error (e.g. `active writer membership required`,
  `session enterprise is no longer active`) and writes **no** asset/version/job rows.

**Required tests (NOT RUN).** Role matrix; §11.26 items **61–70**; §11.27 item **79** (writer vs share
locks in two real sessions, canonical order, no deadlock).

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`. The §11.26 two-session PG16 probes are
`SUBMITTER REPORTED` (external task report, no run id in the repo), not independently reproduced.

---

### AC-03 — Consumed-session replay, revocation, idempotency
**Risk.** Replaying a consumed token could duplicate assets/versions/jobs, or keep leaking ids after
revocation.

**Acceptance criteria.**
- **AC-03.1** Exact-content retry returns the **same** asset/version/(attachment)/`scan_job_id`; counts
  do not increase. (§11.25 replay)
- **AC-03.2** Changed-content retry (bytes/checksum/size/MIME/filename) is rejected. (§4.3, §6)
- **AC-03.3** `consumed_scan_job_id` is non-NULL whenever `consumed_at` is set; first completion returns
  the new id, exact replay the original; no path treats NULL as "no job". (§11.25)
- **AC-03.4** Two concurrent completions yield one consumption and at most one asset/version/job set
  (second waits, then replays). (§11.26 item 68)
- **AC-03.5 — replay is not a revocation-proof capability.** The consumed branch runs only after the
  authorization gate: account equality, session not revoked, not expired, membership still an active
  writer, enterprise still active. Revoking session or membership stops further replay; it does not roll
  back the completed rows, and the design does not claim to. (§11.26.3)
- **AC-03.6** Consumed sessions remain revocable (`NULL → timestamp`, one-way). "Consumption makes
  revocation impossible" is explicitly rejected. (§11.26.4)
- **AC-03.7** Product-image replay keeps its previous semantics (no application binding): account,
  enterprise and membership gate only. (§11.27 P2-A; §11.27 item 84)
- Note: the **application-specific** replay gate is AC-09, deliberately separate so it is testable alone.

**Required tests (NOT RUN).** §11.25 items 56, 58; §11.26 items 65–68; §11.27 items 81–84 (via AC-09).

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-04 — File-asset enterprise ownership and cross-tenant isolation
**Risk.** Legacy owner resolution depends on `supplier_application_attachment`; a session-only asset
would have no owner and shared reads could not resolve the owner side.

**Acceptance criteria.**
- **AC-04.1** `file_asset.owner_enterprise_id` is the single canonical owner for `enterprise_owned`
  assets, NOT NULL in that scope. (DDL **L701**; §9.1, §10.3)
- **AC-04.2** Owner is fixed at completion and immutable afterwards; change requires the controlled
  `nomi_maintenance` path; no session-settable GUC. (§9.1, §11.17)
- **AC-04.3** Client-supplied enterprise IDs never establish ownership; product/model/variant ownership
  is validated server-side. (§4.2)
- **AC-04.4** Owner mutation, listing, detail, version, content/download resolve through
  `owner_enterprise_id`, not the attachment table. (§10.3, §10.10)
- **AC-04.5** Cross-tenant reads require `visibility='shared'` **and** both sides' active factory
  relation **and** an active enterprise cooperation; `restricted` is never relaxed for a cooperating
  enterprise's admin. (§4.11, §10.8)
- **AC-04.6** Owner change is **only** the controlled `nomi_maintenance` path; a `SET ROLE`, session GUC,
  direct `UPDATE file_asset SET owner_enterprise_id`, or runtime write must fail (42501 / trigger).
- **AC-04.7** Cross-tenant binding of a `product` / `model` / `variant` / relation target to a foreign
  asset is rejected with **no rows written**, even when the caller supplies the target ids.
- **AC-04.8 — shared positive control and the three-condition matrix.** A foreign enterprise **may**
  read only when all three hold: `visibility='shared'`; both sides' factory relation is active; an
  active enterprise cooperation exists. A positive-control test must prove that exact combination is
  allowed, and each condition must be withdrawn individually to prove denial. The cooperating
  enterprise's admin is never exempt while the asset is `restricted`. (§4.11, §10.8)
- **AC-04.9 — controlled owner-change authorization.** The `nomi_maintenance` owner-change path must
  succeed **only** with a valid maintenance authorization row and the approver identity required by
  §11.16/§11.22; an unauthorized request, a missing/expired authorization, or an approver mismatch must
  fail, leave `owner_enterprise_id` unchanged, and write **no** success audit event.

**Required tests (NOT RUN).** #109 owner change via runtime → denied; #110 owner change via `SET ROLE` /
GUC → denied; #111 `restricted` asset read as cooperating enterprise owner/admin → denied; #112
cross-tenant product/model/variant/relation bind → rejected, zero rows; #113 member revocation does not
change owner (asset still owned, still readable by its enterprise); #114 backfill 0 or >1 owner
candidate → blocker, no silent pick; **#117** shared + both factory relations active + active
cooperation → foreign-enterprise read allowed (positive control); **#118** asset set to `restricted`
(cooperation still active) → denied, including the cooperating enterprise admin; **#119** one side's
factory relation deactivated → denied; **#120** cooperation inactive/absent → denied; **#121**
authorized `nomi_maintenance` owner change with a valid authorization row and approver → owner updated,
audit event written; **#122** maintenance request with no/expired authorization or approver mismatch →
denied, owner unchanged, no success audit event.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-05 — Scan state, download authorization, legacy attachment compatibility
**Risk.** Clean/available derived only from the attachment leg; legacy attachments must keep working;
a clean file must not become public.

**Acceptance criteria.**
- **AC-05.1** `file_asset_version_scan_state` is the single canonical verdict source, one row per
  version; attachment `scan_status` is a legacy projection. (DDL **L835**; §9.2, §10.5)
- **AC-05.2** Only an authenticated callback for the live lease, exact version, object and checksum may
  set clean/available; checksum equality spans `job = attachment = version = callback`. (§4.6, §11.19)
- **AC-05.3** Pending / error / timeout / revoked / expired / archived / deleted / unavailable versions
  cannot be bound or read. (§4.7)
- **AC-05.4** Clean does not grant visibility; `restricted` stays enforced for every reader. (§4.11)
- **AC-05.5** Download/version/content and product-media endpoints all use the canonical reader
  contract; legacy attachments keep working after migration. (§9.5, §10.7, §10.8)
- **AC-05.6 — legacy supplier_application_attachment compatibility.** A pre-migration attachment row
  (asset + version + attachment projection, no upload_session) remains readable and downloadable through
  the canonical reader after the scan-state backfill; its `scan_status` projection and canonical
  `file_asset_version_scan_state` agree, and a legacy row with no scan-state candidate is backfilled
  deterministically (never promoted to clean by default). Legacy **pending** and **error** rows follow
  the D.3 mapping table exactly — never clean/available: `pending`+`pending_validation` →
  `pending`/`unavailable`; `error`+`pending_validation` → `error`/`unavailable`;
  `error`+`rejected` and `error`+`deleted` → `unknown`/`unavailable`. The projection and canonical
  state agree after migration, and every non-clean state is denied for read/download by the canonical
  reader (AC-05.3's generic rule does not replace this legacy mapping test). No test may claim that
  every legacy `error` row becomes canonical `error`.

**Required tests (NOT RUN).** #105 legacy attachment upload/read/download through the canonical reader
before and after migration → identical bytes/metadata; #106 legacy clean projection after backfill →
`file_asset_version_scan_state` clean and readable, no false available; #107 legacy row with missing
scan-state candidate → deterministic backfill rule (no default clean); #108 legacy product-media
control case (existing #84 cross-check) → replay still returns the same ids; **#115** legacy
projections after backfill follow the D.3 mapping table exactly: `pending`+`pending_validation` →
`pending`/`unavailable`; `error`+`pending_validation` → `error`/`unavailable`; `error`+`rejected` and
`error`+`deleted` → `unknown`/`unavailable`; the legacy projection still matches its source row; never
clean/available; deterministic on rerun (the two `error` → `unknown` cases are asserted separately and
no claim is made that all `error` rows stay `error`); **#116** legacy pending/error read/download →
denied with a stable error and zero bytes, while the #105–#106 clean control still passes; blocked/legacy
regression matrix in §10.13 must pass.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-06 — Least privilege: runtime / scanner / maintenance
**Risk.** A shared runtime login with broad grants can bypass owner immutability, trigger functions or
ACL gates — including writing `enterprise_membership` directly (OWN-024).

**Acceptance criteria.**
- **AC-06.1** Runtime has no direct INSERT on `file_asset`/`file_asset_version`; owner writes go only
  through the SECURITY DEFINER completion function; runtime cannot `SET ROLE` to maintenance.
  (§11.12, §11.17)
- **AC-06.2** The owner-change trigger has **no** superuser exemption; only `nomi_maintenance` may
  change owner. (§11.17)
- **AC-06.3** Scanner boundary: claim/verdict functions are the only writers of canonical scan state;
  callback trust enforced by lease + checksum. (§11.18)
- **AC-06.4** The maintenance exception path requires explicit authorization rows and approver identity
  (§11.16, §11.22); the ACL matrix is machine-checked (§11.23).
- **AC-06.5** **Membership tables are writer-function-only** (OWN-024): F.1b revokes runtime/scanner/
  operator INSERT/UPDATE/DELETE/TRUNCATE and residual column ACLs on `enterprise_membership` and
  `enterprise_membership_event`, grants runtime SELECT, keeps maintenance's documented DELETE cleanup.
  (DDL **L3683**; §11.27 P2-B)
- **AC-06.6 — status must not be overstated.** The membership write-path protection is
  `IMPLEMENTED (branch)` on **PR #6 `71a1342`** for the grant script only (the switch and predicate are
  unchanged since `f5d6c63`; `9de9b201` added the OWN-033 catalog precheck and CI diagnostics, and
  `71a1342` adds the OWN-044 schema CREATE convergence/precheck); PR #8's F.1b/F.4b/F.5b remain
  `DESIGN ADDRESSED`. The API's direct-DML code path is unchanged until the E.11 functions are deployed;
  a hardened grant without the four functions must **not** happen (see AC-11). Schema CREATE is a
  separate boundary and is tracked in AC-12.
- **AC-06.7** Runtime has no effective `CREATE` on any non-system schema, including via `PUBLIC`; this is
  covered by AC-12 and must not be inferred from the table ACL matrix.

**Required tests.** §11.23 ACL matrix; runtime DML denied except `SELECT/INSERT/UPDATE(revoked_at)` on
upload_session; `SET ROLE` denied; membership DML denial per AC-10; schema CREATE per AC-12.

**Status:** **PARTIAL.** Role attributes / membership / table ACL: `IMPLEMENTED (branch 71a1342)` +
green CI, but not independently accepted. Schema CREATE: `CODE SUBMITTED — NOT ACCEPTED` on both PR #6
`71a1342` and PR #8 `2c49117` (AC-12); it must not be inferred from the table ACL matrix. **No AC here
is `VERIFIED`**, and AC-06 as a whole must not be marked `VERIFIED` / `ACCEPTED` while AC-12 is
unexecuted.

---

### AC-07 — PostgreSQL 16 negative & concurrency tests, post-deploy privilege re-verification
**Risk.** Passing API tests is not database proof; grants can regress after re-running init scripts.

**Acceptance criteria.**
- **AC-07.1** Negative tests run on a clean PG16 instance for every AC; results recorded with run ids.
  (§6, §10.13, §11.19)
- **AC-07.2** Concurrency tests cover: two completions on one token; revoke-during-completion;
  enterprise-suspend-during-completion; controlled writer vs E.3a/E.4 share locks; duplicate scan
  enqueue; concurrent callback / lease expiry. (§11.26 items 63, 68, 70; §11.27 item 79)
- **AC-07.3** **Post-deploy privilege re-verification:** after re-running role/default-grant scripts,
  runtime is non-superuser, non-owner, holds no DDL/ROLE admin, audit tables are INSERT/SELECT-only,
  membership tables are writer-function-only, and the §11.23 matrix still passes.
  (§11.23; AUDIT-001 NOMI-003/004)
- **AC-07.4** Every concurrency test runs in **two real connections** with an explicit `lock_timeout`;
  a single-session simulation is not a race test. (§11.26 item 63)
- **AC-07.5** CI evidence is bound to the exact commit **and** to what the workflow actually executes
  (Rule 4): a green PR #6 run is not evidence that the PR #8 design DDL works.
- **AC-07.6** Re-running the **old** grant script after hardening must fail the deployment gate
  (§11.27 item 80) — grant regression is a first-class failure, not a warning.

**Required tests.** §10.13 / §11.19 matrix + §11.26 matrix + §11.27 matrix (71–91) + post-grant re-run.

**Status:** `TEST DEFINED — NOT RUN`.

---

### AC-08 — OWN-019 closure record (completion vs membership revocation)
**Requirement.** Recorded in `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` **§11.26** (L1392): 5-point policy,
canonical lock order, deadlock analysis, tests 61–70. Mapped to **AC-02** and **AC-03**.
**Status:** `DESIGN ADDRESSED — tests 61–70 NOT RUN`. The PG16 two-session probe is `SUBMITTER REPORTED`
(`CLAUDE-PR8-UPLOAD-MEMBERSHIP-REVOCATION-RACE-FIX-001`), not independently reproduced.

---

### AC-09 — OWN-022: application gate before consumed replay
**Risk.** An applicant-owned session has no membership. Before this fix the consumed branch returned the
original ids **before** re-reading the application, so after the application was submitted — or its
applicant/enterprise binding changed — a holder of the raw token could still replay
attachment/asset/application identifiers for a record that can no longer change.

**Acceptance criteria.**
- **AC-09.1** E.4 performs the application gate for **every** `supplier_application_attachment` session,
  applicant- and enterprise-owned alike, **before** the consumed branch, under the canonical lock order.
  (§11.27 P2-A; DDL **L1717**)
- **AC-09.2** The gate locks the application `FOR SHARE` and re-validates existence, editable status
  (`draft` / `supplement_required`), applicant/enterprise binding and target binding.
- **AC-09.3** Once the application leaves editable status, exact replay is rejected with
  `application is no longer editable` and **returns no resource ids**.
- **AC-09.4** The idempotency window ends with the application's editable state; cross-submission
  idempotency belongs to the submit/revision API, not to upload replay.
- **AC-09.5** Product-image replay is unaffected (no application binding) — the control case must keep
  returning the same ids while account/enterprise/membership are unchanged (AC-03.7).
- **AC-09.6** No rollback of already-completed rows is implied or attempted.

**Required tests (NOT RUN).** §11.27 items **81** (applicant-owned: complete → submit → exact replay
rejected, no ids), **82** (enterprise-owned application session: same), **83** (applicant/enterprise
binding changed after completion → replay rejected), **84** (product_image control case → same ids).

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-10 — OWN-024: membership write ACL (runtime cannot write membership)
**Risk.** Before `f5d6c63`, PR #6's grant script did not list `enterprise_membership` /
`enterprise_membership_event` in the protected or business-DML exclusion lists, so runtime received
INSERT/UPDATE/DELETE on both. The API writes those tables directly as runtime, so the E.3a/E.4
`FOR SHARE` model was not a boundary: any SQL as runtime could change roles/status, bypassing
validation, including self-promotion and last-owner removal.

**Acceptance criteria.**
- **AC-10.1** Runtime holds **no** direct INSERT/UPDATE/DELETE/TRUNCATE (and no residual column DML) on
  either table; SELECT is retained. (DDL **L3683**; §11.27 P2-B)
- **AC-10.2** `enterprise_membership_event` stays append-only (trigger rejects UPDATE/DELETE except the
  maintenance cleanup path).
- **AC-10.3** Writes go through the four SECURITY DEFINER functions (E.11, DDL **L3293**):
  `nomi_invite_enterprise_member` (L3315), `nomi_respond_membership_invitation` (L3384),
  `nomi_revoke_membership_invitation` (L3454), `nomi_update_enterprise_member` (L3513).
- **AC-10.4** Authorization inside the functions: actor must be active owner/admin; **admin cannot
  invite admin**; admin cannot revoke or manage owner/admin; **owner-only promotion**; self-change
  restricted to owner; invited/revoked transitions rejected.
- **AC-10.5** Tenant binding is proven from `p_enterprise_id` / membership id; actor and target in
  another enterprise are rejected with **no rows written**. `p_actor_account_id` is an application
  assertion, not authentication (same boundary as E.4/§11.18).
- **AC-10.6** **Last-active-owner invariant** holds under the enterprise lock: demote/revoke of the last
  active owner is rejected.
- **AC-10.7** Each successful operation writes its event row **in the same transaction**
  (`invited` / `accepted` / `declined` / `revoked` / `role_changed` / `status_changed`).
- **AC-10.8** Lock order inside the writers is enterprise first, then memberships, matching E.3a/E.4 and
  the deferred owner guard; a controlled writer must not deadlock against an in-flight completion.

**Required tests (NOT RUN).** §11.27 items **71** (runtime INSERT → 42501), **72** (runtime UPDATE →
42501), **73** (runtime DELETE → 42501), **74** (column-level INSERT/UPDATE → 42501), **75** (admin
self/other promotion to owner, admin invites admin), **76** (cross-tenant actor/target), **77**
(controlled invite/accept/decline/revoke/update + event in the same transaction), **78** (demote/revoke
last active owner), **79** (share locks vs controlled writer, two sessions — shared with AC-02), **80**
(old grant script rerun → gate fails).

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-11 — OWN-029: complete-set gate for the four E.11 writers
**Risk.** Checking only the invite function let F.4b/F.5b accept a deployment where accept/decline,
invitation-revoke or member-update were missing or signature-drifted **while runtime had already lost
direct DML** — the API then had no working write path at all. This is a deployment-integrity and
availability gate, not a proven privilege bypass.

**Acceptance criteria.**
- **AC-11.1** Both gates require the **exact four signatures**:
  `nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)`,
  `nomi_respond_membership_invitation(uuid,uuid,boolean)`,
  `nomi_revoke_membership_invitation(uuid,uuid,uuid)`,
  `nomi_update_enterprise_member(uuid,uuid,uuid,varchar,varchar)`.
  (§11.27 OWN-029; DDL F.4b **L4137**; F.5b gate `IF` **L4487**, `FOREACH` **L4488**, comment **L4473**)
- **AC-11.2** Each function must be `SECURITY DEFINER`, owned by `nomi_migration`, carry the fixed
  `search_path=pg_catalog, public`, grant runtime EXECUTE, and grant **PUBLIC nothing**.
- **AC-11.3** **Any additional overload** of those names (e.g. a three-argument invite) fails the gate
  as signature drift.
- **AC-11.4** Any missing writer fails **closed**, with the missing signature named in the error.
- **AC-11.5** F.4b and F.5b implement the contract **independently**, so either gate alone rejects a
  partial switch.
- **AC-11.6** The PR #6 switch uses the same standard: `nomi_membership_writers_complete()` (defined at
  PR #6 `71a1342` L152, `REVOKE ALL … FROM PUBLIC` at L171) must find all four exact signatures
  (`to_regprocedure`, not `to_regclass`); no partial switch; legacy direct DML is retained until every
  function exists. The switch is consulted at L220–221 (and the related checks at L273/L352–353).
- **AC-11.7** Resolution must use `to_regprocedure` — a relation lookup cannot prove a function exists.

**Required tests (NOT RUN).** §11.27 items **85** (full set passes both gates), **86** (drop each of the
four in turn — 4 scenarios — both gates fail closed naming the signature), **87** (three-argument invite
overload added → fail), **88** (runtime EXECUTE revoked → fail), **89** (PUBLIC EXECUTE granted → fail),
**90** (SECURITY INVOKER, wrong owner, or search_path reset → fail), **91** (restore full set, rerun
grant script and both gates → pass, idempotent).

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`. §11.27 states the OWN-029 completeness matrix is
recorded in `CLAUDE-PR8-OWN029-COMPLETE-SET-GATE-001` — that is `SUBMITTER REPORTED`, not an independent
reproduction.

---

### AC-12 — Schema CREATE is an explicit, effective-privilege boundary

**Risk.** Table and column ACLs can be perfect while runtime still holds `CREATE` on a business schema,
directly or through a historical `GRANT ... TO PUBLIC`. That allows object installation in the same
namespace used by the SECURITY DEFINER functions and default-privilege flows, bypassing the "runtime
owns nothing and creates nothing" model. A fresh-stack CI pass does not prove a persistent volume has
no such grant.

**Acceptance criteria.**
- **AC-12.1** F.4 and F.5 check `has_schema_privilege('nomi_runtime', n.oid, 'CREATE')` for **every**
  non-system schema (all `pg_%` and `information_schema` excluded), including `public`. The check uses
  effective privileges, so `PUBLIC`-derived and inherited grants are covered. (DDL F.4 **L3847**,
  F.5 **L4382**; messages at **L3854**/**L4389**.)
- **AC-12.2** `nomi_runtime` must have no effective `CREATE` on any checked schema; an extra business
  schema with runtime `CREATE` fails closed with the schema named. Unknown schemas are **not** rewritten
  blindly; the operator must remove the grant.
- **AC-12.3** `nomi_migration` must retain `CREATE` on `public`; both gates abort if it is missing
  (DDL **L3859**/**L4394**), and the bootstrap keeps the explicit migration grant
  (PR #6 `71a1342`, `backend/scripts/postgres-init-roles.sh:105`).
- **AC-12.4** The PR #6 bootstrap converges `public`: it revokes `CREATE` from `PUBLIC` and from
  `nomi_runtime` (`postgres-init-roles.sh:112–113`), and the pre-GRANT precheck rejects any remaining
  effective `CREATE` on non-system schemas (`grant_runtime_role.sql:128–136`).
- **AC-12.5** Re-opening `CREATE` after convergence — with the old grant script or a manual
  `GRANT` — must fail F.4/F.5 and the PR #6 precheck; it is a regression, not a warning.
- **AC-12.6** PR #6 workflows that validate this are `database-schema` and `compose-ci`; a green run on
  those workflows is evidence for PR #6 code only, not for the PR #8 design DDL (Rule 4).

**Required tests (NOT RUN).**

| # | Scenario | Expected |
|---|---|---|
| 92 | `GRANT CREATE ON SCHEMA public TO nomi_runtime` then F.4 | raise `runtime has CREATE on schema public` |
| 93 | `GRANT CREATE ON SCHEMA public TO PUBLIC` then F.4 | raise; effective privilege covers PUBLIC |
| 94 | `CREATE SCHEMA other_app; GRANT CREATE ... TO nomi_runtime` then F.4 | raise naming `other_app`; no blind rewrite |
| 95 | Run PR #6 `71a1342` bootstrap after 92/93 | runtime CREATE false; migration CREATE true |
| 96 | Old grant script or manual GRANT re-opens CREATE, then F.5 | raise (regression gate) |
| 97 | Revoke injected grants, rerun F.4/F.5 | pass; migration CREATE retained; exit 0 |

**Sources verified directly (not quoted from the audits).** PR #6 `71a1342`: `postgres-init-roles.sh`
is 5,896 B (5,366 B at `9de9b201`) — `REVOKE CREATE ON SCHEMA public FROM PUBLIC` **L112**,
`… FROM :"runtime_user"` **L113**, `GRANT USAGE … TO runtime` **L114**; `grant_runtime_role.sql` is
28,106 B (27,343 B at `9de9b201`) — effective-CREATE loop **L128–136**, raise at **L134**. PR #8
`2c49117` (unchanged from `381d3da`): F.4 gate **L3842–3860** (raise **L3853–3854**, migration assertion
**L3858–3859**), F.5 gate **L4381–4395** (raise **L4388–4389**, migration assertion **L4393–4394**), PART H
negative matrix **L4788–4799**. At `dfcb8e2` the DDL contains **zero** `has_schema_privilege` /
`CREATE ON SCHEMA` / `REVOKE CREATE` occurrences.

**Status:** design side `DESIGN ADDRESSED`; PR #6 side `IMPLEMENTED (branch 71a1342)` with green CI but
`CODE SUBMITTED — NOT ACCEPTED`; every test **NOT RUN** (92–97). The design gate and the PR #6
convergence are static/CI evidence only; no part of AC-12 is `VERIFIED`.

---

### AC-13 — Migration, backfill, failure recovery and idempotent rerun

**Risk.** A migration that partially applies, a backfill that silently picks a verdict, or a rerun that
duplicates rows can leave the database in a state the runtime gates cannot detect. "Rerunnable" in prose
is not a recovery test.

**Acceptance criteria.**
- **AC-13.1** The migration applies forward-only on the `0024` baseline with `ON_ERROR_STOP=1`; failure
  aborts the transaction (no partial tables/functions/rows), and the schema version does not advance.
- **AC-13.2** B.1–B.11 prechecks abort **before** any write when roles, ownership, constraints or
  backfill candidates are invalid (B.1 **L308** … B.8 **L560**; B.9–B.11 follow).
- **AC-13.3** D.1–D.3 are deterministic and idempotent. Their **read-only preview** (design §11.28,
  `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`) reports per-stage candidate,
  updatable, conflict, blocker and D.3 mapping-class counts without writing and without changing
  migration state. Every statement is a pure SELECT/CTE — no `CREATE TEMP TABLE`, no write to a
  temporary or persistent table, no side-effecting function, no explicit lock. It runs in a
  `REPEATABLE READ READ ONLY` transaction that ends in `ROLLBACK`; with `psql -v ON_ERROR_STOP=1` any
  error exits non-zero and a successful run exits 0 after the rollback. The migration never calls it.
  Its output is a preflight snapshot, not a strong-consistency promise. Rerunning the backfill writes
  no new rows and leaves identical values.
- **AC-13.4** Failure injection mid-backfill (constraint violation / injected exception) rolls back the
  whole backfill; after the cause is fixed, a fresh preview and the rerun succeed, and the rerun's
  effects equal the preview's `updatable` / `would_insert` counts on a quiescent database. If data
  changed between the preview and the backfill, the preview must be rerun; this is not a concurrency
  guarantee.
- **AC-13.5** Recovery is forward repair only; no downgrade or destructive rollback is used, and a
  failed deploy cannot leave runtime with new privileges or partial canonical rows.
- **AC-13.6** The deploy order is latest PR #6 role/grant gate → migration → F.4/F.5 → API; a failure in
  any step blocks the next one.

**Read-only preview (design §11.28).** Command:
`psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`.
Output is one row per `(stage, metric, class)` with `stage ∈ {owner, version_metadata, scan_state}`:
`owner.{total_enterprise_owned, already_owned, scope_null_owner, precheck_blockers,
precheck_zero_candidates, precheck_multiple_candidates, updatable, conflict, no_candidate}`;
`version_metadata.{scope_missing_metadata, updatable, conflict, no_candidate, partial_metadata,
precheck_multiple_pairs}`;
`scan_state.{total_versions, would_insert, would_skip_existing, blockers_conflicting_pairs,
blockers_deleted_without_timestamp, classification, would_insert_classification, source_mapping}`.
`source_mapping` exposes each legacy pair and its canonical result, including
`error/pending_validation -> error/unavailable` and `error/rejected|deleted -> unknown/unavailable`.
Each stage's classes are mutually exclusive and cover its scope: owner `scope_null_owner = updatable +
conflict + no_candidate` (the `precheck_*` metrics are a separate B.1 view over all enterprise-owned
rows); version metadata `scope_missing_metadata = updatable + conflict + no_candidate + partial_metadata`,
where `conflict` counts only both-NULL rows; scan state `would_insert + would_skip_existing =
total_versions`, and `classification` sums to `total_versions`. `version_metadata.precheck_multiple_pairs`
is a **separate B.2 view over all versions** (distinct `file_asset_version_id` with >1 distinct legacy
`(file_name, detected_mime_type)` pair, `deleted_at IS NULL`): it is deliberately outside the D.2
partition, so a version with exactly one NULL metadata field and multiple pairs is counted in both
`partial_metadata` and `precheck_multiple_pairs`. It is never added to a partition equation.
It is a preflight snapshot: equality with the backfill is asserted on a quiescent database; under
concurrent writers only the classification counts are interpretable.

**Required tests (NOT RUN).**

| # | Scenario | Expected |
|---|---|---|
| 98 | Apply the migration on the raw `0024` baseline | rc=0; expected tables/functions/constraints present |
| 99 | Statically confirm the preview is SELECT/CTE only, then run it twice into two files and `diff`; then inject the partial+duplicate fixture | no `CREATE TEMP TABLE`/DML/DDL/side-effecting call in the script; identical output; transaction is READ ONLY (a write fails 25006); row counts of `file_asset`, `file_asset_version`, `file_asset_version_scan_state` and `alembic_version` unchanged; partitions hold: `owner.updatable+conflict+no_candidate = scope_null_owner`; `version_metadata.updatable+conflict+no_candidate+partial_metadata = scope_missing_metadata` (conflict is both-NULL only); `scan_state.would_insert+would_skip_existing = total_versions`; `classification` sums to `total_versions`; `precheck_multiple_pairs` equals the independent B.2 count; the fixture (one NULL metadata field + two distinct pairs) increments `partial_metadata` and `precheck_multiple_pairs` each by 1, leaves the partition equation unchanged, and moves no other class |
| 100 | Run the backfill twice, with the preview before/after | second run writes 0 rows; preview after shows `owner.updatable = 0`, `version_metadata.updatable = 0` for still-missing pairs, `scan_state.would_insert = 0`; values identical |
| 101 | Inject a failure mid-backfill | transaction rolls back; migration version unchanged; no partial rows; the preview output is unchanged before/after |
| 102 | Fix the injected cause, rerun the preview, then the backfill | on a quiescent database (re-preview if data changed), backfill effects equal the preview: the drop in `file_asset` rows with NULL owner = `owner.updatable`; the drop in versions with both metadata fields NULL = `version_metadata.updatable`; new `file_asset_version_scan_state` rows = `scan_state.would_insert`; a second preview shows the same three counters at 0; rerun writes 0; this is not a concurrency guarantee |
| 103 | B.1–B.11 precheck failure | abort before any write; no schema change |
| 104 | Simulate a failed deploy then forward repair | rerun is idempotent; no downgrade; runtime privileges unchanged |

**Status:** `TEST DEFINED — NOT RUN` (tests 98–104). No migration exists in Alembic yet; the design DDL
has never been executed.

---

## 3. AC → DDL anchor map (`2c49117`)

| AC | DDL anchor(s) |
|---|---|
| AC-01 | L1611 `nomi_complete_upload_session`; L1655 token hash in-function |
| AC-02 | L1316 lock policy; L1318 canonical order; L1688 completion lock order; L3309 E.11 lock-order note |
| AC-04 | L701 `file_asset.owner_enterprise_id` |
| AC-05 | L835 `file_asset_version_scan_state` |
| AC-06 | L3683 F.1b writer-function-only |
| AC-09 | L1717 OWN-022 application gate before the consumed branch |
| AC-10 | L3293 E.11 section; L3315 / L3384 / L3454 / L3513 the four writers |
| AC-11 | L4137 F.4b FOREACH completeness contract; F.5b gate `IF` **L4487**, `FOREACH` **L4488**, comment **L4473** |
| AC-12 | L3847 F.4 schema CREATE loop; L3854 runtime-raise message; L3859 migration-CREATE assertion; L4382 / L4389 / L4394 the F.5 counterparts |
| AC-13 | L308 B.1, L560 B.8 prechecks; L1067 D.1, L1111 D.2, L1131 D.3 backfill; read-only preview §11.28 (`ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`), including the B.2 global blocker `precheck_multiple_pairs` (outside the D.2 partition) |

Design-document anchors: §11.24 L1311, §11.25 L1351, §11.26 L1392, §11.27 L1437; §11.28 L1502 —
unchanged at `2c49117` (§11.28 edits are inside the appended section). All DDL anchors were
re-grepped at `2c49117`. The OWN-045 schema gate shifted the
**code anchors** F.4b L4115 → **L4137** (+22) and F.5b L4449 → **L4487** (+38; gate `IF` L4487,
`FOREACH` L4488, comment L4473); the corresponding
comment lines move L4110 → L4132 and L4435 → L4473. No other DDL anchor at or before L3683 moved.

---

## 4. Risk register

| Risk ID | Description | Severity | Status |
|---|---|---|---|
| R-01 | Token hash usable as bearer (OWN-018) | P1 | Design fixed (§11.25); test NOT RUN |
| R-02 | Revoke-during-completion on a stale snapshot (OWN-019) | P1 | Design fixed (§11.26); tests 61–70 NOT RUN |
| R-03 | Session-only asset with no canonical owner | P1 | Design fixed (§9.1); test NOT RUN |
| R-04 | Clean/available derived from the attachment leg only | P1 | Design fixed (§9.2); test NOT RUN |
| R-05 | Runtime broad grants bypass the owner guard | P1 | Design fixed (§11.12/11.17); test NOT RUN |
| R-06 | Scan-state backfill picks a wrong verdict from mixed rows | P1 | Precheck §11.2; test NOT RUN |
| R-07 | Replay returns ids after membership/session revocation | P1 | Design fixed (§11.26.3); tests 65/66 NOT RUN |
| R-08 | Grants regress after re-running init scripts | P2 | Gate defined (§11.23, item 80); NOT RUN |
| R-09 | Lock-order inversion by a bulk job on membership + session rows | P2 | Rule §11.26; no test |
| R-10 | "Probes executed" accepted without a committed run id | P2 | Mitigated by §0; artifact still missing |
| R-11 | Spec/design diverge on lock order (enterprise before membership) | P1 | Fixed in revision 2 (AC-02.5); re-verified here |
| R-12 | Replay hands back ids after the application is no longer editable (OWN-022) | P1 | Design fixed (§11.27 P2-A, L1717); tests 81–84 NOT RUN |
| R-13 | Runtime writes membership directly, bypassing API rules (OWN-024) | P1 | Design fixed (§11.27 P2-B); PR #6 script implemented; tests 71–80 NOT RUN |
| R-14 | Partial hardened switch: runtime loses DML while a writer is missing (OWN-029) | P1 | Design fixed (§11.27, L4137/L4487–L4488); tests 85–91 NOT RUN |
| R-15 | The three gates drift apart (F.4b vs F.5b vs PR #6 predicate) | P2 | Design requires independence + the same standard (AC-11.5/11.6); only tests 85–91 cover it |
| **R-16** | **A green CI run is mis-read as proof that the design DDL works** | **P2** | **Mitigated by Rule 4 / §6.1; the design DDL is executed by no workflow at any SHA** |
| **R-17** | **Runtime holds effective `CREATE` on a business schema (direct or via `PUBLIC`), bypassing the ACL model** | **P1** | **Design gate F.4/F.5 fixed (AC-12); PR #6 OWN-044 convergence implemented at `71a1342`; tests 92–97 NOT RUN** |
| **R-18** | **A failed migration/backfill leaves partial rows, or a rerun duplicates them** | **P1** | **AC-13 defined; no migration exists; tests 98–104 NOT RUN** |

---

## 5. Test inventory (all NOT RUN)

| AC | Test numbers | Source | Evidence required |
|---|---|---|---|
| AC-01 | 53–60 | §11.25 | PG16 + API run id |
| AC-02 | role matrix, 61–70, 79 | §4.1, §11.26, §11.27 | two-session PG16 + API run id |
| AC-03 | 56, 58, 65–68 | §11.25, §11.26 | API + concurrency run id |
| AC-04 | owner / cross-tenant / backfill / shared control: **109–114, 117–122** | §9.1, §10.3, §9.6, §4.11, §11.16 | PG16 + migration run id |
| AC-05 | scan / download / legacy regression (clean and pending/error): **105–108, 115–116** | §6, §10.13 | PG16 + API run id |
| AC-06 | ACL matrix (+ AC-06.7 schema CREATE observation) | §11.19, §11.23 | PG16 role-matrix run id |
| AC-07 | full matrix + post-grant re-check | §10.13, §11.19, §11.23, §11.26, §11.27 | CI run id per commit |
| AC-09 | 81–84 | §11.27 P2-A | two-session PG16 run id |
| AC-10 | 71–80 | §11.27 P2-B | PG16 role-matrix + API run id |
| AC-11 | 85–91 | §11.27 OWN-029 | PG16 gate matrix run id |
| AC-12 | 92–97 | DDL F.4/F.5; PR #6 OWN-044 | PG16 role-matrix + PR #6 CI run id |
| AC-13 | 98–104 | DDL B.1–B.11, D.1–D.3; §11.28 preview | PG16 migration run id (forward-only) + read-only preview output |

---

## 6. PR #6 dependency status (verified, not assumed)

Verified directly at **`71a1342`** (line numbers re-grepped in the PR #6 worktree at that HEAD), not
taken from the design text:

- `backend/scripts/grant_runtime_role.sql` — 28,106 B (27,343 B at `9de9b201`; the growth is the OWN-033
  precheck plus the OWN-044 schema precheck)
  - **OWN-033 fail-closed catalog precheck** (comment at **L55**, attribute loop from **L72**): refuses
    to grant anything unless runtime/migration/maintenance attributes are already converged, no role is
    inherited by runtime, and no object is owned by runtime
  - **OWN-044 schema CREATE precheck** (**L128–136**; `has_schema_privilege('nomi_runtime', v_schema.oid,
    'CREATE')` at **L133**): effective CREATE on any non-system schema aborts the grant
  - `public.nomi_membership_writers_complete()` defined at **L152**, `REVOKE ALL … FROM PUBLIC` at **L171**
  - protected list contains `enterprise_membership` / `enterprise_membership_event` at **L194–195**
  - hardened switch gated on `NOT nomi_membership_writers_complete()` at **L220–221**
- `backend/scripts/postgres-init-roles.sh` — 5,896 B (5,366 B at `9de9b201`); migration keeps
  `GRANT USAGE, CREATE ON SCHEMA public` at **L105**; the bootstrap converges `public` with
  `REVOKE CREATE ON SCHEMA public FROM PUBLIC` at **L112** and `… FROM nomi_runtime` at **L113**, then
  `GRANT USAGE ON SCHEMA public TO runtime` at **L114**
- `backend/scripts/upload_session_acl_fixture.sql` — 7,038 B at `9de9b201`, `f5d6c63` **and `71a1342`**,
  `consumed_scan_job_id` ×3; OWN-044 changed only the two scripts, CI and docs, so the fixture still
  matches OWN-028
- fixture `SOURCE_SHA` — `d945733` is the **pinned provenance** of the copied C.1 block, not a claim
  that the branch tip is `d945733`. `check_upload_session_fixture.py` requires fixture = C.1 at
  `SOURCE_SHA` = C.1 at the current PR #8 tip. C.1 is byte-identical (4,771 B) between `d945733` and
  `2ac0611`/`381d3da`, so the header is correct and no PR #6 change is needed; it is re-synced only
  when C.1 itself changes.
- CI at `71a1342`: 7 workflow runs, **all `success`** — database-schema `48705483691` (PR) and
  `48705476917` (push), Compose Configuration CI `48705483622` and `48705476523`, Backend CI
  `48705483758` and `48705476539`, Frontend CI `48705483636`

### 6.1 Evidence attribution — what each green check actually executes

| Evidence | What it executes | What it does **not** cover |
|---|---|---|
| PR #6 CI @ `71a1342` | PR #6 branch code: role bootstrap convergence, OWN-033 catalog precheck, **OWN-044 schema CREATE precheck and hostile-ACL convergence**, upload_session/membership ACL gates, fixture drift gate | The PR #8 design DDL; tests 71–122 |
| PR #8 CI @ `8dcc548` (rebase push): Backend `48702651025`, database-schema `48702651018`, Compose `48702651027` — all `success` | The same PR #6 workflows, then at base `9de9b20` without OWN-044 | The design DDL is still never executed; a green run says nothing about §11.25–§11.27 behaviour |
| PR #8 @ `381d3da` (OWN-045, revision 6 baseline) | **0 workflow runs** (checked via API) | Everything; the new F.4/F.5 schema gate has never executed |
| PR #8 @ `2ac0611` (CLAUDE-DESIGN-005, docs-only preview design) | **0 workflow runs** (checked via API) | The §11.28 preview is a design artifact; nothing executes it |
| PR #8 @ `72bcfc2` (COORD-011 tightening, docs-only) | **0 workflow runs** (checked via API) | The preview is still never executed by CI |
| PR #8 @ `2c49117` (COORD-012/013 B.2 metric, docs-only) | **0 workflow runs** (checked via API) | The new `precheck_multiple_pairs` metric is still never executed by CI |
| **PR #10 @ `1ceae75`** (revision 3, before this re-anchor) | **0 `pull_request`-event checks; 3 `push`-event workflow runs, all `success`** — Backend `48704101169`, database-schema `48704101204`, Compose `48704101318` | They ran PR #6 branch code; **not** the design DDL. The push compare (`9583dfd...1ceae75`) spanned a rebase and included `backend/scripts/*` and `.github/workflows/*`, which matched the `paths:` filters |
| PR #10 @ `c24b927` (revision 4, superseded) | **0 workflow runs** (checked via API) | Everything |
| PR #10 @ `f5ae09e` (revision 5, superseded by this revision) | **0 workflow runs** (checked via API) | Everything |
| PR #10 @ the commit carrying revision 9 | **0 `pull_request` checks expected** — every workflow is `paths:`-filtered (`backend/**`, `frontend/**`, `prototype/**`, `docker-compose.yml`, …) and this PR touches only `docs/architecture/*.md`; the actual count is measured after the push and reported | Not a failure and **not** a pass |

**Historical snapshot (kept only as history, not current):** at `f5d6c63` the API reported 7 check runs,
all `success`; at `9de9b201` it reported 6 (Backend `48701980586`, database-schema `48701980597` and
`48701975199`, Frontend `48701980985`, Compose `48701980714` and `48701975187`). Those belong to their
own SHAs and are not evidence for `71a1342`.

What none of this proves: that the E.11 functions exist in any application database, that the API was
switched to call them, that F.4/F.5 ever ran, or that any of tests 71–122 ran. PR #6 remains an unmerged
branch.

---

## 7. Baseline delta log

| Baseline | Design doc | DDL | What changed |
|---|---|---|---|
| `50e4e74` | 177 KB | 182 KB | OWN-019 absent → reported as a blocking gap (wrong at later baselines) |
| `44cd17b` | 184,247 B | 187,449 B | §11.26 added (OWN-019); OWN-022/OWN-024 still missing; lock order membership-before-enterprise |
| `3c0de0f` | 194,952 B | 217,637 B | §11.27 added: OWN-022 application gate, OWN-024 membership ACL, OWN-029 four-writer gate; **lock order now enterprise before membership**; PR #8 rebased onto PR #6 `f5d6c63` |
| `87614bd` | 195,607 B | 218,455 B | Docs-only baseline alignment; DDL +3 lines. Revision 2 was verified here. |
| `8dcc548` | 196,516 B | 218,762 B | Rebase onto PR #6 `9de9b20`; comment-only baseline rewrite. Interim reading only (was never pushed as a spec revision). |
| `dfcb8e2` | 196,417 B | 218,891 B | Docs-only "attribute CI evidence to the PR #6 workflow gates"; **comment-only** in the DDL (two comment blocks), but +4 lines total, so every anchor above was re-grepped. No §11.24–§11.27 technical change. |
| **`381d3da`** | **196,623 B** | **221,991 B** | OWN-045: F.4/F.5 gain the schema CREATE effective-privilege gate (DDL +59 lines, 4,850 → 4,909: +22 before F.4b, +38 by F.5b, remainder in PART H); design doc gains §11.27 CI-attribution correction (OWN-041). No change to F.4b/F.5b logic or E.11. Revision 6 was verified here (superseded by `2ac0611`); PR #10 base moved from `dfcb8e2` to `381d3da`. |
| **`2ac0611`** | **202,218 B** | **222,883 B** | CLAUDE-DESIGN-005: §11.28 (read-only backfill preview contract) and `ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql` (12,210 B); DDL +13 lines appended (4,909 → 4,922) and the PART D pointer edited in place. No existing § or DDL anchor moved. Revision 7 was verified here (superseded by `72bcfc2`); PR #10 base moved to `2ac0611`. |
| **`72bcfc2`** | **203,913 B** | **222,883 B** | COORD-011 tightening: pure SELECT/CTE statement rule + psql exit behavior, disjoint version-metadata classes, #99 `alembic_version`, #102 re-preview. Design doc §11.28 and preview only (2 files, +26/−16); DDL byte-identical; no § or DDL anchor moved. Revision 8 was verified here (superseded by `2c49117`). |
| **`2c49117`** | **205,605 B** | **222,883 B** | COORD-012/013: adds `version_metadata.precheck_multiple_pairs` (B.2 global blocker, outside the D.2 partition, may overlap `partial_metadata`), documents the deliberate overlap, and extends #99 with the B.2 equality assertion and partial+duplicate fixture. Design doc §11.28 and preview only (+21/−4; preview 12,506 → 13,121 B); DDL byte-identical; no § or DDL anchor moved. Revision 9 is verified here; PR #10 base moves to `2c49117`. |

Verification of the `dfcb8e2` claim: `diff` of the DDL between `87614bd` and `dfcb8e2` touches only two
comment blocks (header lines 4–14 and the closing status note), and contains **zero** matches for
`CREATE FUNCTION` / `CREATE TABLE` / `ALTER TABLE` / `GRANT` / `REVOKE` in the changed lines.

Verification of the `381d3da` claim (revision 6, kept as history): the only DDL hunk adds the
`pg_namespace` loop and the `has_schema_privilege` assertions at F.4 (**L3842–3860**) and F.5
(**L4381–4395**); the F.4b/F.5b code anchors move L4115→L4137 and L4449→L4487 accordingly (comment
lines L4110→L4132 and L4435→L4473). The design-doc change is §11.27 only.

Verification of the `2ac0611` claim: `git diff --stat 381d3da 2ac0611` is 3 files / +363 / −1 (the
design doc, the DDL and the new preview file). §11.28 is appended after §11.27, and the DDL additions
are a same-line PART D edit plus a closing note after the last existing line, so every cited § and DDL
anchor is unchanged (spot-checked L1311/L1351/L1392/L1437/L1502 and L3847/L4137/L4382/L4487/L4488).
The preview file is `REPEATABLE READ READ ONLY` + `ROLLBACK`, contains no DDL/DML, and is not referenced
by the migration.

Verification of the `72bcfc2` claim (revision 8): `git diff --stat 2ac0611 72bcfc2` is 2 files / +26 / −16
(design doc §11.28 and the preview script only). The DDL is byte-identical between the two commits, and
every cited § and DDL anchor is unchanged. The preview change restricts `version_metadata.conflict` to
both-NULL rows, making the four classes disjoint, and adds the pure-SELECT and exit-behavior statements.

Verification of the `2c49117` claim (revision 9): `git diff --stat 72bcfc2 2c49117` is 2 files / +21 / −4
(design doc §11.28 and the preview script only). The DDL is byte-identical (222,883 B) and every cited
§/DDL anchor is unchanged (§11.28 remains at L1502). The preview adds one metric block,
`version_metadata.precheck_multiple_pairs`, computed from `version_counted` (`pair_count > 1`, grouped
by `file_asset_version_id`) — the same CTE that feeds D.2 — and keeps it outside every partition
equation; the existing `conflict` (both-NULL only) and `partial_metadata` definitions are untouched.

### 7.1 PR #8 ↔ PR #6 dependency boundary (CLAUDE-DESIGN-005, COORD-009)

- `git merge-base 2c49117 71a1342` = **`9de9b20`**. PR #8's recorded base is therefore the merge-base,
  not the live PR #6 tip.
- Missing commit between the merge-base and PR #6 HEAD: **`71a1342`** (OWN-044), touching 5 files —
  `backend/scripts/postgres-init-roles.sh`, `backend/scripts/grant_runtime_role.sql`,
  `.github/workflows/database-schema.yml`, `.github/workflows/compose-ci.yml`,
  `docs/deployment/DATABASE_ROLES_V1.md` (+108/−4).
- **Dependency boundary:** PR #8 is a design branch stacked on PR #6; it intentionally does not vendor
  PR #6 implementation code. Its factual dependency is the PR #6 behavior documented in §6 at
  `71a1342` (bootstrap convergence, effective-CREATE precheck, predicate/switch lines). The design's own
  F.4/F.5 schema gates are independent of the PR #6 tree.
- **No-rebase deployment precondition:** because the PR #8 tree does not carry the PR #6 scripts,
  deployment must run the **latest PR #6 `71a1342` role bootstrap** (including `REVOKE CREATE ON SCHEMA
  public` convergence) and the grant precheck **before** the migration/F.4/F.5. If this is skipped,
  F.4/F.5 still fail closed on effective runtime schema CREATE, but the database is not a valid
  deployment baseline. This is an explicit dependency, not a claim that the chain is synchronized.
- **No rebase performed.** The affected paths are disjoint from PR #8's `docs/architecture/**` changes,
  so a future rebase is expected to be conflict-free, but it would rewrite every PR #8 commit SHA, move
  PR #10's base again, and chase an OWN-044 commit that is still `CODE SUBMITTED — NOT ACCEPTED`.
  Recommended point: after PR #6's OWN-044 is accepted/frozen. Plan: `git merge-base`/`git log
  9de9b20..<PR #6 tip>` first, replay PR #8 commits onto the frozen tip, update the design/DDL baseline
  declarations in place, re-grep every anchor, then replay PR #10 and update §7/§10. Until then, this
  boundary is the documented dependency state and the design is not claimed to be rebased onto the
  live PR #6 tree.

---

## 8. Unfinished / blocked

- No application code, migration or test was executed for this specification; it is documentation only.
- **No AC is `VERIFIED`.** Every PG16 / API / E2E result in the design is NOT RUN or `SUBMITTER REPORTED`.
  The E.11 writer functions are design-only in PR #8; PR #6 carries only the grant-script predicate and
  the fixture.
- The API still writes the membership tables directly as runtime at PR #6 `71a1342` (E.11 comment block
  in the DDL says so explicitly); the hardened ACL is only correct **once the four E.11 functions are
  deployed** (AC-11). Deploying the grant script alone would remove the write path.
- The new AC-12 schema CREATE gates have never executed: F.4/F.5 at `2c49117` are design DDL, and PR #6
  OWN-044's green CI validates only the PR #6 bootstrap/precheck. No deployment has yet proven that a
  persistent volume converges.
- AC-13 is defined against a migration that does not exist: no Alembic revision past
  `0024_file_visibility_shared` has been written. Tests 98–104 are NOT RUN. The §11.28 preview is
  defined, pure SELECT/CTE and read-only, but has never been executed; it cannot make the missing
  migration exist.
- The PR #8 branch is not rebased onto the live PR #6 tip: merge-base `9de9b20`, missing `71a1342`
  (OWN-044). The boundary and the future rebase plan are in §7.1; no rebase was performed.
- The scanner worker/provider is still not runnable end to end (the design states this explicitly).
- PR #8 and PR #10 remain Draft. Implementation stays **BLOCKED** until migrations, the E.11 functions,
  a real scanner worker, and PG16/E2E acceptance exist.
- This spec is stacked on PR #8's design; it modifies neither `main` nor PR #8.
- The PR #10 **description** is updated in the same push that carries this revision; base is now PR #8
  `2c49117`, and it must not keep `4fe4eac` / `72bcfc2` / `2cf916e` / `2ac0611` / `d78d612` / `381d3da`
  / `dfcb8e2` as the current baseline.

---

## 9. Exit criteria (to leave Draft)

1. Every AC test executed on PG16 with linked run ids, including §11.26 items 61–70, §11.27 items
   71–91, schema CREATE items 92–97, migration/backfill items 98–104, legacy/scan items 105–108 and
   115–116, and owner/cross-tenant/shared/maintenance items 109–114 and 117–122, each in two real
   connections with `lock_timeout` where concurrency is claimed.
2. The §11.26 and §11.27 submitter reports either reproduced independently or replaced by repo-committed
   run artifacts (closes R-10).
3. Post-deploy privilege re-verification attached (AC-07.3), including the membership tables and the
   schema CREATE boundary (AC-12).
4. A deployment proves ordering: latest PR #6 role/grant gate → migration → F.4/F.5 → API; E.11
   functions first, then the hardened grant (AC-11); re-running the old grant script fails the gate
   (item 80), including schema CREATE (item 96).
5. Legacy supplier attachment + existing product media regressions pass, including the product_image
   replay control case (item 84).
6. Migration/backfill exits forward-only with the §11.28 read-only preview counts equal to the actual
   backfill effects on a quiescent database (items 98–104), and no failed deploy leaves partial canonical
   rows or widened privileges (AC-13.5). The preview writes nothing and is never called by the migration.
7. No merge, deploy or real-database migration performed as part of this spec.

---

## 10. Self-consistency check performed for this revision

What was actually verified against `2c49117` (not copied from prose):

1. Every AC anchor in §3 exists at the cited DDL line (grep-verified at `2c49117`: L701, L835, L1316,
   L1318, L1611, L1655, L1688, L1717, L3293, L3309, L3315, L3384, L3454, L3513, L3683, L4137, L4487,
   L4488; schema gate L3847/L3854/L3859 and L4382/L4389/L4394; B/D sections L308, L560, L1067, L1111,
   L1131; §11.28 at L1502). The previous revision's numbers (L697, L831, L1312, L1314, L1607, L1651,
   L1684, L1713, L3289, L3306, L3311, L3380, L3450, L3509, L3679, L4106, L4435) were re-checked; none
   survives as an anchor.
2. The lock order in AC-02.5 matches §11.26 / §11.27 prose **and** the DDL comments at L1316, L1318,
   L1688 and L3309; the revision-1 order appears nowhere except in the sentence that calls it wrong.
3. OWN-022, OWN-024 and OWN-029 each have their **own** AC with their own test numbers; none is folded
   into AC-02/AC-03 where it could not be tested in isolation. AC-12 and AC-13 are likewise standalone,
   and every AC now has numbered tests.
4. Every status is one of the vocabulary values; `VERIFIED` appears nowhere as a claim; every PG16
   statement taken from a submitter report is labelled `SUBMITTER REPORTED`.
5. The PR #6 facts in §6 were read at `71a1342` (script lines, init script, CI run list), not from the
   design document; the `f5d6c63` and `9de9b201` run counts are labelled historical snapshots.
6. The claim "the two upstream steps were comment-only" was checked with `diff` on both design files,
   not inferred from the commit messages; the `381d3da` claim was checked against the two new
   `has_schema_privilege` blocks and the §11.27 doc change; the `2ac0611` claim was checked with
   `diff --stat 381d3da 2ac0611` (3 files, +363/−1) and by confirming §11.28 is appended after §11.27;
   the `72bcfc2` amendment was checked with `diff --stat 2ac0611 72bcfc2` (2 files, +26/−16; DDL
   byte-identical); the `2c49117` amendment was checked with `diff --stat 72bcfc2 2c49117` (2 files,
   +21/−4; DDL byte-identical, 222,883 B; §11.28 still at L1502).
7. The `381d3da`, `2ac0611`, `72bcfc2`, `2c49117` and `c24b927` heads report **0 workflow runs**
   (checked via the Actions API); `1ceae75` reports 0 `pull_request` checks and 3 `push` runs
   (`48704101169`, `48704101204`, `48704101318`), all success. The spec attributes them to PR #6 code
   only, never to the design DDL.
8. Revision 4's AC-12 wording, Rule 5, AC-06 narrowing and CI correction were read from `c24b927`
   directly before being folded in; its comment-line drift figures (L4110→L4132, L4435→L4473) were
   reconciled with this revision's code anchors (L4115→L4137, L4449→L4487; +22 and +38 lines).
9. The four SHAs were re-read immediately before revision 6 was edited: PR #2 `4610327`, PR #6
   `71a1342`, PR #8 `381d3da`, PR #10 `f5ae09e`; the PR #10 tip had not moved. After the fix, every
   drift figure in this document derives from the same two code anchors (+22 / +38), and tests
   115–122 each carry an explicit scenario and expected result instead of relying on AC-05.3/AC-04.5
   prose.
10. The revision-6 additions were checked to stay inside the spec's scope: they define tests and
   acceptance conditions only, do not change the PR #8 design semantics, and are marked
   `TEST DEFINED — NOT RUN`.
11. Revision 7: the preview script's candidate/update predicates were read line by line against D.1
   (L1067–L1101), D.2 (L1111–L1129) and D.3 (L1131–L1223); its mapping table reproduces the two
   `error` → `unknown` rows at D.3 L1187/L1190 and the `error`+`pending_validation` → `error` row at
   L1181. No "dry-run switch" claim remains anywhere in AC-13 or tests 98–104.
12. Revision 7: the dependency boundary was computed, not assumed — `git merge-base 72bcfc2 71a1342` =
   `9de9b20`; the only missing commit is `71a1342` (5 files, +108/−4) and its paths are disjoint from
   `docs/architecture/**`. No rebase was performed. The fixture `SOURCE_SHA` check is explained in §6:
   `d945733` is the pinned provenance of C.1, and the checker verifies C.1 at that SHA and at the
   current PR #8 tip (both 4,771 B and identical), so no PR #6 change is needed.
13. Revision 7: the four SHAs were re-read before editing (PR #2 `4610327`, PR #6 `71a1342`, PR #8
   `381d3da`, PR #10 `d78d612`); PR #8 was then advanced by our own docs-only commit to `2ac0611` and
   re-read, and PR #10 was replayed onto it. No commit that had not been read was overwritten; the
   PR #10 push uses the measured tip as its lease.
14. Revision 8: the preview was re-read at `72bcfc2` — every statement is a pure SELECT/CTE, with no
   temp table, no side-effecting function and no explicit lock; `version_metadata.conflict` now counts
   only both-NULL rows, so the four version-metadata classes are disjoint; psql `ON_ERROR_STOP`
   non-zero exit and ROLLBACK exit 0 are stated. The DDL is byte-identical to `2ac0611`.
15. Revision 8: COORD-011 items were mapped to the files — #99 now asserts `alembic_version` unchanged
   and a static SELECT-only check; #102 re-previews when data changed and claims equality only on a
   quiescent database; §7.1 states the no-rebase deployment precondition (run the PR #6 `71a1342`
   bootstrap/grant gate before migration/F.4/F.5). No SQL or database was executed.
16. Revision 9: the preview was re-read at `2c49117` — `precheck_multiple_pairs` is
   `count(DISTINCT file_asset_version_id)` over `version_counted WHERE pair_count > 1`, i.e. the same
   distinct-pair CTE that feeds D.2 and the same predicate as B.2 (`count(*) > 1` per version). It is
   emitted as its own row, is not referenced by any partition equation, and does not change `conflict`
   (both-NULL only) or `partial_metadata`. #99 adds the independent B.2 equality assertion and a
   partial+duplicate fixture (counted in both views, partition unchanged). No SQL or database was
   executed.

What this revision does **not** claim: that the four E.11 functions work, that the API calls them, that
the schema CREATE gates have executed, that the migration exists, that the §11.28 preview has ever been
executed, that any test passed, or that the design is complete.
