# Enterprise Upload Lifecycle V1 — Security Acceptance Specification

> **Status: DESIGN-LEVEL ACCEPTANCE SPECIFICATION — NOT IMPLEMENTED, NOT TESTED, NOT MIGRATED.**
>
> This document does **not** restate or replace the design. It converts the security
> requirements already described in `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` (Revision 5) and
> `ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql` (Revision 5) into executable, individually
> verifiable acceptance criteria, and records what is **not** yet covered.
>
> Companion documents: `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` (§ references below),
> `ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql` (STATUS: DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED).
>
> Scope: enterprise-owned uploads for product media and future enterprise file use cases.
> References: Issue #7 (product-media decoupling), PR #8 (design proposal), Issue #9 (AUDIT-001 DB findings).
>
> **Verified baseline of this revision:** PR #8 head `44cd17b2375cca6fa64c7987708cd274a3b77a51`
> (`design/enterprise-upload-lifecycle-v1`, design doc 184,247 bytes, DDL draft 187,449 bytes),
> base `fix/nomi-core-acceptance-v1` @ `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`.
> All § references and test numbers below were read from that exact commit, not from an earlier one.

---

## 0. How to read this spec

- **AC** = acceptance criterion; a single, checkable requirement. Each AC names its **risk**,
  **acceptance criteria**, **required tests**, **existing coverage (§)** and **status**.
- **Status vocabulary** (never mixed):

  | Status | Meaning |
  |---|---|
  | `DESIGN ADDRESSED` | The design/DDL text covers it. No application code exists. |
  | `TEST DEFINED — NOT RUN` | A test exists on paper. No CI run id is linked. |
  | `CLAIMED IN DOC — NO RUN ID` | The design document asserts a probe was executed, but no reproducible run id / artifact is linked from the repo. Not evidence. |
  | `IMPLEMENTED` | Code exists on the implementation branch. |
  | `VERIFIED` | Executed on PostgreSQL 16 / CI with a linked, reproducible run id. |
  | `GAP` | Not covered anywhere yet. Blocks acceptance. |

- **Rule:** no AC may be marked `VERIFIED` without a linked CI/run id and a reproducible command.
  A design statement is never evidence of implementation, and a sentence in a design document
  saying "probes were executed" is not evidence either (see `CLAIMED IN DOC — NO RUN ID`).

---

## 1. Coverage map

| # | Dimension | Existing section(s) | AC | Overall status |
|---|---|---|---|---|
| 1 | Upload-token storage & trust boundary | §4.3, §11.18, §11.25 | AC-01 | DESIGN ADDRESSED; tests NOT RUN |
| 2 | Enterprise member permission & concurrent de-authorization at completion | §4.1, §6, **§11.26** | AC-02 | DESIGN ADDRESSED (§11.26); tests 61–70 defined, NOT RUN |
| 3 | Consumed-session replay, revocation, idempotency | §4.3, §4.8, §11.25, **§11.26.3** | AC-03 | DESIGN ADDRESSED; tests NOT RUN |
| 4 | File-asset enterprise ownership & cross-tenant isolation | §9.1, §10.3 | AC-04 | DESIGN ADDRESSED; tests NOT RUN |
| 5 | Scan state, download authorization, legacy attachment compatibility | §3.3, §9.2, §9.3, §10.5–10.8 | AC-05 | DESIGN ADDRESSED; tests NOT RUN |
| 6 | Least privilege: runtime / scanner / maintenance | §11.12, §11.16–11.18, §11.23 | AC-06 | DESIGN ADDRESSED; tests NOT RUN |
| 7 | PG16 negative & concurrency tests, post-deploy privilege re-check | §6, §10.13, §11.19, §11.23, **§11.26** | AC-07 | TEST DEFINED — NOT RUN |
| — | OWN-018 (upload-session token capability) | §11.25 | AC-01, AC-03 | DESIGN ADDRESSED; tests NOT RUN |
| — | OWN-019 (completion vs membership revocation) | **§11.26** (+ DDL L1303, L1571) | AC-02, AC-03 | DESIGN ADDRESSED; tests 61–70 NOT RUN |

