"""Bounded NOMI Product Taxonomy v1 manifest loader and INSERT-only seeder.

This module is intentionally *not* imported by application startup and is not
an Alembic migration. It is invoked by the operator CLI
``backend/scripts/seed_nomi_taxonomy_v1.py`` (or tests) against a local /
development PostgreSQL 16 database.

Safety properties:
- The versioned JSON manifest is verified (SHA-256 over canonical JSON plus
  structural invariants) before any database read or write.
- Preview is the default and writes nothing.
- ``apply=True`` runs in a single transaction.
- Writes are INSERT-only, keyed by stable unique keys:
  * ``gnb_product_category``: ``(scheme_code, scheme_version, category_code)``
  * ``product_attribute_definition``: ``attribute_code`` (the manifest's
    ``definition_code``)
  * ``product_attribute_option``: ``(attribute_definition_id, option_code)``
  * ``product_category_attribute``:
    ``(category_id, attribute_definition_id, template_version)``
- An existing row with identical content is skipped. An existing row with any
  differing field (or an unexpected extra template/option row for a seeded
  key) aborts the run without overwriting anything.
- No UPDATE, DELETE or TRUNCATE is issued. Enterprise categories, product
  relations and product rows are never touched.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, text

MANIFEST_PATH = Path(__file__).with_name("nomi_taxonomy_v1_seed.json")

SCHEME_CODE = "NOMI"
SCHEME_VERSION = "v1"
TAXONOMY_VERSION = "v1"
MANIFEST_FORMAT_VERSION = 1
EXPECTED_CATEGORY_COUNT = 58
EXPECTED_TOP_LEVEL_COUNT = 18
EXPECTED_CHILD_COUNT = 40
EXPECTED_TEMPLATE_COUNT = 11
EXPECTED_TEMPLATE_VERSION = 1
MAX_DEPTH = 4
ADVISORY_LOCK_KEY = "NOMI:taxonomy-seed:v1"

ALLOWED_DATA_TYPES = frozenset(
    {
        "text",
        "decimal",
        "integer",
        "boolean",
        "single_select",
        "multi_select",
        "measurement",
        "range",
        "structured",
    }
)
ATTRIBUTE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

CATEGORY_KEYS = frozenset(
    {
        "category_code",
        "category_name",
        "english_key",
        "parent_code",
        "description",
        "is_active",
        "sort_order",
    }
)
TEMPLATE_KEYS = frozenset({"category_code", "template_version", "attributes"})
TEMPLATE_ATTRIBUTE_KEYS = frozenset(
    {
        "attribute_code",
        "definition_code",
        "label",
        "data_type",
        "required",
        "unit",
        "description",
        "options",
    }
)
OPTION_KEYS = frozenset({"value", "label"})

# Ruling C: the N14 industrial turnover crate / material box placeholder must
# not receive a code and must not be seeded.
PENDING_REVIEW_NAME_FRAGMENTS = ("周转筐", "物料箱")
PENDING_REVIEW_PARENT_CODE = "N14"


class ManifestError(ValueError):
    """Manifest checksum or structural validation failed."""


class SeedConflictError(RuntimeError):
    """Applying the seed found existing rows with differing content."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        conflicts = report.get("conflicts", [])
        super().__init__(
            f"NOMI taxonomy v1 seed aborted with {len(conflicts)} conflict(s); "
            "no rows were written"
        )


@dataclass(frozen=True)
class CategorySpec:
    category_code: str
    category_name: str
    english_key: str | None
    parent_code: str | None
    description: str | None
    is_active: bool
    sort_order: int
    depth: int


@dataclass(frozen=True)
class OptionSpec:
    value: str
    label: str
    sort_order: int


@dataclass(frozen=True)
class DefinitionSpec:
    definition_code: str
    attribute_code: str
    label: str
    data_type: str
    description: str | None
    unit: str | None
    options: tuple[OptionSpec, ...]


@dataclass(frozen=True)
class TemplateAttributeSpec:
    attribute_code: str
    definition_code: str
    required: bool
    unit: str | None
    sort_order: int


@dataclass(frozen=True)
class TemplateSpec:
    category_code: str
    template_version: int
    attributes: tuple[TemplateAttributeSpec, ...]


@dataclass(frozen=True)
class ManifestSpec:
    scheme_code: str
    scheme_version: str
    taxonomy_version: str
    checksum: str
    categories: tuple[CategorySpec, ...]
    definitions: tuple[DefinitionSpec, ...]
    templates: tuple[TemplateSpec, ...]

    @property
    def categories_by_code(self) -> dict[str, CategorySpec]:
        return {item.category_code: item for item in self.categories}

    @property
    def definitions_by_code(self) -> dict[str, DefinitionSpec]:
        return {item.definition_code: item for item in self.definitions}

    @property
    def option_count(self) -> int:
        return sum(len(item.options) for item in self.definitions)

    @property
    def template_attribute_count(self) -> int:
        return sum(len(item.attributes) for item in self.templates)


def canonical_manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    """Canonical serialization used for the manifest SHA-256 checksum.

    Sorted keys, UTF-8, compact separators, Unicode preserved; the top-level
    ``checksum`` key is excluded.
    """
    payload = {key: value for key, value in manifest.items() if key != "checksum"}
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


