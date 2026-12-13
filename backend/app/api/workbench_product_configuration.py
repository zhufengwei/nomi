import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench_products import (
    FactoryProductRelation,
    VariantSpecificationInput,
    _require_writer,
)
from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/products", tags=["factory-workbench-product-configuration"])


class ProductVariantConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: UUID | None = None
    variant_code: str | None = Field(default=None, max_length=160)
    variant_name: str | None = Field(default=None, max_length=240)
    specifications: list[VariantSpecificationInput] = Field(default_factory=list)


class ProductModelConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: UUID | None = None
    model_code: str | None = Field(default=None, max_length=160)
    model_name: str | None = Field(default=None, max_length=240)
    variants: list[ProductVariantConfiguration] = Field(default_factory=list)


class ProductStructureUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_configuration_version: int = Field(ge=1)
    factory_relations: list[FactoryProductRelation] = Field(min_length=1)
    models: list[ProductModelConfiguration] = Field(default_factory=list)

    @model_validator(mode="after")
    def reject_duplicate_ids(self):
        factory_ids = [item.factory_id for item in self.factory_relations]
        model_ids = [item.model_id for item in self.models if item.model_id is not None]
        variant_ids = [
            variant.variant_id
            for model in self.models
            for variant in model.variants
            if variant.variant_id is not None
        ]
        if len(factory_ids) != len(set(factory_ids)):
            raise ValueError("Duplicate factory relations are not allowed")
        if len(model_ids) != len(set(model_ids)):
            raise ValueError("Duplicate model IDs are not allowed")
        if len(variant_ids) != len(set(variant_ids)):
            raise ValueError("Duplicate variant IDs are not allowed")
        model_codes = [
            item.model_code.strip().lower()
            for item in self.models
            if item.model_code and item.model_code.strip()
        ]
        if len(model_codes) != len(set(model_codes)):
            raise ValueError("Duplicate model codes are not allowed")
        for model in self.models:
            variant_codes = [
                item.variant_code.strip().lower()
                for item in model.variants
                if item.variant_code and item.variant_code.strip()
            ]
            if len(variant_codes) != len(set(variant_codes)):
                raise ValueError("Duplicate variant codes are not allowed within a model")
        return self


class ProductMoqConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    moq_id: UUID | None = None
    model_id: UUID | None = None
    variant_id: UUID | None = None
    minimum_quantity: Decimal = Field(gt=0, max_digits=20, decimal_places=6)
    unit_code: str = Field(min_length=1, max_length=48)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("unit_code")
    @classmethod
    def normalize_unit_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("unit_code cannot be blank")
        return normalized

    @model_validator(mode="after")
    def validate_variant_parent(self):
        if self.variant_id is not None and self.model_id is None:
            raise ValueError("variant_id requires model_id")
        return self


class ProductPriceTierConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_tier_id: UUID | None = None
    model_id: UUID | None = None
    variant_id: UUID | None = None
    minimum_quantity: Decimal = Field(gt=0, max_digits=20, decimal_places=6)
    maximum_quantity: Decimal | None = Field(default=None, gt=0, max_digits=20, decimal_places=6)
    currency_code: str = Field(min_length=3, max_length=3)
    price_amount: Decimal = Field(gt=0, max_digits=20, decimal_places=6)
    price_unit_code: str = Field(min_length=1, max_length=48)
    visibility_scope: Literal["private", "platform", "selected_partners"] = "private"
    valid_from: date | None = None
    valid_until: date | None = None

    @field_validator("currency_code")
    @classmethod
    def normalize_currency_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", normalized):
            raise ValueError("currency_code must be a three-letter ISO code")
        return normalized

    @field_validator("price_unit_code")
    @classmethod
    def normalize_price_unit_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("price_unit_code cannot be blank")
        return normalized

    @model_validator(mode="after")
    def validate_tier(self):
        if self.variant_id is not None and self.model_id is None:
            raise ValueError("variant_id requires model_id")
        if self.maximum_quantity is not None and self.maximum_quantity < self.minimum_quantity:
            raise ValueError("maximum_quantity cannot be less than minimum_quantity")
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("valid_until cannot be earlier than valid_from")
        return self


class ProductCommercialTermsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_configuration_version: int = Field(ge=1)
    moqs: list[ProductMoqConfiguration] = Field(default_factory=list)
    price_tiers: list[ProductPriceTierConfiguration] = Field(default_factory=list)

    @model_validator(mode="after")
    def reject_duplicate_term_ids(self):
        moq_ids = [item.moq_id for item in self.moqs if item.moq_id is not None]
        tier_ids = [
            item.price_tier_id for item in self.price_tiers if item.price_tier_id is not None
        ]
        if len(moq_ids) != len(set(moq_ids)):
            raise ValueError("Duplicate MOQ IDs are not allowed")
        if len(tier_ids) != len(set(tier_ids)):
            raise ValueError("Duplicate price tier IDs are not allowed")
        return self


async def _claim_product_version(
    session: AsyncSession,
    product_id: UUID,
    enterprise_id: UUID,
    expected_configuration_version: int,
) -> dict[str, Any]:
    """Atomically claim one product configuration revision.

    The conditional UPDATE both locks the product row and increments the
    monotonic revision. Child-table writes share the same transaction, so a
    conflict or later failure rolls the revision back with the whole change.
    """
    result = await session.execute(
        text(
            """
            UPDATE product
            SET updated_at = now(),
                configuration_version = configuration_version + 1
            WHERE id = :product_id
              AND enterprise_id = :enterprise_id
              AND configuration_version = :expected_version
            RETURNING updated_at, configuration_version
            """
        ),
        {
            "product_id": product_id,
            "enterprise_id": enterprise_id,
            "expected_version": expected_configuration_version,
        },
    )
    row = result.mappings().one_or_none()
    if row is not None:
        return dict(row)

    current_result = await session.execute(
        text(
            """
            SELECT configuration_version
            FROM product
            WHERE id = :product_id AND enterprise_id = :enterprise_id
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    current_version = current_result.scalar_one_or_none()
    if current_version is None:
        raise HTTPException(status_code=404, detail="Product not found for this enterprise")
    raise HTTPException(
        status_code=409,
        detail={
            "code": "product_version_conflict",
            "message": "Product configuration changed; reload before saving",
            "current_configuration_version": current_version,
        },
    )


async def _assert_factory_relations(
    session: AsyncSession,
    enterprise_id: UUID,
    factory_ids: list[UUID],
) -> dict[UUID, tuple[str, UUID]]:
    result = await session.execute(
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
        {"enterprise_id": enterprise_id, "factory_ids": factory_ids},
    )
    relations = {
        row["factory_profile_id"]: (
            row["relation_type"],
            row["enterprise_factory_relation_id"],
        )
        for row in result.mappings().all()
    }
    if len(relations) != len(factory_ids):
        raise HTTPException(
            status_code=422,
            detail="Every producing factory must be an active relation of this enterprise",
        )
    return relations


async def _assert_model_variant(
    session: AsyncSession,
    product_id: UUID,
    model_id: UUID | None,
    variant_id: UUID | None,
) -> None:
    if model_id is None:
        if variant_id is not None:
            raise HTTPException(status_code=422, detail="variant_id requires model_id")
        return
    model = await session.execute(
        text("SELECT 1 FROM product_model WHERE id = :model_id AND product_id = :product_id"),
        {"model_id": model_id, "product_id": product_id},
    )
    if model.scalar_one_or_none() is None:
        raise HTTPException(status_code=422, detail="model_id does not belong to this product")
    if variant_id is not None:
        variant = await session.execute(
            text(
                """
                SELECT 1 FROM product_variant
                WHERE id = :variant_id AND model_id = :model_id AND product_id = :product_id
                """
            ),
            {"variant_id": variant_id, "model_id": model_id, "product_id": product_id},
        )
        if variant.scalar_one_or_none() is None:
            raise HTTPException(status_code=422, detail="variant_id does not belong to this model")


async def _variant_has_references(session: AsyncSession, variant_id: UUID) -> bool:
    result = await session.execute(
        text(
            """
            SELECT
                EXISTS (SELECT 1 FROM group_production WHERE variant_id = :variant_id)
                OR EXISTS (SELECT 1 FROM product_image WHERE variant_id = :variant_id)
                OR EXISTS (SELECT 1 FROM product_moq WHERE variant_id = :variant_id)
                OR EXISTS (SELECT 1 FROM product_price_tier WHERE variant_id = :variant_id)
            """
        ),
        {"variant_id": variant_id},
    )
    return bool(result.scalar_one())


async def _model_has_references(session: AsyncSession, model_id: UUID) -> bool:
    result = await session.execute(
        text(
            """
            SELECT
                EXISTS (SELECT 1 FROM group_production WHERE model_id = :model_id)
                OR EXISTS (SELECT 1 FROM product_image WHERE model_id = :model_id)
                OR EXISTS (SELECT 1 FROM product_moq WHERE model_id = :model_id)
                OR EXISTS (SELECT 1 FROM product_price_tier WHERE model_id = :model_id)
            """
        ),
        {"model_id": model_id},
    )
    return bool(result.scalar_one())


async def _delete_variant_if_unreferenced(
    session: AsyncSession,
    model_id: UUID,
    variant_id: UUID,
) -> None:
    if await _variant_has_references(session, variant_id):
        raise HTTPException(
            status_code=409,
            detail="A variant referenced by group production, images, MOQ or price tiers cannot be removed",
        )
    await session.execute(
        text("DELETE FROM product_variant_specification WHERE variant_id = :variant_id"),
        {"variant_id": variant_id},
    )
    await session.execute(
        text("DELETE FROM product_variant WHERE id = :variant_id AND model_id = :model_id"),
        {"variant_id": variant_id, "model_id": model_id},
    )


@router.put("/{product_id}/structure")
async def update_product_structure(
    product_id: UUID,
    payload: ProductStructureUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        claimed_version = await _claim_product_version(
            session,
            product_id,
            payload.enterprise_id,
            payload.expected_configuration_version,
        )
        factory_ids = [item.factory_id for item in payload.factory_relations]
        factory_relations = await _assert_factory_relations(
            session, payload.enterprise_id, factory_ids
        )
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

        existing_models_result = await session.execute(
            text("SELECT id FROM product_model WHERE product_id = :product_id"),
            {"product_id": product_id},
        )
        existing_model_ids = set(existing_models_result.scalars().all())
        submitted_model_ids = {
            item.model_id for item in payload.models if item.model_id is not None
        }
        if not submitted_model_ids.issubset(existing_model_ids):
            raise HTTPException(status_code=422, detail="A model ID does not belong to this product")

        updated_models: list[dict[str, Any]] = []
        for model in payload.models:
            if model.model_id is None:
                model_result = await session.execute(
                    text(
                        """
                        INSERT INTO product_model (product_id, model_code, model_name)
                        VALUES (:product_id, :model_code, :model_name)
                        RETURNING id, model_code, model_name
                        """
                    ),
                    {
                        "product_id": product_id,
                        "model_code": model.model_code,
                        "model_name": model.model_name,
                    },
                )
                model_row = model_result.mappings().one()
                model_id = model_row["id"]
                existing_variant_ids: set[UUID] = set()
            else:
                model_id = model.model_id
                await session.execute(
                    text(
                        """
                        UPDATE product_model
                        SET model_code = :model_code, model_name = :model_name, updated_at = now()
                        WHERE id = :model_id AND product_id = :product_id
                        """
                    ),
                    {
                        "model_id": model_id,
                        "product_id": product_id,
                        "model_code": model.model_code,
                        "model_name": model.model_name,
                    },
                )
                variants_result = await session.execute(
                    text("SELECT id FROM product_variant WHERE model_id = :model_id"),
                    {"model_id": model_id},
                )
                existing_variant_ids = set(variants_result.scalars().all())

            submitted_variant_ids = {
                item.variant_id for item in model.variants if item.variant_id is not None
            }
            if not submitted_variant_ids.issubset(existing_variant_ids):
                raise HTTPException(
                    status_code=422,
                    detail="A variant ID does not belong to the specified model",
                )

            updated_variants: list[dict[str, Any]] = []
            for variant in model.variants:
                if variant.variant_id is None:
                    variant_result = await session.execute(
                        text(
                            """
                            INSERT INTO product_variant
                                (product_id, model_id, variant_code, variant_name)
                            VALUES (:product_id, :model_id, :variant_code, :variant_name)
                            RETURNING id, variant_code, variant_name
                            """
                        ),
                        {
                            "product_id": product_id,
                            "model_id": model_id,
                            "variant_code": variant.variant_code,
                            "variant_name": variant.variant_name,
                        },
                    )
                    variant_row = variant_result.mappings().one()
                    variant_id = variant_row["id"]
                else:
                    variant_id = variant.variant_id
                    variant_row_result = await session.execute(
                        text(
                            """
                            UPDATE product_variant
                            SET variant_code = :variant_code, variant_name = :variant_name,
                                updated_at = now()
                            WHERE id = :variant_id AND model_id = :model_id
                            RETURNING id, variant_code, variant_name
                            """
                        ),
                        {
                            "variant_id": variant_id,
                            "model_id": model_id,
                            "variant_code": variant.variant_code,
                            "variant_name": variant.variant_name,
                        },
                    )
                    variant_row = variant_row_result.mappings().one()
                await session.execute(
                    text("DELETE FROM product_variant_specification WHERE variant_id = :variant_id"),
                    {"variant_id": variant_id},
                )
                for specification in variant.specifications:
                    await session.execute(
                        text(
                            """
                            INSERT INTO product_variant_specification
                                (variant_id, attribute_name, attribute_value, unit_code, sort_order)
                            VALUES
                                (:variant_id, :attribute_name, :attribute_value, :unit_code, :sort_order)
                            """
                        ),
                        {
                            "variant_id": variant_id,
                            "attribute_name": specification.attribute_name,
                            "attribute_value": specification.attribute_value,
                            "unit_code": specification.unit_code,
                            "sort_order": specification.sort_order,
                        },
                    )
                updated_variants.append(
                    {
                        "variant_id": str(variant_id),
                        "variant_code": variant_row["variant_code"],
                        "variant_name": variant_row["variant_name"],
                    }
                )

            for removed_variant_id in existing_variant_ids - submitted_variant_ids:
                await _delete_variant_if_unreferenced(session, model_id, removed_variant_id)

            updated_models.append(
                {
                    "model_id": str(model_id),
                    "model_code": model.model_code,
                    "model_name": model.model_name,
                    "variants": updated_variants,
                }
            )

        for removed_model_id in existing_model_ids - submitted_model_ids:
            if await _model_has_references(session, removed_model_id):
                raise HTTPException(
                    status_code=409,
                    detail="A model referenced by group production, images, MOQ or price tiers cannot be removed",
                )
            variants_result = await session.execute(
                text("SELECT id FROM product_variant WHERE model_id = :model_id"),
                {"model_id": removed_model_id},
            )
            for variant_id in variants_result.scalars().all():
                await _delete_variant_if_unreferenced(session, removed_model_id, variant_id)
            await session.execute(
                text("DELETE FROM product_model WHERE id = :model_id AND product_id = :product_id"),
                {"model_id": removed_model_id, "product_id": product_id},
            )

        await session.execute(
            text("DELETE FROM product_factory_relation WHERE product_id = :product_id"),
            {"product_id": product_id},
        )
        for relation in payload.factory_relations:
            await session.execute(
                text(
                    """
                    INSERT INTO product_factory_relation
                        (product_id, factory_profile_id, production_relation_type,
                         enterprise_id, enterprise_factory_relation_id)
                    VALUES
                        (:product_id, :factory_id, :relation_type,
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
        return {
            "product_id": str(product_id),
            "updated_at": claimed_version["updated_at"],
            "configuration_version": claimed_version["configuration_version"],
            "models": updated_models,
            "factory_relations": [
                {
                    "factory_id": str(item.factory_id),
                    "production_relation_type": item.production_relation_type,
                }
                for item in payload.factory_relations
            ],
        }


@router.put("/{product_id}/commercial-terms")
async def update_product_commercial_terms(
    product_id: UUID,
    payload: ProductCommercialTermsUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        claimed_version = await _claim_product_version(
            session,
            product_id,
            payload.enterprise_id,
            payload.expected_configuration_version,
        )

        existing_moq_result = await session.execute(
            text("SELECT id FROM product_moq WHERE product_id = :product_id"),
            {"product_id": product_id},
        )
        existing_moq_ids = set(existing_moq_result.scalars().all())
        submitted_moq_ids = {item.moq_id for item in payload.moqs if item.moq_id is not None}
        if not submitted_moq_ids.issubset(existing_moq_ids):
            raise HTTPException(status_code=422, detail="An MOQ ID does not belong to this product")

        moq_rows: list[dict[str, Any]] = []
        for moq in payload.moqs:
            await _assert_model_variant(
                session, product_id, moq.model_id, moq.variant_id
            )
            if moq.moq_id is None:
                result = await session.execute(
                    text(
                        """
                        INSERT INTO product_moq
                            (product_id, model_id, variant_id, minimum_quantity, unit_code, note)
                        VALUES
                            (:product_id, :model_id, :variant_id, :minimum_quantity, :unit_code, :note)
                        RETURNING id
                        """
                    ),
                    {
                        "product_id": product_id,
                        "model_id": moq.model_id,
                        "variant_id": moq.variant_id,
                        "minimum_quantity": moq.minimum_quantity,
                        "unit_code": moq.unit_code,
                        "note": moq.note,
                    },
                )
                moq_id = result.scalar_one()
            else:
                moq_id = moq.moq_id
                await session.execute(
                    text(
                        """
                        UPDATE product_moq
                        SET model_id = :model_id, variant_id = :variant_id,
                            minimum_quantity = :minimum_quantity, unit_code = :unit_code,
                            note = :note, updated_at = now()
                        WHERE id = :moq_id AND product_id = :product_id
                        """
                    ),
                    {
                        "moq_id": moq_id,
                        "product_id": product_id,
                        "model_id": moq.model_id,
                        "variant_id": moq.variant_id,
                        "minimum_quantity": moq.minimum_quantity,
                        "unit_code": moq.unit_code,
                        "note": moq.note,
                    },
                )
            moq_rows.append({"moq_id": str(moq_id)})

        for removed_moq_id in existing_moq_ids - submitted_moq_ids:
            await session.execute(
                text("DELETE FROM product_moq WHERE id = :moq_id AND product_id = :product_id"),
                {"moq_id": removed_moq_id, "product_id": product_id},
            )

        existing_tier_result = await session.execute(
            text("SELECT id FROM product_price_tier WHERE product_id = :product_id"),
            {"product_id": product_id},
        )
        existing_tier_ids = set(existing_tier_result.scalars().all())
        submitted_tier_ids = {
            item.price_tier_id for item in payload.price_tiers if item.price_tier_id is not None
        }
        if not submitted_tier_ids.issubset(existing_tier_ids):
            raise HTTPException(status_code=422, detail="A price tier ID does not belong to this product")

        tier_rows: list[dict[str, Any]] = []
        for tier in payload.price_tiers:
            await _assert_model_variant(
                session, product_id, tier.model_id, tier.variant_id
            )
            values = {
                "product_id": product_id,
                "model_id": tier.model_id,
                "variant_id": tier.variant_id,
                "minimum_quantity": tier.minimum_quantity,
                "maximum_quantity": tier.maximum_quantity,
                "currency_code": tier.currency_code,
                "price_amount": tier.price_amount,
                "price_unit_code": tier.price_unit_code,
                "visibility_scope": tier.visibility_scope,
                "valid_from": tier.valid_from,
                "valid_until": tier.valid_until,
            }
            if tier.price_tier_id is None:
                result = await session.execute(
                    text(
                        """
                        INSERT INTO product_price_tier
                            (product_id, model_id, variant_id, minimum_quantity, maximum_quantity,
                             currency_code, price_amount, price_unit_code, visibility_scope,
                             valid_from, valid_until)
                        VALUES
                            (:product_id, :model_id, :variant_id, :minimum_quantity, :maximum_quantity,
                             :currency_code, :price_amount, :price_unit_code, :visibility_scope,
                             :valid_from, :valid_until)
                        RETURNING id
                        """
                    ),
                    values,
                )
                tier_id = result.scalar_one()
            else:
                tier_id = tier.price_tier_id
                await session.execute(
                    text(
                        """
                        UPDATE product_price_tier
                        SET model_id = :model_id, variant_id = :variant_id,
                            minimum_quantity = :minimum_quantity, maximum_quantity = :maximum_quantity,
                            currency_code = :currency_code, price_amount = :price_amount,
                            price_unit_code = :price_unit_code, visibility_scope = :visibility_scope,
                            valid_from = :valid_from, valid_until = :valid_until, updated_at = now()
                        WHERE id = :price_tier_id AND product_id = :product_id
                        """
                    ),
                    {**values, "price_tier_id": tier_id},
                )
            tier_rows.append({"price_tier_id": str(tier_id)})

        for removed_tier_id in existing_tier_ids - submitted_tier_ids:
            await session.execute(
                text(
                    "DELETE FROM product_price_tier WHERE id = :tier_id AND product_id = :product_id"
                ),
                {"tier_id": removed_tier_id, "product_id": product_id},
            )

        return {
            "product_id": str(product_id),
            "updated_at": claimed_version["updated_at"],
            "configuration_version": claimed_version["configuration_version"],
            "moqs": moq_rows,
            "price_tiers": tier_rows,
        }