> Coverage note: the earlier revision of this spec recorded OWN-019 as an undefined gap. At
> `44cd17b` that is **no longer true** — Revision 5 added §11.26 with a policy, a lock order and a
> 10-case test matrix, and the DDL draft carries the matching `FOR SHARE` locking. The gap is
> closed **at design level only**.

---

## 2. Acceptance criteria

### AC-01 — Upload token is stored non-reversibly and is not a bearer credential
**Risk.** If `token_hash` were usable as the token, anyone with SELECT on `upload_session`
(runtime has SELECT) could consume another account's session; a shared runtime login cannot
authenticate an end user.

**Acceptance criteria.**
- **AC-01.1** The completion function accepts only a raw client token and hashes it **inside**
  the SECURITY DEFINER function; the stored digest is never accepted as input. (§11.25.1–2)
- **AC-01.2** The raw token is high-entropy, never persisted, never returned by any function,
  never logged; the API uses parameter binding and must not log the token header. (§11.25.3)
- **AC-01.3** `p_account_id` is an application assertion, not authentication; the DB only
  proves it equals `created_by_account_id` and, for enterprise sessions, that the account holds
  an active writer membership on `created_by_membership_id`. (§11.18, §11.25, §11.26.1)
- **AC-01.4** The §11.25 threat-model rows are reproduced as explicit expectations:
  wrong/consumed/revoked/expired token rejected; hash-passed-as-token rejected; a fully
  compromised runtime is explicitly out of DB scope.

**Required tests (NOT RUN).** §11.25 items 53–60: hash-as-token rejected; cross-account
rejected; exact replay ids stable; token absent from logs; runtime grant matrix is exactly
`SELECT/INSERT/UPDATE(revoked_at)`.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-02 — Member permission and concurrent de-authorization at completion
**Risk.** A writer whose membership is revoked while an upload is in flight could still
complete the upload and create an asset/version; a viewer could complete it; completion could
authorize against a stale snapshot after the revocation already committed.

**Acceptance criteria.**
- **AC-02.1** Writer role is re-checked at **both** session creation (E.3a) and consumption (E.4);
  viewer / inactive member / non-member / other-tenant member are denied at both points. (§4.1, §6)
- **AC-02.2** Creation locks the exact membership row recorded in the session
  (`created_by_membership_id`) and the enterprise row `FOR SHARE`, then validates status/role
  **under the lock**; a revocation that committed earlier is visible and rejects the session. (§11.26.1)
- **AC-02.3** Completion locks the session row `FOR UPDATE` first, then the same membership row and
  enterprise row `FOR SHARE`, then re-validates. **No unlocked authorization read path may exist**
  in creation, completion or replay. (§11.26.2)
- **AC-02.4** Enterprise suspension is locked `FOR SHARE` at completion for the same reason as
  membership: completion must not succeed after a committed suspension. (§11.26.5)
- **AC-02.5** The canonical lock order is documented and enforced:
  `upload_session → enterprise_membership → enterprise → supplier_application → file_asset`.
  Any bulk job touching membership **and** session rows must take session rows first. (§11.26 lock order)
- **AC-02.6** Each denial path raises a stable, distinct error (e.g. `active writer membership
  required`, `session enterprise is no longer active`) and writes **no** asset/version/job rows.

**Required tests (NOT RUN).** Writer allowed at create+consume; viewer/inactive/non-member/
other-tenant denied; §11.26 matrix items **61–70**, in particular:
- **61** membership revoked and committed before completion → rejected, no rows
- **62** membership downgraded to `viewer` before completion → rejected, no rows
- **63** completion holds share lock, concurrent revocation `UPDATE` with `lock_timeout` →
  revocation blocks/times out, succeeds after completion commits, completion rows remain
- **64** revocation commits first, then completion → rejected, no rows
- **69** enterprise suspended (committed) before completion → rejected, no rows
- **70** creation racing a revocation → fail-closed either way

**Status:** `DESIGN ADDRESSED (§11.26) — TEST DEFINED / NOT RUN`.
Note: §11.26 states two-session PG16 probes were executed on a disposable instance and recorded
in an external task report. No run id or artifact is linked from the repository, so this is
recorded as `CLAIMED IN DOC — NO RUN ID`, not as `VERIFIED`. HTTP/API/E2E remain NOT RUN.