def compute_manifest_checksum(manifest: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_manifest_bytes(manifest)).hexdigest()


def load_manifest(path: str | Path | None = None) -> dict[str, Any]:
    manifest_path = Path(path) if path is not None else MANIFEST_PATH
    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot read manifest {manifest_path}: {exc}") from None
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ManifestError(f"manifest is not valid JSON: {exc}") from None
    if not isinstance(manifest, dict):
        raise ManifestError("manifest root must be a JSON object")
    return manifest


def verify_manifest(manifest: Mapping[str, Any]) -> ManifestSpec:
    """Verify checksum and structural invariants, returning typed specs.

    Raises ManifestError on any problem. Does not touch the database.
    """
    if not isinstance(manifest, Mapping):
        raise ManifestError("manifest root must be a JSON object")

    checksum = manifest.get("checksum")
    if not isinstance(checksum, Mapping):
        raise ManifestError("manifest is missing the 'checksum' object")
    if checksum.get("algorithm") != "sha256":
        raise ManifestError("manifest checksum algorithm must be 'sha256'")
    claimed = checksum.get("value")
    if not isinstance(claimed, str) or not HEX64_RE.fullmatch(claimed):
        raise ManifestError("manifest checksum value must be 64 lowercase hex characters")
    computed = compute_manifest_checksum(manifest)
    if computed != claimed:
        raise ManifestError(
            "manifest checksum mismatch: "
            f"declared={claimed} computed={computed}; refusing to continue"
        )

    if manifest.get("manifest_format_version") != MANIFEST_FORMAT_VERSION:
        raise ManifestError(
            f"manifest_format_version must be {MANIFEST_FORMAT_VERSION}"
        )
    if manifest.get("scheme_code") != SCHEME_CODE:
        raise ManifestError(f"scheme_code must be {SCHEME_CODE!r}")
    if manifest.get("scheme_version") != SCHEME_VERSION:
        raise ManifestError(f"scheme_version must be {SCHEME_VERSION!r}")
    if manifest.get("taxonomy_version") != TAXONOMY_VERSION:
        raise ManifestError(f"taxonomy_version must be {TAXONOMY_VERSION!r}")

    categories = _validate_categories(manifest.get("categories"))
    definitions, templates = _validate_templates(
        manifest.get("attribute_templates"),
        categories,
    )
    return ManifestSpec(
        scheme_code=SCHEME_CODE,
        scheme_version=SCHEME_VERSION,
        taxonomy_version=TAXONOMY_VERSION,
        checksum=claimed,
        categories=tuple(categories),
        definitions=tuple(definitions),
        templates=tuple(templates),
    )


