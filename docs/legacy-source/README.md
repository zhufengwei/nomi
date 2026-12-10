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