---

### AC-03 — Consumed-session replay, revocation, idempotency
**Risk.** Replaying a consumed token could duplicate assets/versions/jobs, or a revoked session
could keep leaking the previously returned ids.

**Acceptance criteria.**
- **AC-03.1** Exact-content retry returns the **same** asset/version/(attachment)/`scan_job_id`;
  counts do not increase. (§4.3, §11.25 replay)
- **AC-03.2** Changed-content retry (bytes/checksum/size/MIME/filename) is rejected. (§4.3, §6)
- **AC-03.3** `consumed_scan_job_id` is non-NULL whenever `consumed_at` is set; first completion
  returns the new id, exact replay returns the original id; no path treats NULL as "no job". (§11.25)
- **AC-03.4** A revoked/expired session cannot complete; two concurrent completions yield one
  consumption (the second waits, then replays) and at most one asset/version/job set.
  (§4.8, §11.25 test 58, §11.26 test 68)
- **AC-03.5 — replay is not a revocation-proof capability.** The consumed branch runs only
  **after** the same authorization gate as completion: account equality, session not revoked,
  not expired, membership still an active writer, enterprise still active. Revoking the session or
  the membership after success **stops further replay** of the ids; it does **not** roll back the
  completed asset/version/job, and the design does not claim to. (§11.26.3)
- **AC-03.6** Consumed sessions remain revocable (`NULL → timestamp`, one-way). The design
  explicitly rejects "consumption makes revocation impossible". (§11.26.4)

**Required tests (NOT RUN).** §6 upload-session items; §11.25 items 56, 58; §11.26 items:
- **65** membership revoked after success, then exact replay → rejected, ids not returned
- **66** session `revoked_at` set after success, then exact replay → rejected, completed rows untouched
- **67** session revoked or expired before completion / replay after expiry → rejected
- **68** two concurrent completions of one session → one row set, both callers observe same ids

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-04 — File-asset enterprise ownership and cross-tenant isolation
**Risk.** Legacy owner resolution depends on `supplier_application_attachment`; a session-only
asset would have no owner and shared reads could not resolve the owner side.

**Acceptance criteria.**
- **AC-04.1** `file_asset.owner_enterprise_id` is the single canonical owner for
  `enterprise_owned` assets, NOT NULL in that scope. (§9.1, §10.3)
- **AC-04.2** Owner is fixed at upload completion and immutable afterwards; change requires the
  controlled `nomi_maintenance` path (no session-settable GUC). (§9.1, §11.17)
- **AC-04.3** Client-supplied enterprise IDs never establish ownership; product/model/variant
  ownership is validated server-side. (§4.2)
- **AC-04.4** Owner mutation, listing, detail, version and content/download resolve through
  `owner_enterprise_id`, not the attachment table. (§10.3, §10.10)
- **AC-04.5** Cross-tenant reads require `visibility='shared'` **and** both sides' active factory
  relation **and** an active enterprise-level cooperation; `restricted` is never relaxed for a
  cooperating enterprise's admin. (§4.11, §10.8)

**Required tests.** Session-only asset owned/manageable without attachment; cross-tenant binding
rejected; member revocation does not change ownership; `restricted` unreadable to a cooperating
enterprise's owner/admin; migration backfill with 0 or >1 owner candidate is a blocker.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-05 — Scan state, download authorization, legacy attachment compatibility
**Risk.** Clean/available derived only from the attachment leg; legacy attachments must keep
working; a clean file must not become public.

**Acceptance criteria.**
- **AC-05.1** `file_asset_version_scan_state` is the single canonical verdict source, one row per
  version; attachment `scan_status` is a legacy projection. (§9.2, §10.5)
- **AC-05.2** Only an authenticated callback for the live lease, exact version, object and
  checksum may set clean/available; checksum equality spans
  `job = attachment = version = callback`. (§4.6, §11.19)
- **AC-05.3** Pending/error/timeout/revoked/expired/archived/deleted/unavailable versions cannot
  be bound or read. (§4.7)
- **AC-05.4** Clean does not grant visibility; `restricted` stays enforced for every reader. (§4.11)
- **AC-05.5** Download/version/content and product-media endpoints all use the canonical reader
  contract; legacy attachments continue to work after migration. (§9.5, §10.7, §10.8)