def _validate_categories(raw: Any) -> list[CategorySpec]:
    if not isinstance(raw, list):
        raise ManifestError("categories must be a list")
    if len(raw) != EXPECTED_CATEGORY_COUNT:
        raise ManifestError(
            f"categories must contain exactly {EXPECTED_CATEGORY_COUNT} nodes, got {len(raw)}"
        )

    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ManifestError(f"categories[{index}] must be an object")
        extra = set(item) - CATEGORY_KEYS
        missing = CATEGORY_KEYS - set(item)
        if extra or missing:
            raise ManifestError(
                f"categories[{index}] keys mismatch: missing={sorted(missing)} extra={sorted(extra)}"
            )
        code = item.get("category_code")
        name = item.get("category_name")
        parent = item.get("parent_code")
        description = item.get("description")
        is_active = item.get("is_active")
        sort_order = item.get("sort_order")
        english_key = item.get("english_key")
        if not isinstance(code, str) or not code:
            raise ManifestError(f"categories[{index}].category_code must be a non-empty string")
        if code in seen:
            raise ManifestError(f"duplicate category_code {code!r}")
        seen.add(code)
        if not isinstance(name, str) or not name.strip():
            raise ManifestError(f"category {code} category_name must be a non-empty string")
        if parent is not None and (not isinstance(parent, str) or not parent):
            raise ManifestError(f"category {code} parent_code must be null or a non-empty string")
        if description is not None and not isinstance(description, str):
            raise ManifestError(f"category {code} description must be null or a string")
        if is_active is not True:
            raise ManifestError(f"category {code} must be seeded with is_active=true")
        if not isinstance(sort_order, int) or isinstance(sort_order, bool):
            raise ManifestError(f"category {code} sort_order must be an integer")
        if english_key is not None and (not isinstance(english_key, str) or not english_key):
            raise ManifestError(f"category {code} english_key must be null or a non-empty string")
        if any(fragment in name for fragment in PENDING_REVIEW_NAME_FRAGMENTS):
            raise ManifestError(
                f"category {code} {name!r} is a pending-review placeholder and must not be seeded"
            )
        if code.startswith(f"{PENDING_REVIEW_PARENT_CODE}-"):
            raise ManifestError(
                f"category {code} is under {PENDING_REVIEW_PARENT_CODE}; "
                "the V1 bounded seed has no approved N14 children"
            )
        parsed.append(dict(item))

    by_code = {item["category_code"]: item for item in parsed}
    roots = [item for item in parsed if item["parent_code"] is None]
    children = [item for item in parsed if item["parent_code"] is not None]
    if len(roots) != EXPECTED_TOP_LEVEL_COUNT:
        raise ManifestError(
            f"expected {EXPECTED_TOP_LEVEL_COUNT} top-level categories, got {len(roots)}"
        )
    if len(children) != EXPECTED_CHILD_COUNT:
        raise ManifestError(f"expected {EXPECTED_CHILD_COUNT} child categories, got {len(children)}")

    expected_roots = [f"N{number:02d}" for number in range(1, EXPECTED_TOP_LEVEL_COUNT + 1)]
    for number, root in enumerate(expected_roots, start=1):
        item = by_code.get(root)
        if item is None or item["parent_code"] is not None:
            raise ManifestError(f"top-level category {root} is missing or has a parent")
        expected_order = number * 10
        if item["sort_order"] != expected_order:
            raise ManifestError(
                f"top-level category {root} sort_order must be {expected_order}, "
                f"got {item['sort_order']}"
            )
        if not item["english_key"]:
            raise ManifestError(f"top-level category {root} requires an english_key")
    for item in parsed:
        code = item["category_code"]
        if item["parent_code"] is None and code not in expected_roots:
            raise ManifestError(f"unexpected top-level category code {code!r}")
        if item["parent_code"] is not None and item["english_key"] is not None:
            raise ManifestError(f"child category {code} must not define english_key")

    # Parent resolution, cycle detection and depth.
    depths: dict[str, int] = {}
    for item in parsed:
        code = item["category_code"]
        chain: list[str] = []
        current = item
        while True:
            current_code = current["category_code"]
            if current_code in chain:
                raise ManifestError(f"category cycle detected involving {current_code!r}")
            chain.append(current_code)
            parent_code = current["parent_code"]
            if parent_code is None:
                break
            if parent_code == current_code:
                raise ManifestError(f"category {current_code!r} references itself as parent")
            if parent_code not in by_code:
                raise ManifestError(
                    f"category {code!r} references unknown parent {parent_code!r}"
                )
            current = by_code[parent_code]
        depth = len(chain)
        if depth > MAX_DEPTH:
            raise ManifestError(
                f"category {code!r} depth {depth} exceeds maximum depth {MAX_DEPTH}"
            )
        depths[code] = depth

    # Deterministic sibling sort order: direct children of every parent sorted
    # by category_code ascending receive 10, 20, 30, ...
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    for item in parsed:
        if item["parent_code"] is not None:
            children_by_parent[item["parent_code"]].append(item["category_code"])
    for parent_code, child_codes in children_by_parent.items():
        for position, child_code in enumerate(sorted(child_codes), start=1):
            expected_order = position * 10
            actual_order = by_code[child_code]["sort_order"]
            if actual_order != expected_order:
                raise ManifestError(
                    f"child {child_code} sort_order must be {expected_order} under "
                    f"{parent_code}, got {actual_order}"
                )

    # Manifest order (roots in canonical N order, children in declared order).
    return [
        CategorySpec(
            category_code=item["category_code"],
            category_name=item["category_name"],
            english_key=item["english_key"],
            parent_code=item["parent_code"],
            description=item["description"],
            is_active=item["is_active"],
            sort_order=item["sort_order"],
            depth=depths[item["category_code"]],
        )
        for item in parsed
    ]


