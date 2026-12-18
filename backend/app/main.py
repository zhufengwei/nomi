from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.platform_access import router as platform_access_router
from app.api.platform_admin import router as platform_admin_router
from app.api.platform_supplier_applications import router as platform_supplier_applications_router
from app.api.platform_supplier_attachments import router as platform_supplier_attachments_router
from app.api.nomi_sites import router as nomi_sites_router
from app.api.routes import router
from app.api.scanner_callbacks import router as scanner_callbacks_router
from app.api.supplier_applications import router as supplier_applications_router
from app.api.supplier_attachments import router as supplier_attachments_router
from app.api.supplier_directory import router as supplier_directory_router
from app.api.upload_sessions import router as upload_sessions_router
from app.api.workbench import router as workbench_router
from app.api.workbench_enterprise_onboarding import (
    router as workbench_enterprise_onboarding_router,
)
from app.api.workbench_enterprise_profile import router as workbench_enterprise_profile_router
from app.api.workbench_factories import router as workbench_factories_router
from app.api.workbench_factory_capabilities import (
    router as workbench_factory_capabilities_router,
)
from app.api.workbench_factory_maintenance import (
    router as workbench_factory_maintenance_router,
)
from app.api.workbench_factory_profile import router as workbench_factory_profile_router
from app.api.workbench_files import router as workbench_files_router
from app.api.workbench_group_productions import router as workbench_group_productions_router
from app.api.workbench_members import router as workbench_members_router
from app.api.workbench_messages import router as workbench_messages_router
from app.api.workbench_product_attributes import (
    attributes_router as workbench_product_attributes_router,
)
from app.api.workbench_product_attributes import (
    categories_router as workbench_product_attribute_categories_router,
)
from app.api.workbench_product_configuration import router as workbench_product_configuration_router
from app.api.workbench_product_materials import router as workbench_product_materials_router
from app.api.workbench_product_media import router as workbench_product_media_router
from app.api.workbench_product_taxonomy import (
    capabilities_router as workbench_product_capabilities_router,
)
from app.api.workbench_product_taxonomy import (
    categories_router as workbench_product_categories_router,
)
from app.api.workbench_product_taxonomy import (
    products_router as workbench_product_taxonomy_products_router,
)
from app.api.workbench_products import router as workbench_products_router
from app.api.workbench_search import router as workbench_search_router
from app.core.config import get_settings
from app.db.session import dispose_engine


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    # CORS is an explicit origin allowlist in every environment, including production.
    # Bearer-token APIs do not need cross-origin cookies; never enable credentialed CORS.
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Upload-Token"],
        )
    app.include_router(router, prefix=settings.api_v1_prefix)
    app.include_router(supplier_applications_router, prefix=settings.api_v1_prefix)
    app.include_router(supplier_directory_router, prefix=settings.api_v1_prefix)
    app.include_router(supplier_attachments_router, prefix=settings.api_v1_prefix)
    app.include_router(scanner_callbacks_router, prefix=settings.api_v1_prefix)
    app.include_router(upload_sessions_router, prefix=settings.api_v1_prefix)
    app.include_router(platform_access_router, prefix=settings.api_v1_prefix)
    app.include_router(platform_admin_router, prefix=settings.api_v1_prefix)
    app.include_router(nomi_sites_router, prefix=settings.api_v1_prefix)
    app.include_router(platform_supplier_applications_router, prefix=settings.api_v1_prefix)
    app.include_router(platform_supplier_attachments_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_enterprise_onboarding_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_messages_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_products_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_product_categories_router, prefix=settings.api_v1_prefix)
    app.include_router(
        workbench_product_attribute_categories_router, prefix=settings.api_v1_prefix
    )
    app.include_router(
        workbench_product_attributes_router, prefix=settings.api_v1_prefix
    )
    app.include_router(
        workbench_product_materials_router, prefix=settings.api_v1_prefix
    )
    app.include_router(workbench_product_taxonomy_products_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_product_capabilities_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_product_configuration_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_product_media_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_factories_router, prefix=settings.api_v1_prefix)
    app.include_router(
        workbench_factory_capabilities_router, prefix=settings.api_v1_prefix
    )
    app.include_router(workbench_enterprise_profile_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_factory_profile_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_factory_maintenance_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_files_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_search_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_group_productions_router, prefix=settings.api_v1_prefix)
    app.include_router(workbench_members_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