**Required tests.** §6 Scanner lifecycle + Product media + file center; §10.13 matrix; legacy regression.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-06 — Least privilege: runtime / scanner / maintenance
**Risk.** A shared runtime login with broad grants can bypass owner immutability, trigger
functions or ACL gates.

**Acceptance criteria.**
- **AC-06.1** Runtime has no direct INSERT on `file_asset`/`file_asset_version`; owner writes go
  only through the SECURITY DEFINER completion function; runtime cannot `SET ROLE` to maintenance.
  (§11.12, §11.17)
- **AC-06.2** The owner-change trigger has **no** superuser exemption; only `nomi_maintenance` may
  change owner. (§11.17)
- **AC-06.3** Scanner boundary: claim/verdict functions are the only writers of canonical scan
  state; callback trust is enforced by lease + checksum. (§11.18)
- **AC-06.4** The maintenance exception path requires explicit authorization rows and approver
  identity (§11.16, §11.22); the ACL matrix is machine-checked (§11.23).

**Required tests.** §11.23 ACL matrix assertions; runtime INSERT/UPDATE/DELETE/TRUNCATE denied
except `SELECT/INSERT/UPDATE(revoked_at)`; `SET ROLE` denied; superuser-path expectations per
final policy.

**Status:** `DESIGN ADDRESSED — TEST DEFINED / NOT RUN`.

---

### AC-07 — PostgreSQL 16 negative & concurrency tests, post-deploy privilege re-verification
**Risk.** Passing API tests is not database proof; grants can regress after re-running init scripts.

**Acceptance criteria.**
- **AC-07.1** Negative tests run on a clean PG16 instance for every AC above; results recorded
  with run ids. (§6, §10.13, §11.19)
- **AC-07.2** Concurrency tests cover: two completions on one token; revoke-during-completion;
  enterprise-suspend-during-completion; duplicate scan enqueue; concurrent callback / lease expiry.
  (§6, §11.25 test 58, §11.26 tests 63, 68, 70)
- **AC-07.3** **Post-deploy privilege re-verification:** after re-running role/default-grant
  scripts, runtime is non-superuser, non-owner, holds no DDL/ROLE admin, audit tables are
  INSERT/SELECT-only, and the §11.23 ACL matrix still passes. (§11.23; AUDIT-001 NOMI-003/004)
- **AC-07.4** Every concurrency test must run in **two real connections** with an explicit
  `lock_timeout`; a single-session simulation is not accepted as a race test. (§11.26 test 63)
- **AC-07.5** CI evidence is linked to the exact commit; a local "passed" claim without a run id
  is not acceptance.

**Required tests.** The full §10.13 / §11.19 matrix plus the §11.26 matrix plus the post-grant re-run.

**Status:** `TEST DEFINED — NOT RUN`.

---

## 3. OWN-018 / OWN-019 status

- **OWN-018 — upload-session token capability and replay contract: RECORDED.**
  Full text and threat model in `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` **§11.25**. Mapped to
  **AC-01** and **AC-03**. Status: `DESIGN ADDRESSED; all §11.25 tests NOT RUN`.
- **OWN-019 — upload completion vs membership revocation: RECORDED (Revision 5).**
  Full text in **§11.26**; DDL counterparts at `ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql`
  L1303 (lock policy) and L1571 (concurrency). Contains: finding, 5-point policy, canonical lock
  order, deadlock analysis, and a 10-case replay matrix (61–70). Mapped to **AC-02** and **AC-03**.
  Status: `DESIGN ADDRESSED; tests 61–70 NOT RUN`.
  The design document states that two-session PG16 probes were executed and recorded in an
  external task report (`CLAUDE-PR8-UPLOAD-MEMBERSHIP-REVOCATION-RACE-FIX-001`). That report is
  **not in the repository and carries no run id**, so per §0 it is recorded as
  `CLAIMED IN DOC — NO RUN ID`. AC-02 must not be treated as tested until the run id or the raw
  probe output is committed.

---

## 4. Risk register