def _validate_templates(
    raw: Any,
    categories: Sequence[CategorySpec],
) -> tuple[list[DefinitionSpec], list[TemplateSpec]]:
    if not isinstance(raw, list):
        raise ManifestError("attribute_templates must be a list")
    if len(raw) != EXPECTED_TEMPLATE_COUNT:
        raise ManifestError(
            f"attribute_templates must contain exactly {EXPECTED_TEMPLATE_COUNT} templates, "
            f"got {len(raw)}"
        )

    category_codes = {item.category_code for item in categories}
    raw_attributes: list[tuple[str, list[dict[str, Any]]]] = []
    seen_categories: set[str] = set()
    for index, template in enumerate(raw):
        if not isinstance(template, Mapping):
            raise ManifestError(f"attribute_templates[{index}] must be an object")
        if set(template) != TEMPLATE_KEYS:
            raise ManifestError(
                f"attribute_templates[{index}] keys mismatch: "
                f"missing={sorted(TEMPLATE_KEYS - set(template))} "
                f"extra={sorted(set(template) - TEMPLATE_KEYS)}"
            )
        category_code = template.get("category_code")
        if not isinstance(category_code, str) or category_code not in category_codes:
            raise ManifestError(
                f"attribute_templates[{index}] references unknown category {category_code!r}"
            )
        if category_code in seen_categories:
            raise ManifestError(f"duplicate attribute template for {category_code}")
        seen_categories.add(category_code)
        if template.get("template_version") != EXPECTED_TEMPLATE_VERSION:
            raise ManifestError(
                f"template for {category_code} must have template_version "
                f"{EXPECTED_TEMPLATE_VERSION}"
            )
        attributes = template.get("attributes")
        if not isinstance(attributes, list) or not attributes:
            raise ManifestError(f"template for {category_code} must have a non-empty attributes list")

        seen_attribute_codes: set[str] = set()
        cleaned: list[dict[str, Any]] = []
        for attr_index, attr in enumerate(attributes):
            if not isinstance(attr, Mapping):
                raise ManifestError(
                    f"template {category_code} attribute[{attr_index}] must be an object"
                )
            if set(attr) != TEMPLATE_ATTRIBUTE_KEYS:
                raise ManifestError(
                    f"template {category_code} attribute[{attr_index}] keys mismatch: "
                    f"missing={sorted(TEMPLATE_ATTRIBUTE_KEYS - set(attr))} "
                    f"extra={sorted(set(attr) - TEMPLATE_ATTRIBUTE_KEYS)}"
                )
            code = attr.get("attribute_code")
            definition_code = attr.get("definition_code")
            label = attr.get("label")
            data_type = attr.get("data_type")
            required = attr.get("required")
            unit = attr.get("unit")
            description = attr.get("description")
            options = attr.get("options")
            if not isinstance(code, str) or not ATTRIBUTE_CODE_RE.fullmatch(code):
                raise ManifestError(
                    f"template {category_code} has invalid attribute_code {code!r}"
                )
            if code in seen_attribute_codes:
                raise ManifestError(f"template {category_code} has duplicate attribute {code}")
            seen_attribute_codes.add(code)
            if not isinstance(definition_code, str) or not ATTRIBUTE_CODE_RE.fullmatch(
                definition_code
            ):
                raise ManifestError(
                    f"template {category_code} attribute {code} has invalid "
                    f"definition_code {definition_code!r}"
                )
            if not isinstance(label, str) or not label.strip():
                raise ManifestError(
                    f"template {category_code} attribute {code} label must be non-empty"
                )
            if data_type not in ALLOWED_DATA_TYPES:
                raise ManifestError(
                    f"template {category_code} attribute {code} has unsupported data_type "
                    f"{data_type!r}"
                )
            if not isinstance(required, bool):
                raise ManifestError(
                    f"template {category_code} attribute {code} required must be boolean"
                )
            if data_type == "measurement":
                if not isinstance(unit, str) or not unit.strip():
                    raise ManifestError(
                        f"template {category_code} measurement attribute {code} requires a unit"
                    )
            elif unit is not None:
                raise ManifestError(
                    f"template {category_code} attribute {code} must not define a unit for "
                    f"data_type {data_type!r}"
                )
            if description is not None and not isinstance(description, str):
                raise ManifestError(
                    f"template {category_code} attribute {code} description must be null or string"
                )
            if not isinstance(options, list):
                raise ManifestError(
                    f"template {category_code} attribute {code} options must be a list"
                )
            cleaned_options: list[dict[str, str]] = []
            seen_values: set[str] = set()
            for option in options:
                if not isinstance(option, Mapping) or set(option) != OPTION_KEYS:
                    raise ManifestError(
                        f"template {category_code} attribute {code} option must have "
                        "exactly 'value' and 'label'"
                    )
                value = option.get("value")
                option_label = option.get("label")
                if not isinstance(value, str) or not value.strip():
                    raise ManifestError(
                        f"template {category_code} attribute {code} option value must be non-empty"
                    )
                if not isinstance(option_label, str) or not option_label.strip():
                    raise ManifestError(
                        f"template {category_code} attribute {code} option {value} "
                        "label must be non-empty"
                    )
                if value in seen_values:
                    raise ManifestError(
                        f"template {category_code} attribute {code} duplicate option {value!r}"
                    )
                seen_values.add(value)
                cleaned_options.append({"value": value, "label": option_label})
            if data_type in {"single_select", "multi_select"}:
                if not cleaned_options:
                    raise ManifestError(
                        f"template {category_code} select attribute {code} requires options"
                    )
            elif cleaned_options:
                raise ManifestError(
                    f"template {category_code} attribute {code} of type {data_type!r} "
                    "must not define options"
                )
            cleaned.append(
                {
                    "attribute_code": code,
                    "definition_code": definition_code,
                    "label": label,
                    "data_type": data_type,
                    "required": required,
                    "unit": unit,
                    "description": description,
                    "options": cleaned_options,
                }
            )
        raw_attributes.append((category_code, cleaned))

    # Definition scoping rule: identical signature across all occurrences may
    # share the plain attribute_code; differing variants must be scoped to
    # <category_slug>_<attribute_code>.
    signatures: dict[str, list[tuple[Any, ...]]] = defaultdict(list)

    def signature(attr: Mapping[str, Any]) -> tuple[Any, ...]:
        return (
            attr["attribute_code"],
            attr["label"],
            attr["data_type"],
            attr["description"],
            attr["unit"],
            tuple((item["value"], item["label"]) for item in attr["options"]),
        )

    for _, attributes in raw_attributes:
        for attr in attributes:
            signatures[attr["attribute_code"]].append(signature(attr))

    for category_code, attributes in raw_attributes:
        slug = category_code.lower().replace("-", "_")
        for attr in attributes:
            code = attr["attribute_code"]
            distinct = len(set(signatures[code]))
            expected_definition_code = code if distinct == 1 else f"{slug}_{code}"
            if attr["definition_code"] != expected_definition_code:
                raise ManifestError(
                    f"template {category_code} attribute {code} definition_code must be "
                    f"{expected_definition_code!r}, got {attr['definition_code']!r}"
                )

    # Group attributes by definition_code and ensure one coherent definition.
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    definition_order: list[str] = []
    for _, attributes in raw_attributes:
        for attr in attributes:
            definition_code = attr["definition_code"]
            if definition_code not in grouped:
                definition_order.append(definition_code)
            grouped[definition_code].append(attr)

    definitions: list[DefinitionSpec] = []
    for definition_code in definition_order:
        items = grouped[definition_code]
        first = items[0]
        first_signature = signature(first)
        for item in items[1:]:
            if signature(item) != first_signature:
                raise ManifestError(
                    f"definition_code {definition_code!r} is shared by differing attributes"
                )
        options = tuple(
            OptionSpec(value=option["value"], label=option["label"], sort_order=(index + 1) * 10)
            for index, option in enumerate(first["options"])
        )
        definitions.append(
            DefinitionSpec(
                definition_code=definition_code,
                attribute_code=first["attribute_code"],
                label=first["label"],
                data_type=first["data_type"],
                description=first["description"],
                unit=first["unit"],
                options=options,
            )
        )

    templates: list[TemplateSpec] = []
    for category_code, attributes in raw_attributes:
        templates.append(
            TemplateSpec(
                category_code=category_code,
                template_version=EXPECTED_TEMPLATE_VERSION,
                attributes=tuple(
                    TemplateAttributeSpec(
                        attribute_code=attr["attribute_code"],
                        definition_code=attr["definition_code"],
                        required=attr["required"],
                        unit=attr["unit"],
                        sort_order=(index + 1) * 10,
                    )
                    for index, attr in enumerate(attributes)
                ),
            )
        )
    return definitions, templates


