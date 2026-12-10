# Legacy source archive

This directory preserves selected GNB source documents for migration traceability.

**These files are historical snapshots, not the current NOMI product specification.** They may contain outdated names, data models, feature scope, or assumptions. Current NOMI Phase 1 decisions take precedence:

- Enterprises declare and maintain their own data; submission is not admission.
- No third-party verification, certification, field inspection, or product testing workflow is included in Phase 1.
- Equipment records remain simple; no automatic capacity inference or capacity-calibration center.
- Enterprise disclosure is controlled by the enterprise and private by default.
- Cooperation messages, supply/demand messages, and group production are separate business objects.
- The current implementation and product decisions in active NOMI documentation are authoritative.

The runtime SQL required by Alembic is kept under backend/alembic/sql/. Copies under this archive are historical reference only. Do not execute archived SQL directly.

Source snapshot: GNB branch feat/factory-workbench-v1 at commit 1190c4ab4a97ddbe1eb3245e08f48816dc75d604, unless an individual migration was retrieved from its dependent feature PR branch.

The previous GNB bilingual marketing website from branch feat/nomi-global-marketing-site is preserved under marketing-site-v1/ only for traceability. It is superseded by the current marketing-site/ and must not be published as the active NOMI website because parts of its service wording conflict with the current Phase 1 scope.

## Other audited legacy work

- Earlier enterprise-discovery and private-factory-intelligence product drafts (PRs #18, #19, #21) and the mobile collector prototype (PR #20) are preserved under older-product/ and older-ui/. They are historical references, not active NOMI requirements.
- The private attachment design-only gate (PR #28) is preserved under storage/. Its early proposed duplicate-table model was superseded by the implemented forward-only attachment metadata migrations.
- The former bilingual GNB marketing site (PR #31) is preserved under marketing-site-v1/. The active site is marketing-site/.
- The older CRM / sales-visit prototype work from PRs #1–#17 is intentionally excluded from the NOMI active codebase because it belongs to a different product workflow. The original GNB repository and its branch history remain unchanged for recovery.
- Operational PostgreSQL backup/restore scripts from PR #25 are included in the active scripts/ directory with a runbook. They have syntax/safety CI coverage but have not undergone a real restore drill and do not back up object storage.

## Migration source coverage

The selected supplier-portal/workbench source chain (PRs #22, #23, #27, #29, #30, #34, and #36) is represented in the active NOMI source tree. Independent security/storage additions from PRs #32, #33, and #35 were also incorporated and tested. The original source branch review report is retained here as an archive item; it is not part of the runtime application.
