# NOMI Product Taxonomy & Attribute Baseline v1

- Status: approved product-design baseline; implementation not yet authorized by this document alone.
- Scope: product taxonomy, category attributes, external-standard mappings, enterprise product capability boundaries.
- Non-goals: no production data import, no database migration, no external-standard bulk redistribution, no certification claims.

## 1. Decisions

1. NOMI owns its internal product taxonomy and stable internal identifiers.
2. GS1 GPC is the primary external classification reference for globally traded products.
3. UNSPSC is an additional procurement classification mapping, not the internal taxonomy owner.
4. ETIM is a technical-product classification and attribute reference where its domain applies; it is not a universal apparel/home-goods taxonomy.
5. Enterprise industry, NOMI product taxonomy, enterprise-declared producible product capabilities, factory process capabilities, and actual product records are separate concepts.
6. A product has one primary NOMI category; secondary category associations may be supported only where justified by retrieval use cases. Material, use-case tags, process steps, and technical attributes are not category nodes.
7. Category changes must not rewrite enterprise-authored product names, descriptions, material statements, process steps, or specifications.
8. Enterprise-entered process routes are ordered free-form steps (one step per record); no mandatory fixed process dictionary.
9. Attribute templates are category-specific and versioned. Enterprises may add custom attributes without altering the shared template.
10. Enterprise-declared capability does not create a product record, prove actual capacity, or imply NOMI verification.

## 2. Proposed top-level NOMI taxonomy (initial scope, not a claim of standards equivalence)

| Internal family key | Display name | Candidate subfamilies |
|---|---|---|
| TEXTILE | Textiles & fabrics | yarn, knitted fabric, woven fabric, nonwoven |
| APPAREL | Apparel & accessories | tops, bottoms, outerwear, dresses, workwear, sportswear, accessories |
| FOOTWEAR_BAGS | Footwear & bags | footwear, backpacks, luggage, components |
| HOME_TEXTILE | Home textiles | bedding, curtains, towels, carpets |
| FURNITURE | Furniture | seating, tables, beds, cabinets, sofas, shelving |
| HOME_STORAGE | Home & storage goods | household baskets, laundry baskets, storage boxes, organizers |
| KITCHEN | Kitchen & food-service goods | cookware, tableware, food containers, utensils |
| PLASTICS | Plastics & rubber products | injection-molded parts, containers, pipes, rubber seals, molded components |
| METALWORK | Metal products & hardware | sheet-metal parts, stamping, castings, forgings, fasteners, hinges |
| MACHINERY | Machinery & equipment | production machinery, packaging machinery, textile machinery, food machinery |
| MECHANICAL_PARTS | Mechanical components | bearings, gears, shafts, pumps, valves, machined parts |
| ELECTRICAL | Electrical & electronic products | motors, power supplies, switches, sensors, control boards |
| BUILDING | Building & finishing materials | doors, windows, flooring, tiles, sanitary products |
| PACKAGING | Paper & packaging | cartons, paper bags, labels, films, pallets |
| BAMBOO_WOOD | Bamboo, wood & woven crafts | bamboo baskets, wooden goods, wicker goods |
| CHEMICALS | Chemicals & industrial materials | resins, coatings, adhesives, industrial raw materials |
| MEDICAL_LAB | Medical & laboratory supplies | medical devices, lab consumables, protective supplies |
| SPORTS_OUTDOOR | Sports, outdoor & leisure goods | sports equipment, camping, outdoor products |

These are NOMI navigation families for the initial design scope. Before production seeding, each branch needs a reviewed child taxonomy, duplicate/overlap analysis, translations, and external mapping evidence. Do not assign external codes from name similarity alone.

## 3. Classification rules

- Classify by what the product is and its function/use, not by its material or manufacturing process.
- Keep finished goods, components, raw materials, and services distinguishable.
- The same physical form may map differently by function (e.g. household laundry basket vs industrial material-handling basket).
- The same product category can contain multiple materials (e.g. wood, metal, plastic chairs).
- Use-case tags and material tags support search but do not replace the primary category.
- Do not create a new category solely because a product has a different color, size, grade, or material.
- If a product is ambiguous, preserve the enterprise description and mark category mapping as unresolved for review; do not force a low-confidence mapping.