def _existing_categories(connection: Connection, spec: ManifestSpec) -> dict[str, dict[str, Any]]:
    rows = connection.execute(
        text(
            """
            SELECT c.id::text AS category_id,
                   c.category_code,
                   c.category_name,
                   c.parent_id::text AS parent_id,
                   p.category_code AS parent_code,
                   p.scheme_code AS parent_scheme_code,
                   p.scheme_version AS parent_scheme_version,
                   c.description,
                   c.is_active,
                   c.sort_order
            FROM gnb_product_category c
            LEFT JOIN gnb_product_category p ON p.id = c.parent_id
            WHERE c.scheme_code = :scheme_code
              AND c.scheme_version = :scheme_version
            """
        ),
        {"scheme_code": spec.scheme_code, "scheme_version": spec.scheme_version},
    )
    return {row["category_code"]: dict(row) for row in rows.mappings().all()}


def _existing_definitions(
    connection: Connection,
    definition_codes: Sequence[str],
) -> dict[str, dict[str, Any]]:
    if not definition_codes:
        return {}
    rows = connection.execute(
        text(
            """
            SELECT id::text AS definition_id,
                   attribute_code,
                   data_type,
                   default_label,
                   description,
                   unit_dimension,
                   is_active
            FROM product_attribute_definition
            WHERE attribute_code = ANY(CAST(:codes AS text[]))
            """
        ),
        {"codes": list(definition_codes)},
    )
    return {row["attribute_code"]: dict(row) for row in rows.mappings().all()}


def _existing_options(
    connection: Connection,
    definition_ids: Sequence[str],
) -> dict[str, dict[str, dict[str, Any]]]:
    if not definition_ids:
        return {}
    rows = connection.execute(
        text(
            """
            SELECT attribute_definition_id::text AS definition_id,
                   option_code,
                   default_label,
                   sort_order,
                   is_active
            FROM product_attribute_option
            WHERE attribute_definition_id = ANY(CAST(:ids AS uuid[]))
            ORDER BY attribute_definition_id, sort_order, option_code
            """
        ),
        {"ids": list(definition_ids)},
    )
    grouped: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows.mappings().all():
        item = dict(row)
        grouped[item["definition_id"]][item["option_code"]] = item
    return grouped


def _existing_template_rows(
    connection: Connection,
    category_ids: Sequence[str],
) -> list[dict[str, Any]]:
    if not category_ids:
        return []
    rows = connection.execute(
        text(
            """
            SELECT template.id::text AS template_row_id,
                   template.category_id::text AS category_id,
                   template.attribute_definition_id::text AS definition_id,
                   definition.attribute_code AS definition_code,
                   template.template_version,
                   template.is_required,
                   template.is_searchable,
                   template.is_filterable,
                   template.sort_order,
                   template.validation_config,
                   template.default_unit_code,
                   template.is_variant_level,
                   template.valid_from::text AS valid_from,
                   template.valid_to::text AS valid_to
            FROM product_category_attribute template
            JOIN product_attribute_definition definition
              ON definition.id = template.attribute_definition_id
            WHERE template.category_id = ANY(CAST(:ids AS uuid[]))
            ORDER BY template.category_id, template.template_version,
                     template.sort_order, definition.attribute_code
            """
        ),
        {"ids": list(category_ids)},
    )
    return [dict(row) for row in rows.mappings().all()]


