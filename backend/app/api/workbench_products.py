from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/products", tags=["factory-workbench-products"])


class FactoryProductRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    factory_id: UUID
    production_relation_type: Literal[
        "self_manufactured", "oem", "odm", "contract_manufactured",
        "authorized_production", "other"
    ]


class VariantSpecificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attribute_name: str = Field(min_length=1, max_length=160)
    attribute_value: str = Field(min_length=1)
    unit_code: str | None = Field(default=None, max_length=48)
    sort_order: int = 0

    @field_validator("attribute_name", "attribute_value")
    @classmethod
    def reject_blank_specification(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Specification values cannot be blank")
        return normalized


class ProductVariantInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_code: str | None = Field(default=None, max_length=160)
    variant_name: str | None = Field(default=None, max_length=240)
    specifications: list[VariantSpecificationInput] = Field(default_factory=list)


class ProductModelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_code: str | None = Field(default=None, max_length=160)
    model_name: str | None = Field(default=None, max_length=240)
    variants: list[ProductVariantInput] = Field(default_factory=list)


class ProductMoqInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_index: int | None = Field(default=None, ge=0)
    variant_index: int | None = Field(default=None, ge=0)
    minimum_quantity: Decimal = Field(gt=0)
    unit_code: str = Field(min_length=1, max_length=48)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def variant_requires_model(self):
        if self.variant_index is not None and self.model_index is None:
            raise ValueError("variant_index requires model_index")
        return self


class ProductPriceTierInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_index: int | None = Field(default=None, ge=0)
    variant_index: int | None = Field(default=None, ge=0)
    minimum_quantity: Decimal = Field(gt=0)
    maximum_quantity: Decimal | None = Field(default=None, gt=0)
    currency_code: str = Field(min_length=3, max_length=3)
    price_amount: Decimal = Field(gt=0)
    price_unit_code: str = Field(min_length=1, max_length=48)
    visibility_scope: Literal["private", "platform", "selected_partners"] = "private"
    valid_from: date | None = None
    valid_until: date | None = None

    @field_validator("currency_code")
    @classmethod
    def normalize_currency_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("Currency code must be a three-letter ISO code")
        return normalized

    @model_validator(mode="after")
    def validate_tier(self):
        if self.variant_index is not None and self.model_index is None:
            raise ValueError("variant_index requires model_index")
        if self.maximum_quantity is not None and self.maximum_quantity < self.minimum_quantity:
            raise ValueError("maximum_quantity cannot be less than minimum_quantity")
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("valid_until cannot be earlier than valid_from")
        return self


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    product_name: str = Field(min_length=1, max_length=300)
    category_name: str | None = Field(default=None, max_length=160)
    description: str | None = None
    material: str | None = Field(default=None, max_length=240)
    brand_name: str | None = Field(default=None, max_length=240)
    factory_relations: list[FactoryProductRelation] = Field(min_length=1)
    models: list[ProductModelInput] = Field(default_factory=list)
    moqs: list[ProductMoqInput] = Field(default_factory=list)
    price_tiers: list[ProductPriceTierInput] = Field(default_factory=list)

    @field_validator("product_name")
    @classmethod
    def normalize_product_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Product name cannot be blank")
        return normalized


class ProductUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    product_name: str = Field(min_length=1, max_length=300)
    category_name: str | None = Field(default=None, max_length=160)
    description: str | None = None
    material: str | None = Field(default=None, max_length=240)
    brand_name: str | None = Field(default=None, max_length=240)


async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    result = await session.execute(
        text(
            """
            SELECT membership_role
            FROM enterprise_membership
            WHERE user_account_id = CAST(:account_id AS uuid)
              AND enterprise_id = :enterprise_id
              AND membership_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    role = result.scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=403, detail="Active enterprise membership required")
    return role


async def _require_writer(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> None:
    role = await _membership_role(session, account_id, enterprise_id)
    if role not in {"owner", "admin", "editor"}:
        raise HTTPException(status_code=403, detail="Enterprise editor membership required")


async def _ensure_product(
    session: AsyncSession,
    enterprise_id: UUID,
    product_id: UUID,
) -> None:
    result = await session.execute(
        text("SELECT 1 FROM product WHERE id = :product_id AND enterprise_id = :enterprise_id"),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Product not found for this enterprise")


async def _get_or_create_category(
    session: AsyncSession,
    enterprise_id: UUID,
    category_name: str | None,
) -> UUID | None:
    if not category_name or not category_name.strip():
        return None
    normalized = category_name.strip()
    inserted = await session.execute(
        text(
            """
            INSERT INTO enterprise_product_category (enterprise_id, category_name)
            VALUES (:enterprise_id, :category_name)
            ON CONFLICT (enterprise_id, (lower(category_name))) DO NOTHING
            RETURNING id
            """
        ),
        {"enterprise_id": enterprise_id, "category_name": normalized},
    )
    category_id = inserted.scalar_one_or_none()
    if category_id is not None:
        return category_id
    existing = await session.execute(
        text(
            """
            SELECT id
            FROM enterprise_product_category
            WHERE enterprise_id = :enterprise_id
              AND lower(category_name) = lower(:category_name)
            """
        ),
        {"enterprise_id": enterprise_id, "category_name": normalized},
    )
    return existing.scalar_one()


@router.get("")
async def list_products(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT
                p.id::text AS product_id,
                p.product_name,
                p.description,
                p.material,
                p.brand_name,
                p.created_at,
                p.updated_at,
                category.category_name,
                COALESCE(factories.items, '[]'::jsonb) AS factories,
                (SELECT count(*) FROM product_model pm WHERE pm.product_id = p.id) AS model_count,
                (SELECT count(*) FROM product_image pi WHERE pi.product_id = p.id) AS image_count,
                (SELECT count(*) FROM product_moq moq WHERE moq.product_id = p.id) AS moq_count,
                (SELECT count(*) FROM product_price_tier tier WHERE tier.product_id = p.id) AS price_tier_count
            FROM product p
            LEFT JOIN LATERAL (
                SELECT epc.category_name
                FROM product_enterprise_category pec
                JOIN enterprise_product_category epc
                  ON epc.id = pec.category_id AND epc.enterprise_id = pec.enterprise_id
                WHERE pec.product_id = p.id AND pec.enterprise_id = p.enterprise_id
                ORDER BY epc.sort_order, epc.category_name
                LIMIT 1
            ) category ON TRUE
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'factory_id', fp.id::text,
                        'factory_name', fp.profile_name,
                        'production_relation_type', pfr.production_relation_type
                    ) ORDER BY fp.profile_name
                ) AS items
                FROM product_factory_relation pfr
                JOIN factory_profile fp ON fp.id = pfr.factory_profile_id
                WHERE pfr.product_id = p.id AND pfr.relation_status = 'active'
            ) factories ON TRUE
            WHERE p.enterprise_id = :enterprise_id
            ORDER BY p.updated_at DESC, p.product_name
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    factory_ids = [item.factory_id for item in payload.factory_relations]
    if len(set(factory_ids)) != len(factory_ids):
        raise HTTPException(status_code=422, detail="Duplicate factory relations are not allowed")
    valid_factories = await session.execute(
        text(
            """
            SELECT DISTINCT ON (efr.factory_profile_id)
                   efr.factory_profile_id,
                   efr.id AS enterprise_factory_relation_id,
                   efr.relation_type
            FROM enterprise_factory_relation efr
            WHERE efr.enterprise_id = :enterprise_id
              AND efr.factory_profile_id = ANY(:factory_ids)
              AND efr.relation_status = 'active'
            ORDER BY efr.factory_profile_id, efr.created_at, efr.id
            """
        ),
        {"enterprise_id": payload.enterprise_id, "factory_ids": factory_ids},
    )
    factory_relations = {
        row["factory_profile_id"]: (
            row["relation_type"],
            row["enterprise_factory_relation_id"],
        )
        for row in valid_factories.mappings().all()
    }
    if len(factory_relations) != len(factory_ids):
        raise HTTPException(status_code=422, detail="Every producing factory must belong to this enterprise")
    for relation in payload.factory_relations:
        if (
            relation.production_relation_type == "self_manufactured"
            and factory_relations[relation.factory_id][0] in {"partner", "other"}
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "A partner or other factory relation cannot be declared as "
                    "self_manufactured; choose the actual production relation"
                ),
            )

    await session.commit()
    async with session.begin():
        product_result = await session.execute(
            text(
                """
                INSERT INTO product
                    (enterprise_id, product_name, description, material, brand_name)
                VALUES
                    (:enterprise_id, :product_name, :description, :material, :brand_name)
                RETURNING id::text AS product_id
                """
            ),
            {
                "enterprise_id": payload.enterprise_id,
                "product_name": payload.product_name,
                "description": payload.description,
                "material": payload.material,
                "brand_name": payload.brand_name,
            },
        )
        product_id = product_result.scalar_one()
        category_id = await _get_or_create_category(
            session, payload.enterprise_id, payload.category_name
        )
        if category_id is not None:
            await session.execute(
                text(
                    """
                    INSERT INTO product_enterprise_category
                        (product_id, enterprise_id, category_id)
                    VALUES
                        (CAST(:product_id AS uuid), :enterprise_id, :category_id)
                    """
                ),
                {
                    "product_id": product_id,
                    "enterprise_id": payload.enterprise_id,
                    "category_id": category_id,
                },
            )

        for relation in payload.factory_relations:
            await session.execute(
                text(
                    """
                    INSERT INTO product_factory_relation
                        (product_id, factory_profile_id, production_relation_type,
                         enterprise_id, enterprise_factory_relation_id)
                    VALUES
                        (CAST(:product_id AS uuid), :factory_id, :relation_type,
                         :enterprise_id, :enterprise_factory_relation_id)
                    """
                ),
                {
                    "product_id": product_id,
                    "factory_id": relation.factory_id,
                    "relation_type": relation.production_relation_type,
                    "enterprise_id": payload.enterprise_id,
                    "enterprise_factory_relation_id": factory_relations[relation.factory_id][1],
                },
            )

        model_ids: list[str] = []
        variant_ids: dict[tuple[int, int], str] = {}
        for model_index, model in enumerate(payload.models):
            model_result = await session.execute(
                text(
                    """
                    INSERT INTO product_model (product_id, model_code, model_name)
                    VALUES (CAST(:product_id AS uuid), :model_code, :model_name)
                    RETURNING id::text AS id
                    """
                ),
                {
                    "product_id": product_id,
                    "model_code": model.model_code,
                    "model_name": model.model_name,
                },
            )
            model_id = model_result.scalar_one()
            model_ids.append(model_id)
            for variant_index, variant in enumerate(model.variants):
                variant_result = await session.execute(
                    text(
                        """
                        INSERT INTO product_variant
                            (product_id, model_id, variant_code, variant_name)
                        VALUES
                            (CAST(:product_id AS uuid), CAST(:model_id AS uuid),
                             :variant_code, :variant_name)
                        RETURNING id::text AS id
                        """
                    ),
                    {
                        "product_id": product_id,
                        "model_id": model_id,
                        "variant_code": variant.variant_code,
                        "variant_name": variant.variant_name,
                    },
                )
                variant_id = variant_result.scalar_one()
                variant_ids[(model_index, variant_index)] = variant_id
                for spec in variant.specifications:
                    await session.execute(
                        text(
                            """
                            INSERT INTO product_variant_specification
                                (variant_id, attribute_name, attribute_value, unit_code, sort_order)
                            VALUES
                                (CAST(:variant_id AS uuid), :attribute_name, :attribute_value,
                                 :unit_code, :sort_order)
                            """
                        ),
                        {
                            "variant_id": variant_id,
                            "attribute_name": spec.attribute_name,
                            "attribute_value": spec.attribute_value,
                            "unit_code": spec.unit_code,
                            "sort_order": spec.sort_order,
                        },
                    )

        for moq in payload.moqs:
            model_id = None
            variant_id = None
            if moq.model_index is not None:
                if moq.model_index >= len(model_ids):
                    raise HTTPException(status_code=422, detail="MOQ model_index is out of range")
                model_id = model_ids[moq.model_index]
            if moq.variant_index is not None:
                variant_id = variant_ids.get((moq.model_index, moq.variant_index))
                if variant_id is None:
                    raise HTTPException(status_code=422, detail="MOQ variant_index is out of range")
            await session.execute(
                text(
                    """
                    INSERT INTO product_moq
                        (product_id, model_id, variant_id, minimum_quantity, unit_code, note)
                    VALUES
                        (CAST(:product_id AS uuid), CAST(:model_id AS uuid),
                         CAST(:variant_id AS uuid), :minimum_quantity, :unit_code, :note)
                    """
                ),
                {
                    "product_id": product_id,
                    "model_id": model_id,
                    "variant_id": variant_id,
                    "minimum_quantity": moq.minimum_quantity,
                    "unit_code": moq.unit_code,
                    "note": moq.note,
                },
            )

        for tier in payload.price_tiers:
            model_id = None
            variant_id = None
            if tier.model_index is not None:
                if tier.model_index >= len(model_ids):
                    raise HTTPException(status_code=422, detail="Price tier model_index is out of range")
                model_id = model_ids[tier.model_index]
            if tier.variant_index is not None:
                variant_id = variant_ids.get((tier.model_index, tier.variant_index))
                if variant_id is None:
                    raise HTTPException(status_code=422, detail="Price tier variant_index is out of range")
            await session.execute(
                text(
                    """
                    INSERT INTO product_price_tier
                        (product_id, model_id, variant_id, minimum_quantity, maximum_quantity,
                         currency_code, price_amount, price_unit_code, visibility_scope,
                         valid_from, valid_until)
                    VALUES
                        (CAST(:product_id AS uuid), CAST(:model_id AS uuid),
                         CAST(:variant_id AS uuid), :minimum_quantity, :maximum_quantity,
                         :currency_code, :price_amount, :price_unit_code, :visibility_scope,
                         :valid_from, :valid_until)
                    """
                ),
                {
                    "product_id": product_id,
                    "model_id": model_id,
                    "variant_id": variant_id,
                    "minimum_quantity": tier.minimum_quantity,
                    "maximum_quantity": tier.maximum_quantity,
                    "currency_code": tier.currency_code,
                    "price_amount": tier.price_amount,
                    "price_unit_code": tier.price_unit_code,
                    "visibility_scope": tier.visibility_scope,
                    "valid_from": tier.valid_from,
                    "valid_until": tier.valid_until,
                },
            )
    return {"product_id": product_id}


@router.get("/{product_id}")
async def get_product(
    product_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    product_result = await session.execute(
        text(
            """
            SELECT p.id::text AS product_id, p.product_name, p.description, p.material,
                   p.brand_name, p.created_at, p.updated_at, p.configuration_version
            FROM product p
            WHERE p.id = :product_id AND p.enterprise_id = :enterprise_id
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    product = product_result.mappings().one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    data = dict(product)

    category_result = await session.execute(
        text(
            """
            SELECT epc.id::text AS category_id, epc.category_name
            FROM product_enterprise_category pec
            JOIN enterprise_product_category epc
              ON epc.id = pec.category_id AND epc.enterprise_id = pec.enterprise_id
            WHERE pec.product_id = :product_id AND pec.enterprise_id = :enterprise_id
            ORDER BY epc.sort_order, epc.category_name
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    data["categories"] = [dict(row) for row in category_result.mappings().all()]

    platform_category_result = await session.execute(
        text(
            """
            SELECT category.id::text AS category_id,
                   category.scheme_code,
                   category.scheme_version,
                   category.category_code,
                   category.category_name,
                   link.is_primary,
                   link.confirmed_by_enterprise,
                   link.confirmed_at
            FROM product_gnb_category link
            JOIN gnb_product_category category ON category.id = link.category_id
            WHERE link.product_id = :product_id
              AND category.scheme_code = :scheme_code
              AND category.scheme_version = :scheme_version
            ORDER BY link.is_primary DESC, category.category_code
            """
        ),
        {
            "product_id": product_id,
            "scheme_code": "NOMI",
            "scheme_version": "v1",
        },
    )
    platform_categories = [dict(row) for row in platform_category_result.mappings().all()]
    primary_platform_category = next(
        (row for row in platform_categories if row["is_primary"]), None
    )
    data["primary_platform_category"] = primary_platform_category
    if primary_platform_category is not None:
        data["classification_status"] = "platform_classified"
    elif data["categories"]:
        data["classification_status"] = "enterprise_only"
    else:
        data["classification_status"] = "unclassified"

    factory_result = await session.execute(
        text(
            """
            SELECT fp.id::text AS factory_id, fp.profile_name AS factory_name,
                   pfr.production_relation_type, pfr.relation_status
            FROM product_factory_relation pfr
            JOIN factory_profile fp ON fp.id = pfr.factory_profile_id
            WHERE pfr.product_id = :product_id
            ORDER BY fp.profile_name
            """
        ),
        {"product_id": product_id},
    )
    data["factories"] = [dict(row) for row in factory_result.mappings().all()]

    model_result = await session.execute(
        text(
            """
            SELECT id::text AS model_id, model_code, model_name, sort_order
            FROM product_model
            WHERE product_id = :product_id
            ORDER BY sort_order, model_code, model_name
            """
        ),
        {"product_id": product_id},
    )
    models = [dict(row) for row in model_result.mappings().all()]
    for model in models:
        variant_result = await session.execute(
            text(
                """
                SELECT id::text AS variant_id, variant_code, variant_name, sort_order
                FROM product_variant
                WHERE model_id = CAST(:model_id AS uuid)
                ORDER BY sort_order, variant_code, variant_name
                """
            ),
            {"model_id": model["model_id"]},
        )
        variants = [dict(row) for row in variant_result.mappings().all()]
        for variant in variants:
            specs = await session.execute(
                text(
                    """
                    SELECT attribute_name, attribute_value, unit_code, sort_order
                    FROM product_variant_specification
                    WHERE variant_id = CAST(:variant_id AS uuid)
                    ORDER BY sort_order, attribute_name
                    """
                ),
                {"variant_id": variant["variant_id"]},
            )
            variant["specifications"] = [dict(row) for row in specs.mappings().all()]
        model["variants"] = variants
    data["models"] = models

    moqs = await session.execute(
        text(
            """
            SELECT id::text AS moq_id, model_id::text AS model_id,
                   variant_id::text AS variant_id, minimum_quantity, unit_code, note
            FROM product_moq
            WHERE product_id = :product_id
            ORDER BY model_id NULLS FIRST, variant_id NULLS FIRST
            """
        ),
        {"product_id": product_id},
    )
    data["moqs"] = [dict(row) for row in moqs.mappings().all()]

    tiers = await session.execute(
        text(
            """
            SELECT id::text AS price_tier_id, model_id::text AS model_id,
                   variant_id::text AS variant_id, minimum_quantity, maximum_quantity,
                   currency_code, price_amount, price_unit_code, visibility_scope,
                   valid_from, valid_until
            FROM product_price_tier
            WHERE product_id = :product_id
            ORDER BY model_id NULLS FIRST, variant_id NULLS FIRST, minimum_quantity
            """
        ),
        {"product_id": product_id},
    )
    data["price_tiers"] = [dict(row) for row in tiers.mappings().all()]

    images = await session.execute(
        text(
            """
            SELECT pi.id::text AS image_id, pi.model_id::text AS model_id,
                   pi.variant_id::text AS variant_id,
                   pi.file_asset_id::text AS file_asset_id,
                   pi.file_asset_version_id::text AS file_asset_version_id,
                   pi.original_filename, pi.mime_type,
                   pi.size_bytes, pi.checksum_sha256, pi.caption,
                   pi.sort_order, pi.is_primary
            FROM product_image pi
            JOIN file_asset fa ON fa.id = pi.file_asset_id
            JOIN file_asset_version fav
              ON fav.id = pi.file_asset_version_id
             AND fav.file_asset_id = pi.file_asset_id
            WHERE pi.product_id = :product_id
              AND pi.enterprise_id = :enterprise_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
              AND EXISTS (
                  SELECT 1
                  FROM supplier_application_attachment a
                  JOIN supplier_application sa ON sa.id = a.application_id
                  WHERE a.file_asset_id = fa.id
                    AND a.file_asset_version_id = fav.id
                    AND sa.enterprise_id = :enterprise_id
                    AND a.attachment_status = 'available'
                    AND a.scan_status = 'clean'
                    AND a.deleted_at IS NULL
              )
            ORDER BY pi.sort_order, pi.created_at
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    data["images"] = [dict(row) for row in images.mappings().all()]
    return data


@router.put("/{product_id}")
async def update_product(
    product_id: UUID,
    payload: ProductUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _ensure_product(session, payload.enterprise_id, product_id)
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                UPDATE product
                SET product_name = :product_name,
                    description = :description,
                    material = :material,
                    brand_name = :brand_name,
                    updated_at = now(),
                    configuration_version = configuration_version + 1
                WHERE id = :product_id AND enterprise_id = :enterprise_id
                RETURNING id::text AS product_id, product_name, description, material,
                          brand_name, configuration_version
                """
            ),
            {
                "product_id": product_id,
                "enterprise_id": payload.enterprise_id,
                "product_name": payload.product_name.strip(),
                "description": payload.description,
                "material": payload.material,
                "brand_name": payload.brand_name,
            },
        )
        updated = dict(result.mappings().one())
        await session.execute(
            text(
                """
                DELETE FROM product_enterprise_category
                WHERE product_id = :product_id AND enterprise_id = :enterprise_id
                """
            ),
            {"product_id": product_id, "enterprise_id": payload.enterprise_id},
        )
        category_id = await _get_or_create_category(
            session, payload.enterprise_id, payload.category_name
        )
        if category_id is not None:
            await session.execute(
                text(
                    """
                    INSERT INTO product_enterprise_category
                        (product_id, enterprise_id, category_id)
                    VALUES (:product_id, :enterprise_id, :category_id)
                    """
                ),
                {
                    "product_id": product_id,
                    "enterprise_id": payload.enterprise_id,
                    "category_id": category_id,
                },
            )
    return updated