## 4. Reference examples for attribute-template design

These are candidate attributes, not mandatory required fields. Requiredness and allowed values must be reviewed per subcategory.

### Apparel
- material composition; fabric construction (knit/woven/nonwoven); fabric weight and unit; target wearer; fit; neckline; sleeve type; size system; care instructions.
- Variants commonly include size and color. Do not force every apparel product to use the same fields.

### Baskets and storage
- intended use; material; construction/weaving method; structure (lid, collapsible, stackable); capacity; dimensions; load rating; handle type.
- Keep household, laundry, food-service, retail-shopping, and industrial material-handling use cases distinct.

### Furniture
- furniture type; intended environment; primary material; surface finish; assembly type; dimensions; load rating; upholstery/fill where relevant.
- A wooden chair and a metal chair remain in the seating branch; material is an attribute.

### Plastics and rubber
- polymer/material grade; manufacturing process (attribute or enterprise capability, not category); part/application; dimensions; tolerance; hardness where relevant; color; food-contact or other compliance claims with evidence.
- Distinguish finished consumer goods, industrial containers, and custom components.

### Metalwork and hardware
- product function; material/grade; standard/grade reference; dimensions; thread/connection details; coating/surface treatment; tolerance; load rating where applicable.
- Distinguish a finished fastener from a machining or stamping service.

### Machinery and equipment
- machine function; application; throughput with unit and conditions; power; voltage/frequency; control system; working envelope; dimensions; weight; supported materials.
- Never infer actual capacity from a nominal model name.

### Packaging
- packaging function; material; structure; dimensions; capacity; closure; barrier properties; print/finish; recycled content where declared.
- Distinguish packaging products from packaging machinery and packaging services.

## 5. Category attribute model

The target logical model should support:
- category-scoped attribute definitions;
- attribute data types: text, decimal/integer, boolean, single-select, multi-select, range, measurement-with-unit, and structured value where justified;
- localized labels and help text;
- units and controlled options where shared meaning matters;
- requiredness by lifecycle/context (e.g. required for publishing vs optional draft);
- validation rules and display/search flags;
- template versioning and backward-compatible changes;
- enterprise custom attributes with explicit namespace/ownership;
- preservation of original enterprise-entered values and units.

Do not turn every free-form field into a global dictionary. Materials can have a controlled common vocabulary plus enterprise-entered grade/name. Process route steps remain enterprise-authored ordered records. Product names, model codes, descriptions, and special technical specifications remain enterprise-controlled.

## 6. Separate domain concepts

| Concept | Meaning | Must not be conflated with |
|---|---|---|
| Enterprise industry | Main business/industry classification of an enterprise | Products it offers |
| NOMI product category | What a product is | Material or process |
| Enterprise producible-product capability | Product families an enterprise says it can make | Actual product catalog or verified capacity |
| Factory process capability | Processes a factory declares it can perform | Product's actual ordered process route |
| Product record | An enterprise's actual catalog item | A capability declaration |
| Factory capacity record | Declared capacity with period/unit/source | Product category alone or inferred output |

## 7. Existing repository baseline — confirmed from main source files

The following already exist in the main-branch source reviewed for this baseline:
- `gnb_product_category`: scheme_code, scheme_version, category_code, category_name, parent_id, description, is_active, sort_order; unique by scheme/version/code.
- `enterprise_product_category`: enterprise-owned category tree, separate from platform taxonomy.
- `product_gnb_category`: product-to-platform-category relation with primary flag and enterprise confirmation fields.
- `product_enterprise_category`: product-to-enterprise-category relation.
- `product_variant_specification`: enterprise-defined attribute_name/value/unit_code records.
- `gnb_process_category` and `factory_process_capability`: factory process capability taxonomy, separate from product process route.
- `factory_capacity_record`: capacity can refer to product or product category, with quantity, unit, period and statistic date.
- `workbench_products.py`: product create/update currently accepts a free-form `category_name`, creates/reuses an enterprise category, stores material as free text, and stores variant specifications as free-form name/value/unit.