def _diff_fields(
    expected: Mapping[str, Any],
    existing: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    differences: dict[str, dict[str, Any]] = {}
    for field, expected_value in expected.items():
        actual = existing.get(field)
        if actual != expected_value:
            differences[field] = {"manifest": expected_value, "existing": actual}
    return differences


def _build_plan(
    connection: Connection,
    spec: ManifestSpec,
) -> dict[str, Any]:
    existing_categories = _existing_categories(connection, spec)
    existing_definitions = _existing_definitions(
        connection, [item.definition_code for item in spec.definitions]
    )

    would_insert: dict[str, list[dict[str, Any]]] = {
        "categories": [],
        "definitions": [],
        "options": [],
        "templates": [],
    }
    would_skip: dict[str, list[Any]] = {
        "categories": [],
        "definitions": [],
        "options": [],
        "templates": [],
    }
    conflicts: list[dict[str, Any]] = []

    # --- Categories -------------------------------------------------------
    categories_by_code = spec.categories_by_code
    ordered_categories = sorted(
        spec.categories,
        key=lambda item: (item.depth, item.sort_order, item.category_code),
    )
    category_ids: dict[str, str] = {}
    new_categories: list[CategorySpec] = []
    for category in ordered_categories:
        existing = existing_categories.get(category.category_code)
        if existing is None:
            new_categories.append(category)
            would_insert["categories"].append(
                {
                    "category_code": category.category_code,
                    "category_name": category.category_name,
                    "parent_code": category.parent_code,
                    "is_active": category.is_active,
                    "sort_order": category.sort_order,
                }
            )
            continue
        category_ids[category.category_code] = existing["category_id"]

        existing_parent_code: str | None = None
        parent_problem: str | None = None
        if existing["parent_id"] is not None:
            if (
                existing["parent_scheme_code"] != spec.scheme_code
                or existing["parent_scheme_version"] != spec.scheme_version
            ):
                parent_problem = (
                    "existing parent_id does not resolve to a "
                    f"{spec.scheme_code}/{spec.scheme_version} category"
                )
            else:
                existing_parent_code = existing["parent_code"]
        expected = {
            "category_name": category.category_name,
            "parent_code": category.parent_code,
            "description": category.description,
            "is_active": category.is_active,
            "sort_order": category.sort_order,
        }
        existing_fields = {
            "category_name": existing["category_name"],
            "parent_code": existing_parent_code,
            "description": existing["description"],
            "is_active": existing["is_active"],
            "sort_order": existing["sort_order"],
        }
        differences = _diff_fields(expected, existing_fields)
        if parent_problem is not None:
            differences["parent_id"] = {"manifest": "same scheme/version", "existing": parent_problem}
        if differences:
            conflicts.append(
                {
                    "entity": "category",
                    "key": category.category_code,
                    "differences": differences,
                }
            )
        else:
            would_skip["categories"].append(category.category_code)

    # --- Attribute definitions and options --------------------------------
    existing_definition_ids = {
        code: row["definition_id"] for code, row in existing_definitions.items()
    }
    existing_options = _existing_options(
        connection,
        list(existing_definition_ids.values()),
    )
    definition_conflict_codes: set[str] = set()
    for definition in spec.definitions:
        existing = existing_definitions.get(definition.definition_code)
        if existing is None:
            would_insert["definitions"].append(
                {
                    "definition_code": definition.definition_code,
                    "attribute_code": definition.attribute_code,
                    "label": definition.label,
                    "data_type": definition.data_type,
                    "description": definition.description,
                    "options": [option.value for option in definition.options],
                }
            )
            for option in definition.options:
                would_insert["options"].append(
                    {
                        "definition_code": definition.definition_code,
                        "option_code": option.value,
                        "default_label": option.label,
                        "sort_order": option.sort_order,
                    }
                )
            continue

        expected_definition = {
            "data_type": definition.data_type,
            "default_label": definition.label,
            "description": definition.description,
            "unit_dimension": None,
            "is_active": True,
        }
        differences = _diff_fields(expected_definition, existing)
        if differences:
            definition_conflict_codes.add(definition.definition_code)
            conflicts.append(
                {
                    "entity": "attribute_definition",
                    "key": definition.definition_code,
                    "differences": differences,
                }
            )
            continue

        would_skip["definitions"].append(definition.definition_code)
        options_by_code = existing_options.get(existing["definition_id"], {})
        expected_option_codes = {option.value for option in definition.options}
        for option in definition.options:
            current = options_by_code.get(option.value)
            if current is None:
                would_insert["options"].append(
                    {
                        "definition_code": definition.definition_code,
                        "option_code": option.value,
                        "default_label": option.label,
                        "sort_order": option.sort_order,
                    }
                )
                continue
            option_differences = _diff_fields(
                {
                    "default_label": option.label,
                    "sort_order": option.sort_order,
                    "is_active": True,
                },
                current,
            )
            if option_differences:
                conflicts.append(
                    {
                        "entity": "attribute_option",
                        "key": f"{definition.definition_code}.{option.value}",
                        "differences": option_differences,
                    }
                )
            else:
                would_skip["options"].append(
                    {
                        "definition_code": definition.definition_code,
                        "option_code": option.value,
                    }
                )
        for option_code in sorted(set(options_by_code) - expected_option_codes):
            conflicts.append(
                {
                    "entity": "attribute_option",
                    "key": f"{definition.definition_code}.{option_code}",
                    "differences": {
                        "option_code": {
                            "manifest": None,
                            "existing": option_code,
                        }
                    },
                }
            )

    # --- Attribute templates ----------------------------------------------
    existing_seeded_category_ids = [
        category_ids[item.category_code]
        for item in spec.categories
        if item.category_code in category_ids
    ]
    existing_template_rows = _existing_template_rows(
        connection,
        existing_seeded_category_ids,
    )
    rows_by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in existing_template_rows:
        rows_by_category[row["category_id"]].append(row)

    for template in spec.templates:
        category = categories_by_code[template.category_code]
        category_id = category_ids.get(template.category_code)
        if category_id is None:
            # New category cannot have existing template rows.
            for attr in template.attributes:
                if attr.definition_code in definition_conflict_codes:
                    continue
                would_insert["templates"].append(
                    {
                        "category_code": template.category_code,
                        "template_version": template.template_version,
                        "attribute_code": attr.attribute_code,
                        "definition_code": attr.definition_code,
                        "is_required": attr.required,
                        "sort_order": attr.sort_order,
                        "default_unit_code": attr.unit,
                    }
                )
            continue

        rows = rows_by_category.get(category_id, [])
        foreign_versions = sorted(
            {row["template_version"] for row in rows if row["template_version"] != template.template_version}
        )
        if foreign_versions:
            conflicts.append(
                {
                    "entity": "attribute_template",
                    "key": template.category_code,
                    "differences": {
                        "template_version": {
                            "manifest": template.template_version,
                            "existing": foreign_versions,
                        }
                    },
                }
            )
        rows_v1 = [
            row for row in rows if row["template_version"] == template.template_version
        ]
        rows_by_definition = {row["definition_code"]: row for row in rows_v1}
        expected_definitions = {attr.definition_code for attr in template.attributes}
        for attr in template.attributes:
            if attr.definition_code in definition_conflict_codes:
                continue
            current = rows_by_definition.get(attr.definition_code)
            if current is None:
                would_insert["templates"].append(
                    {
                        "category_code": template.category_code,
                        "template_version": template.template_version,
                        "attribute_code": attr.attribute_code,
                        "definition_code": attr.definition_code,
                        "is_required": attr.required,
                        "sort_order": attr.sort_order,
                        "default_unit_code": attr.unit,
                    }
                )
                continue
            differences = _diff_fields(
                {
                    "is_required": attr.required,
                    "is_searchable": False,
                    "is_filterable": False,
                    "sort_order": attr.sort_order,
                    "validation_config": {},
                    "default_unit_code": attr.unit,
                    "is_variant_level": False,
                    "valid_from": None,
                    "valid_to": None,
                },
                current,
            )
            if differences:
                conflicts.append(
                    {
                        "entity": "attribute_template",
                        "key": f"{template.category_code}:{attr.definition_code}",
                        "differences": differences,
                    }
                )
            else:
                would_skip["templates"].append(
                    {
                        "category_code": template.category_code,
                        "template_version": template.template_version,
                        "definition_code": attr.definition_code,
                    }
                )
        for definition_code in sorted(set(rows_by_definition) - expected_definitions):
            conflicts.append(
                {
                    "entity": "attribute_template",
                    "key": f"{template.category_code}:{definition_code}",
                    "differences": {
                        "definition_code": {
                            "manifest": None,
                            "existing": definition_code,
                        }
                    },
                }
            )

    # Summary counts.
    template_total = sum(len(template.attributes) for template in spec.templates)
    summary = {
        "categories": {
            "manifest": len(spec.categories),
            "insert": len(would_insert["categories"]),
            "skip": len(would_skip["categories"]),
            "conflict": sum(1 for item in conflicts if item["entity"] == "category"),
        },
        "attribute_definitions": {
            "manifest": len(spec.definitions),
            "insert": len(would_insert["definitions"]),
            "skip": len(would_skip["definitions"]),
            "conflict": sum(
                1 for item in conflicts if item["entity"] == "attribute_definition"
            ),
        },
        "attribute_options": {
            "manifest": spec.option_count,
            "insert": len(would_insert["options"]),
            "skip": len(would_skip["options"]),
            "conflict": sum(1 for item in conflicts if item["entity"] == "attribute_option"),
        },
        "attribute_templates": {
            "manifest": template_total,
            "insert": len(would_insert["templates"]),
            "skip": len(would_skip["templates"]),
            "conflict": sum(
                1 for item in conflicts if item["entity"] == "attribute_template"
            ),
        },
    }

    report: dict[str, Any] = {
        "scheme_code": spec.scheme_code,
        "scheme_version": spec.scheme_version,
        "taxonomy_version": spec.taxonomy_version,
        "manifest_checksum": spec.checksum,
        "mode": "preview",
        "status": "preview",
        "has_conflicts": bool(conflicts),
        "manifest": {
            "categories": len(spec.categories),
            "attribute_templates": len(spec.templates),
            "attribute_definitions": len(spec.definitions),
            "attribute_options": spec.option_count,
            "template_attributes": template_total,
        },
        "summary": summary,
        "would_insert": would_insert,
        "would_skip": would_skip,
        "conflicts": conflicts,
        "inserted": {
            "categories": 0,
            "definitions": 0,
            "options": 0,
            "templates": 0,
        },
    }

    return report


def _execute_apply_inserts(
    connection: Connection,
    spec: ManifestSpec,
    report: dict[str, Any],
) -> dict[str, Any]:
    """Insert rows for a conflict-free plan. Caller holds the advisory lock."""
    existing_categories = _existing_categories(connection, spec)
    existing_definitions = _existing_definitions(
        connection, [item.definition_code for item in spec.definitions]
    )
    category_ids: dict[str, str] = {
        code: row["category_id"] for code, row in existing_categories.items()
    }
    definition_ids: dict[str, str] = {
        code: row["definition_id"] for code, row in existing_definitions.items()
    }
    inserted = {"categories": 0, "definitions": 0, "options": 0, "templates": 0}

    for category in sorted(
        spec.categories, key=lambda item: (item.depth, item.sort_order, item.category_code)
    ):
        if category.category_code in category_ids:
            continue
        parent_id = None
        if category.parent_code is not None:
            parent_id = category_ids.get(category.parent_code)
            if parent_id is None:
                raise ManifestError(f"parent {category.parent_code} not resolved for insert")
        new_id = connection.execute(
            text(
                """
                INSERT INTO gnb_product_category
                    (scheme_code, scheme_version, category_code, category_name,
                     parent_id, description, is_active, sort_order)
                VALUES
                    (:scheme_code, :scheme_version, :category_code, :category_name,
                     CAST(:parent_id AS uuid), :description, :is_active, :sort_order)
                RETURNING id::text
                """
            ),
            {
                "scheme_code": spec.scheme_code,
                "scheme_version": spec.scheme_version,
                "category_code": category.category_code,
                "category_name": category.category_name,
                "parent_id": parent_id,
                "description": category.description,
                "is_active": category.is_active,
                "sort_order": category.sort_order,
            },
        ).scalar_one()
        category_ids[category.category_code] = new_id
        inserted["categories"] += 1

    existing_options = _existing_options(connection, list(definition_ids.values()))
    for definition in spec.definitions:
        definition_id = definition_ids.get(definition.definition_code)
        if definition_id is None:
            definition_id = connection.execute(
                text(
                    """
                    INSERT INTO product_attribute_definition
                        (attribute_code, data_type, default_label, description,
                         unit_dimension, is_active)
                    VALUES
                        (:attribute_code, :data_type, :default_label, :description,
                         NULL, TRUE)
                    RETURNING id::text
                    """
                ),
                {
                    "attribute_code": definition.definition_code,
                    "data_type": definition.data_type,
                    "default_label": definition.label,
                    "description": definition.description,
                },
            ).scalar_one()
            definition_ids[definition.definition_code] = definition_id
            existing_options[definition_id] = {}
            inserted["definitions"] += 1
        options_present = existing_options.get(definition_id, {})
        for option in definition.options:
            if option.value in options_present:
                continue
            connection.execute(
                text(
                    """
                    INSERT INTO product_attribute_option
                        (attribute_definition_id, option_code, default_label,
                         sort_order, is_active)
                    VALUES
                        (CAST(:definition_id AS uuid), :option_code, :default_label,
                         :sort_order, TRUE)
                    """
                ),
                {
                    "definition_id": definition_id,
                    "option_code": option.value,
                    "default_label": option.label,
                    "sort_order": option.sort_order,
                },
            )
            inserted["options"] += 1

    for template in spec.templates:
        category_id = category_ids[template.category_code]
        for attr in template.attributes:
            definition_id = definition_ids[attr.definition_code]
            present = connection.execute(
                text(
                    """
                    SELECT 1
                    FROM product_category_attribute
                    WHERE category_id = CAST(:category_id AS uuid)
                      AND attribute_definition_id = CAST(:definition_id AS uuid)
                      AND template_version = :template_version
                    """
                ),
                {
                    "category_id": category_id,
                    "definition_id": definition_id,
                    "template_version": template.template_version,
                },
            ).scalar_one_or_none()
            if present is not None:
                continue
            connection.execute(
                text(
                    """
                    INSERT INTO product_category_attribute
                        (category_id, attribute_definition_id, template_version,
                         is_required, is_searchable, is_filterable, sort_order,
                         validation_config, default_unit_code, is_variant_level)
                    VALUES
                        (CAST(:category_id AS uuid), CAST(:definition_id AS uuid),
                         :template_version, :is_required, FALSE, FALSE, :sort_order,
                         CAST(:validation_config AS jsonb), :default_unit_code, FALSE)
                    """
                ),
                {
                    "category_id": category_id,
                    "definition_id": definition_id,
                    "template_version": template.template_version,
                    "is_required": attr.required,
                    "sort_order": attr.sort_order,
                    "validation_config": "{}",
                    "default_unit_code": attr.unit,
                },
            )
            inserted["templates"] += 1
    report["inserted"] = inserted
    return report


def run_seed(
    engine: Engine,
    *,
    apply: bool = False,
    manifest: Mapping[str, Any] | None = None,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    """Preview (default) or apply the bounded NOMI v1 taxonomy seed.

    ``apply=False`` opens a read connection and writes nothing.
    ``apply=True`` runs in one transaction; any conflict aborts with
    SeedConflictError and leaves the database unchanged.
    """
    if manifest is None:
        manifest = load_manifest(manifest_path)
    else:
        manifest = copy.deepcopy(dict(manifest))
    spec = verify_manifest(manifest)

    if not apply:
        with engine.connect() as connection:
            return _build_plan(connection, spec)

    with engine.begin() as connection:
        connection.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": ADVISORY_LOCK_KEY},
        )
        report = _build_plan(connection, spec)
        if report["conflicts"]:
            report["mode"] = "apply"
            report["status"] = "aborted"
            raise SeedConflictError(report)
        report = _execute_apply_inserts(connection, spec, report)
        report["mode"] = "apply"
        report["status"] = "applied"
        return report
