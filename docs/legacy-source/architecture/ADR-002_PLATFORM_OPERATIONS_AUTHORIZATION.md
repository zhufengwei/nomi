# ADR-002: Platform Operations Authorization and Supplier Review Boundary

- Status: Accepted for implementation baseline
- Date: 2026-12-09
- Scope: Internal NOMI platform operators; supplier application review and admission
- Depends on: ADR-001 identity and session boundary

## Context

Enterprise membership proves a user's relationship with one enterprise. It must never grant access to platform-wide supplier review, evidence verification, or supplier admission. The current schema contains review-event and admission records, but it does not yet define platform operator roles or permissions. Therefore review APIs must not be implemented with a hard-coded `admin` role, a client-supplied role header, an email allowlist, or enterprise membership.

## Decision

### 1. Separate platform authorization from enterprise membership

- Keep `user_account` as the canonical account mapped from the trusted OIDC issuer and subject (ADR-001).
- Add platform-only authorization records: `platform_role`, `platform_permission`, `platform_role_permission`, and `user_platform_role`.
- A platform role assignment is explicit, auditable, status-bearing, and granted by an already-authorized operator. It is not inferred from email domain, first login, enterprise owner status, or a token role claim.
- Permission checks are server-side and deny by default. The token establishes identity only; the database-backed platform assignment establishes current authorization.
- Initial permission codes are action-oriented, including `supplier_application.read`, `supplier_application.review`, `supplier_application.request_supplement`, `supplier_application.decide`, `supplier_admission.manage`, `evidence.verify`, and `platform_access.manage`.
- Avoid a universal super-admin bypass. Break-glass access, if ever required, must be a separate documented, time-limited, audited mechanism.

### 2. Scope and separation of duties

- Platform roles may be global initially; the schema should allow an optional scope type and scope identifier for future geographic or operational segmentation.
- Reviewers can read submitted application revisions and record review actions only when assigned the relevant permission.
- Admission approval is a separate permission from routine review. A reviewer must not silently turn a submitted application into an admitted supplier.
- Enterprise users cannot grant platform roles to themselves or other users.
- Platform operators' private research notes remain `operator_private` and are never exposed through enterprise-facing APIs.

### 3. Review state machine

Allowed application transitions are explicit:
- `submitted -> under_review` via `start_review`.
- `under_review -> supplement_required` via `request_supplement`.
- `under_review -> approved` via `approve`, subject to the admission workflow.
- `under_review -> rejected` via `reject`.
- `supplement_required -> submitted` only after the applicant creates a new immutable revision and resubmits.
- Reopening a decided application requires a distinct permission and a reason; it must not rewrite prior review events or revisions.

Every review event references the exact immutable application revision being reviewed. A decision transaction locks the application row, verifies its current state and revision, checks permission again, appends an immutable review event, and updates the current state atomically.

### 4. Supplier admission boundary

- Approval of an application and supplier admission are related but distinct business facts.
- Admission creation must be idempotent and reference the approved application and the exact approved revision.
- Admission must not be created merely because an application was submitted or a reviewer opened it.
- Enterprise and factory master records/relations must be created or reconciled through an explicit, auditable provisioning step. New-supplier approval must not invent or silently merge enterprise/factory identities.
- Existing-factory admission must preserve the verified enterprise-factory relationship and its provenance.

### 5. Audit and evidence

- Every platform permission grant/revocation and every review/decision/admission command must emit an audit event with actor, action, resource, outcome, request ID, and safe metadata.
- Never place access tokens, passwords, signed upload URLs, or private evidence contents in audit metadata.
- Review events and application revisions are append-only business history. Corrections are represented by new events, not destructive edits.
- Enterprise declarations, operator observations, third-party evidence, and AI inferences remain distinct provenance classes. AI output is never automatically promoted to verified evidence.

## Implementation gates

1. Add the platform role/permission schema and constraints as a new migration; do not edit the existing 001-004 SQL after baseline adoption.
2. Add migration/schema CI coverage and tests for deny-by-default, revoked assignments, permission separation, and scope checks.
3. Implement a reusable authorization dependency that queries current database grants; do not trust client headers or token role claims.
4. Implement review commands with state-transition and immutable-revision checks.
5. Implement admission provisioning only after enterprise/factory identity reconciliation and audit behavior are tested.
6. Add a separate bootstrap procedure for the first platform operator. It must be executed out-of-band by an authorized deployment operator, not by a public registration endpoint.

## Current implementation notes

The current backend baseline now includes:
- The forward-only 005 SQL migration and Alembic revision `0002_platform_ops_auth`.
- Database-backed `require_platform_permission` checks for active, non-expired global grants.
- A guarded out-of-band first-operator script at `backend/scripts/bootstrap_first_platform_operator.sql`.
- Audited grant/revoke APIs for reviewer, decision-maker, and evidence-verifier roles. The platform access manager role itself is intentionally excluded from API grants and revocations.
- Permission-gated application queue, revision detail, start-review, request-supplement, approve, and reject commands.

These are implementation endpoints, not a production-ready operator console. No account has been assigned a platform role by schema migration; first-operator bootstrap must be performed deliberately by the deployment operator after OIDC is configured.

## Consequences

The supplier application API remains applicant-only until these gates are complete. This is intentional: a visible admin screen or a hidden route is not an authorization system. No review/admission endpoint should be exposed before platform authorization is in place.