Source files reviewed:
- `backend/alembic/sql/0002_002_product_catalog.sql` (blob SHA `551ebabc63fdfbef789a6ff7a882ed3e234fee02`)
- `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql` (blob SHA `bebef33dc8847b13ad56258976c848d6f44a9d37`)
- `backend/app/api/workbench_products.py` (blob SHA `822ee87e866e35820ccdaf4ba62696d44e3649d9`)
- `backend/alembic/versions/0011_product_factory_workbench.py` (blob SHA `994dd3f971b030781e7dc1604383c6be14662234`)

This is source-level evidence only. It does not prove that migrations have been applied to any particular database or that all API/UI paths are complete.

## 8. External-standard governance

- Maintain external mappings as source scheme + exact version + external code + source label + mapping confidence + review status + evidence/source reference + license metadata.
- Store only data whose license permits the intended internal/commercial use and redistribution. Free download does not imply redistribution rights.
- GS1 GPC: use as the primary comparison reference; confirm commercial use, derived-data, and redistribution terms before importing or redistributing bulk data.
- UNSPSC: confirm written permissions for the intended commercial product use before bulk reproduction or redistribution.
- ETIM: use only within the applicable license and attribution conditions; do not assume ETIM covers apparel, household baskets, or all furniture.
- NOMI translations are NOMI translations, not official translations from the standards body.
- Every imported standard release must record version, download date, source, checksum, license review, and change impact.

## 9. Required implementation sequence

### Phase 0 — read-only schema/API/UI audit
1. Inspect all migrations and live model/API/UI references for the existing category and attribute tables.
2. Establish current migration head and supported database baseline; do not connect to production/shared databases.
3. Trace product create/list/detail/update, enterprise category editing, factory capability, capacity records, and process capability.
4. Identify current front-end form state and API contract; distinguish shipped code, PR-only code, and static prototype.
5. Produce a table of reuse/extend/deprecate candidates and migration/data risks.

### Phase 1 — taxonomy and mapping specification
1. Define stable NOMI category IDs/codes and parent/child rules.
2. Review the 18 top-level families and create a controlled first-release child taxonomy.
3. Map sample products (T-shirt, blouse, trousers, laundry basket, household woven basket, industrial tote, chair, table, cabinet, injection-molded part, fastener, packaging carton, packaging machine) against GS1/UNSPSC/ETIM only when exact source-version evidence exists.
4. Mark unresolved and low-confidence mappings explicitly.
5. Complete license review before any bulk external data import.

### Phase 2 — attribute-template specification
1. Define template/attribute/option/unit semantics and versioning.
2. Create reviewed templates for apparel, baskets/storage, furniture, plastics, metalwork, machinery, and packaging.
3. Define draft-vs-publish requiredness and enterprise custom attribute behavior.
4. Keep process routes as ordered enterprise-entered steps.

### Phase 3 — implementation proposal
1. Prefer extending existing `gnb_product_category` and related tables if their semantics fit; do not create duplicate taxonomy tables without a documented gap.
2. Add only the minimum required schema/API/UI changes after Phase 0 evidence and an explicit implementation plan.
3. Preserve existing enterprise categories and product specifications during migration.
4. Add tests for tenant isolation, primary-category uniqueness, hierarchy integrity, mapping versioning, custom attributes, units, and category-template validation.
5. No production migration, deployment, merge, or bulk standard import without separate review/approval.

## 10. Acceptance scenarios

- A cotton T-shirt and a polyester T-shirt share the appropriate apparel category while retaining distinct material composition.
- A household laundry basket and an industrial material-handling basket do not get forced into one category just because both are baskets.
- A wooden chair and metal chair share the appropriate chair/seating category while retaining different materials.
- A factory that declares it can produce plastic storage baskets does not automatically gain a product record.
- A product's process route can contain arbitrary ordered enterprise-authored steps (e.g. cutting, sewing, finishing; or injection molding, trimming, assembly).
- A product category template can add a new optional attribute without rewriting historical product values.
- An external mapping with unknown license/version or uncertain semantic match cannot be published as verified.
- No UI labels a self-declared attribute, capability, or capacity as NOMI-certified or independently verified.