| Risk ID | Description | Severity | Current status |
|---|---|---|---|
| R-01 | Token hash usable as bearer (OWN-018) | P1 | Design fixed (§11.25); test NOT RUN |
| R-02 | Revoke-during-completion authorizes on a stale snapshot (OWN-019) | P1 | Design fixed (§11.26, `FOR SHARE`); tests 61–70 NOT RUN |
| R-03 | Session-only asset with no canonical owner | P1 | Design fixed (§9.1); test NOT RUN |
| R-04 | Clean/available derived from attachment leg only | P1 | Design fixed (§9.2); test NOT RUN |
| R-05 | Runtime superuser / broad grants bypass owner guard | P1 | Design fixed (§11.12/11.17); test NOT RUN |
| R-06 | Scan-state backfill picks wrong verdict from mixed legacy rows | P1 | Precheck defined (§11.2); test NOT RUN |
| R-07 | Replay still returns ids after membership/session revocation | P1 | Design fixed (§11.26.3 gate); test 65/66 NOT RUN |
| R-08 | Grants regress after re-running init scripts | P2 | Post-deploy re-check defined (§11.23); NOT RUN |
| R-09 | Lock-order inversion by a bulk job touching membership + session rows | P2 | Operational rule documented (§11.26); no test |
| R-10 | "Probes executed" claim accepted without a committed run id | P2 | Mitigated by §0 vocabulary; artifact still missing |

---

## 5. Required test inventory (summary; all NOT RUN)

| AC | Test group | Source section | Expected evidence |
|---|---|---|---|
| AC-01 | Token capability + logging probe | §11.25 (53–60) | PG16 + API run id |
| AC-02 | Role matrix + revoke/suspend race | §6, §4.1, §11.26 (61–64, 69–70) | two-session PG16 + API run id |
| AC-03 | Replay / revoke / idempotency | §6, §11.25 (56,58), §11.26 (65–68) | API + concurrency run id |
| AC-04 | Owner / cross-tenant / migration backfill | §9.1, §10.3, §9.6 | PG16 + migration run id |
| AC-05 | Scan state / download / legacy regression | §6, §10.13 | PG16 + API run id |
| AC-06 | Runtime/scanner/maintenance ACL matrix | §11.19, §11.23 | PG16 role-matrix run id |
| AC-07 | Full PG16 matrix + post-grant re-check | §10.13, §11.19, §11.23, §11.26 | CI run id per commit |

---

## 6. Baseline delta log

| Reviewed baseline | Design doc | DDL draft | What changed |
|---|---|---|---|
| `50e4e74` (previous review) | Revision 5, 177 KB | 182 KB | OWN-019 absent → recorded as a blocking gap |
| **`44cd17b` (this revision)** | Revision 5, 184,247 B | 187,449 B | §11.26 added: OWN-019 policy, `FOR SHARE` locking in E.3a/E.4/replay, lock order + deadlock analysis, tests 61–70. AC-08 gap closed at design level. |

Peer state at the same moment (read-only, `git ls-remote` + PR API):
PR #2 head `a58d424` (unchanged), PR #6 head `21554b0` (unchanged), PR #8 head `44cd17b`
(moved — the earlier `50e4e74` is stale), PR #8 state `open` / `draft`, 20 commits, 83 comments,
`mergeable_state: clean`.

---

## 7. Unfinished / blocked

- No application code, migration or test was executed by this specification; it is documentation only.
- **No AC may be marked `VERIFIED`.** Every PG16 / API / E2E result in the design remains NOT RUN,
  and the one claimed PG16 probe has no committed run id (R-10).
- The scanner worker/provider is still not runnable end-to-end (design states this explicitly).
- PR #8 remains Draft; implementation stays **BLOCKED** until migrations, a real scanner worker,
  and PG16/E2E acceptance exist.
- This spec is stacked on PR #8's design; it does not modify `main`, PR #8 or its branch.

---

## 8. Exit criteria (to leave Draft)

1. Every AC-01…AC-07 test executed on PG16 with linked run ids, including §11.26 items 61–70 in
   two real connections with `lock_timeout`.
2. The §11.26 two-session probe output committed to the repo (closes R-10).
3. Post-deploy privilege re-verification attached (AC-07.3).
4. Legacy supplier attachment + existing product media regressions pass.
5. No merge, deploy or real-database migration performed as part of this spec.
