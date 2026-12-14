"use client";

import {
  Alert, App as AntApp, Button, Descriptions, Drawer, Image, Input, List, Modal, Select, Space, Spin, Table, Tag, Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorServerDetail, apiErrorMessage, apiFetch, uploadToIntent } from "@/lib/api";
import { productVersionConflict } from "@/lib/product-conflict";
import { useAuth } from "@/components/auth-provider";
import { EnterpriseProductCapability } from "@/components/enterprise-product-capability";
import { ProductAttributeTemplate } from "@/components/product-attribute-template";
import { ProductCategorySelect } from "@/components/product-category-select";
import { ProductMaterialEditor, type MaterialDraft } from "@/components/product-material-editor";
import { ProductProcessRoute } from "@/components/product-process-route";
import { buildProductCreatePayload, buildProductUpdatePayload } from "@/lib/product-save-payload";
import {
  PARTNER_RELATION_NOTICE,
  RELATION_TYPE_NOTICE,
  enterpriseFactoryRelationLabel,
  isProductionRelationType,
  productionRelationLabel,
  productionRelationOptionsFor,
} from "@/lib/product-production-relation";
import {
  classifyMediaBindFailure,
  mediaBindErrorMessage,
  mediaBindMessageLevel,
  mediaUploadErrorMessage,
} from "@/lib/product-media-bind-error";
import {
  NOMI_TAXONOMY_FIXTURE,
  TAXONOMY_SOURCE_LABEL,
  attributeTemplateFor,
  canPersistCategory,
  categoryIdOf,
  categoryOverwriteWarning,
  categoryPathLabel,
  categoryPersistBlockReason,
  loadCategoryAttributeTemplate,
  loadProductTaxonomy,
  type AttributeTemplate,
  type CategoryOverwriteWarning,
  type CategorySourceKind,
  type NomiCategory,
  type ProcessStep,
} from "@/lib/product-taxonomy";

interface ProductRow {
  product_id: string;
  product_name: string;
  category_name?: string | null;
  material?: string | null;
  brand_name?: string | null;
  model_count: number;
  image_count: number;
  moq_count: number;
  price_tier_count: number;
  updated_at: string;
}
/** `GET /workbench/factories` 返回 efr.relation_type（企业-工厂关系），不是产品生产关系。 */
interface FactoryOption {
  factory_id: string;
  profile_name: string;
  relation_type?: string | null;
  profile_status?: string | null;
}
interface ApplicationOption { id: string; enterprise_id?: string | null; status: string; application_kind: string; }
interface UploadedAsset { file_asset_id: string; file_asset_version_id: string; }
interface PendingImage {
  enterpriseId: string;
  productId: string;
  fileAssetId: string;
  fileAssetVersionId: string;
  caption: string;
  modelId?: string;
  variantId?: string;
  isPrimary: boolean;
  sortOrder: number;
}
interface ProductImage {
  image_id: string;
  original_filename: string;
  caption?: string | null;
  is_primary: boolean;
  sort_order: number;
}
interface SpecificationDraft { attribute_name: string; attribute_value: string; unit_code?: string | null; sort_order?: number; }
interface VariantDraft { variant_id?: string; variant_code: string; variant_name: string; specifications: SpecificationDraft[]; }
interface ModelDraft { model_id?: string; model_code: string; model_name: string; variants: VariantDraft[]; }
interface ProductVariant {
  variant_id: string;
  variant_code?: string | null;
  variant_name?: string | null;
  specifications: { attribute_name: string; attribute_value: string; unit_code?: string | null; sort_order?: number }[];
}
interface ProductModel {
  model_id: string;
  model_code?: string | null;
  model_name?: string | null;
  variants: ProductVariant[];
}
interface MoqDraft { moq_id?: string; model_id?: string; variant_id?: string; minimum_quantity: string; unit_code: string; note: string; }
interface PriceTierDraft { price_tier_id?: string; model_id?: string; variant_id?: string; minimum_quantity: string; maximum_quantity: string; currency_code: string; price_amount: string; price_unit_code: string; visibility_scope: "private" | "platform" | "selected_partners"; valid_from: string; valid_until: string; }
/**
 * 覆盖确认的上下文快照（finding FIX-004 #6）。
 *
 * 弹窗开着的时候用户仍可切换企业或换产品，若不在确认时校验上下文，
 * 确认回调会对着「另一家企业 / 另一个产品」的 detail 静默 return，
 * 弹窗却留在屏幕上，看起来像点了没反应。这里把企业 + 产品一起锁定。
 */
interface PendingOverwrite {
  warning: CategoryOverwriteWarning;
  enterpriseId: string;
  productId: string;
}

interface PlatformCategory {
  category_id: string;
  category_code?: string | null;
  category_name?: string | null;
  is_primary?: boolean;
  confirmed_by_enterprise?: boolean;
  confirmed_at?: string | null;
}
interface ProductDetail {
  product_id: string;
  product_name: string;
  updated_at: string;
  configuration_version: number;
  description?: string | null;
  material?: string | null;
  brand_name?: string | null;
  categories: { category_id: string; category_name: string }[];
  /** PR #21：平台主分类与分类状态（enterprise_only / platform_classified / unclassified）。 */
  primary_platform_category?: PlatformCategory | null;
  classification_status?: "platform_classified" | "enterprise_only" | "unclassified" | string;
  factories: { factory_id: string; factory_name: string; production_relation_type: string; relation_status: string }[];
  models: ProductModel[];
  moqs: { moq_id: string; model_id?: string | null; variant_id?: string | null; minimum_quantity: string | number; unit_code: string; note?: string | null }[];
  price_tiers: { price_tier_id: string; model_id?: string | null; variant_id?: string | null; minimum_quantity: string | number; maximum_quantity?: string | number | null; currency_code: string; price_amount: string | number; price_unit_code: string; visibility_scope: "private" | "platform" | "selected_partners"; valid_from?: string | null; valid_until?: string | null }[];
  images: ProductImage[];
}
interface ProductState {
  enterpriseId: string | null;
  items: ProductRow[];
  error: string;
}

/**
 * 属性值 → 输入框文本：
 * 服务端存的是强类型列（text / numeric / boolean / jsonb），多选是数组、
 * range 是 {min,max}。直接 String() 会渲染成「a,b」或「[object Object]」，
 * 用户看到的就不是自己填过的东西。这里统一还原成与填写格式一致的文本。
 */
function attributeValueToText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (Array.isArray(value)) return value.map((item) => String(item)).join(",");
  if (typeof value === "object") {
    const range = value as { min?: unknown; max?: unknown };
    if ("min" in range || "max" in range) return `${range.min ?? ""}~${range.max ?? ""}`;
    return JSON.stringify(value);
  }
  return String(value);
}

/**
 * F-03：详情处的 `production_relation_type` 属**产品生产关系**契约
 * （`workbench_products.py` 的 Literal），旧标签表把企业-工厂 `relation_type`
 * 枚举（owner/operator/…）与 `contract_manufacturing`（后端无此值）混在一起。
 * 现统一由 `product-production-relation.ts` 按后端真实枚举映射；未知值原样显示。
 */

const CLASSIFICATION_STATUS_LABELS: Record<string, string> = {
  platform_classified: "已关联平台主分类",
  enterprise_only: "仅企业自定义分类（enterprise_only）",
  unclassified: "未分类",
};

export default function ProductsPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message, modal } = AntApp.useApp();
  const [state, setState] = useState<ProductState>({ enterpriseId: null, items: [], error: "" });
  const [selectedProductId, setSelectedProductId] = useState<string | null>(null);
  const [selectedProductEnterpriseId, setSelectedProductEnterpriseId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [createLoading, setCreateLoading] = useState(false);
  const [factoriesState, setFactoriesState] = useState<{ enterpriseId: string | null; items: FactoryOption[] }>({ enterpriseId: null, items: [] });
  const factories = factoriesState.enterpriseId === selectedEnterpriseId ? factoriesState.items : [];
  const [createContextEnterpriseId, setCreateContextEnterpriseId] = useState<string | null>(null);
  const [editContextEnterpriseId, setEditContextEnterpriseId] = useState<string | null>(null);
  const [createName, setCreateName] = useState("");
  const [createCategory, setCreateCategory] = useState("");
  const [createMaterial, setCreateMaterial] = useState("");
  const [createBrand, setCreateBrand] = useState("");
  const [createDescription, setCreateDescription] = useState("");
  const [createFactoryId, setCreateFactoryId] = useState<string>();
  /** F-01：不设默认值，必须用户明确选择；绝不按企业-工厂关系推导。 */
  const [createProductionRelationType, setCreateProductionRelationType] = useState<string>();
  /** PR #35 语义校验下，合作/其他工厂不允许申报 self_manufactured。 */
  const createFactoryRelationType = factories.find((item) => item.factory_id === createFactoryId)?.relation_type ?? null;
  const createRelationOptions = productionRelationOptionsFor(createFactoryRelationType);
  const [editOpen, setEditOpen] = useState(false);
  const [editLoading, setEditLoading] = useState(false);
  const [editName, setEditName] = useState("");
  const [editCategory, setEditCategory] = useState("");
  const [editMaterial, setEditMaterial] = useState("");
  const [editBrand, setEditBrand] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [imageModalOpen, setImageModalOpen] = useState(false);
  const [imageContextEnterpriseId, setImageContextEnterpriseId] = useState<string | null>(null);
  const [imageApplicationsState, setImageApplicationsState] = useState<{ enterpriseId: string | null; items: ApplicationOption[] }>({ enterpriseId: null, items: [] });
  const imageApplications = imageApplicationsState.enterpriseId === selectedEnterpriseId ? imageApplicationsState.items : [];
  const [imageApplicationId, setImageApplicationId] = useState<string>();
  const [imageApplicationsLoading, setImageApplicationsLoading] = useState(false);
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imageCaption, setImageCaption] = useState("");
  const [imageModelId, setImageModelId] = useState<string>();
  const [imageVariantId, setImageVariantId] = useState<string>();
  const [imagePrimary, setImagePrimary] = useState(false);
  const [imageBusy, setImageBusy] = useState(false);
  const [structureOpen, setStructureOpen] = useState(false);
  const [structureContextEnterpriseId, setStructureContextEnterpriseId] = useState<string | null>(null);
  const [structureContextProductId, setStructureContextProductId] = useState<string | null>(null);
  const [structureBusy, setStructureBusy] = useState(false);
  /** 打开编辑器时服务端快照里的工厂关系；保存时原样回传，避免用过期列表把新增关系替换掉。 */
  const [structureFactories, setStructureFactories] = useState<ProductDetail["factories"]>([]);
  const [modelDrafts, setModelDrafts] = useState<ModelDraft[]>([]);
  const [termsOpen, setTermsOpen] = useState(false);
  const [termsContextEnterpriseId, setTermsContextEnterpriseId] = useState<string | null>(null);
  const [termsContextProductId, setTermsContextProductId] = useState<string | null>(null);
  const [termsBusy, setTermsBusy] = useState(false);
  const [moqDrafts, setMoqDrafts] = useState<MoqDraft[]>([]);
  const [priceTierDrafts, setPriceTierDrafts] = useState<PriceTierDraft[]>([]);
  const [detailState, setDetailState] = useState<{
    enterpriseId: string | null;
    productId: string | null;
    detail: ProductDetail | null;
    loading: boolean;
    error: string;
  }>({ enterpriseId: null, productId: null, detail: null, loading: false, error: "" });
  const [taxonomy, setTaxonomy] = useState<{ source: CategorySourceKind; categories: NomiCategory[]; notice: string }>({
    source: "contract_fixture",
    categories: NOMI_TAXONOMY_FIXTURE,
    notice: "正在读取平台分类接口…",
  });
  const [createCategoryCode, setCreateCategoryCode] = useState<string | null>(null);
  const [editCategoryCode, setEditCategoryCode] = useState<string | null>(null);
  /** 待确认的「选 NOMI 分类会替换企业原分类」提示（UI-RV-02），非空时弹确认框；连带锁定上下文。 */
  const [pendingOverwrite, setPendingOverwrite] = useState<PendingOverwrite | null>(null);
  const [createAttributes, setCreateAttributes] = useState<Record<string, string>>({});
  const [editAttributes, setEditAttributes] = useState<Record<string, string>>({});
  const [materialDrafts, setMaterialDrafts] = useState<MaterialDraft[]>([]);
  const [processSteps, setProcessSteps] = useState<ProcessStep[]>([]);
  /** 已落库的属性值（GET /products/{id}/attributes）；与编辑草稿分开，避免看起来像已保存。 */
  const [persistedAttributes, setPersistedAttributes] = useState<{
    productId: string | null;
    items: { attribute_code: string; label: string; value_text: string; unit_code?: string | null }[];
    error: string;
  }>({ productId: null, items: [], error: "" });
  const [materialsBusy, setMaterialsBusy] = useState(false);
  const [materialsNote, setMaterialsNote] = useState("");
  const [createTemplate, setCreateTemplate] = useState<AttributeTemplate | null>(null);
  const [editTemplate, setEditTemplate] = useState<AttributeTemplate | null>(null);

  useEffect(() => {
    let active = true;
    loadProductTaxonomy(apiFetch)
      .then((result) => {
        if (active) setTaxonomy({ source: result.source, categories: result.categories, notice: result.notice });
      })
      .catch(() => {
        if (active) setTaxonomy({ source: "contract_fixture", categories: NOMI_TAXONOMY_FIXTURE, notice: "分类数据源读取失败，已回退本地契约样例。" });
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    setMaterialDrafts([]);
    setMaterialsNote("");
    setProcessSteps([]);
    setPersistedAttributes({ productId: null, items: [], error: "" });
  }, [detailState.productId]);

  /**
   * 企业或产品一变，待确认的覆盖弹窗立刻失效（finding FIX-004 #6）。
   * 否则弹窗会带着上一家企业的文案留在屏幕上，确认后也只会落一个无效动作。
   */
  useEffect(() => {
    setPendingOverwrite(null);
  }, [selectedEnterpriseId, detailState.productId]);

  /**
   * 已落库的属性值：直接读服务端，不拿编辑草稿冒充已保存。
   * 页面首次进入详情时必须显示真实值，否则用户无从判断上次是否真的存进去了。
   */
  useEffect(() => {
    const activeDetail = detailState.detail && detailState.enterpriseId === selectedEnterpriseId ? detailState.detail : null;
    if (!selectedEnterpriseId || !activeDetail) {
      setPersistedAttributes({ productId: null, items: [], error: "" });
      return;
    }
    let active = true;
    const productId = activeDetail.product_id;
    apiFetch<{ items: { attribute_code: string; default_label?: string; value: unknown; unit_code?: string | null }[] }>(
      `workbench/products/${productId}/attributes?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
    )
      .then((data) => {
        if (!active) return;
        setPersistedAttributes({
          productId,
          items: (data.items || []).map((item) => ({
            attribute_code: item.attribute_code,
            label: item.default_label || item.attribute_code,
            value_text: attributeValueToText(item.value),
            unit_code: item.unit_code || null,
          })),
          error: "",
        });
      })
      .catch((reason: unknown) => {
        if (active) setPersistedAttributes({ productId, items: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId, detailState.detail, detailState.enterpriseId]);

  /** 材料明细：读服务端已落库的整批快照，作为下一次整批替换的基线。 */
  useEffect(() => {
    const activeDetail = detailState.detail && detailState.enterpriseId === selectedEnterpriseId ? detailState.detail : null;
    if (!selectedEnterpriseId || !activeDetail) return;
    let active = true;
    const productId = activeDetail.product_id;
    apiFetch<{ items: { material_name: string; material_role: "main" | "auxiliary"; note?: string | null }[] }>(
      `workbench/products/${productId}/materials?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
    )
      .then((data) => {
        if (!active) return;
        setMaterialDrafts((data.items || []).map((item) => ({
          material_name: item.material_name,
          material_role: item.material_role,
          note: item.note || "",
        })));
      })
      .catch(() => { /* 读取失败时保留空草稿，保存前会重新读取；不静默伪造 */ });
    return () => { active = false; };
  }, [selectedEnterpriseId, detailState.detail, detailState.enterpriseId]);

  /** 新建/编辑弹窗的属性模板：平台分类走真实接口，契约样例只做本地预览。 */
  useEffect(() => {
    if (!createCategoryCode) { setCreateTemplate(null); return; }
    if (taxonomy.source !== "api") { setCreateTemplate(attributeTemplateFor(createCategoryCode, taxonomy.categories)); return; }
    let active = true;
    loadCategoryAttributeTemplate(apiFetch, categoryIdOf(createCategoryCode, taxonomy.categories), createCategoryCode)
      .then((template) => { if (active) setCreateTemplate(template); })
      .catch(() => { if (active) setCreateTemplate(null); });
    return () => { active = false; };
  }, [createCategoryCode, taxonomy.source, taxonomy.categories]);

  useEffect(() => {
    if (!editCategoryCode) { setEditTemplate(null); return; }
    if (taxonomy.source !== "api") { setEditTemplate(attributeTemplateFor(editCategoryCode, taxonomy.categories)); return; }
    let active = true;
    loadCategoryAttributeTemplate(apiFetch, categoryIdOf(editCategoryCode, taxonomy.categories), editCategoryCode)
      .then((template) => { if (active) setEditTemplate(template); })
      .catch(() => { if (active) setEditTemplate(null); });
    return () => { active = false; };
  }, [editCategoryCode, taxonomy.source, taxonomy.categories]);

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: ProductRow[] }>(`workbench/products?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
      .then((data) => { if (active) setState({ enterpriseId: selectedEnterpriseId, items: data.items || [], error: "" }); })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: FactoryOption[] }>(`workbench/factories?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
      .then((data) => { if (active) setFactoriesState({ enterpriseId: selectedEnterpriseId, items: data.items || [] }); })
      .catch(() => { if (active) setFactoriesState({ enterpriseId: selectedEnterpriseId, items: [] }); });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

  async function openCreateProduct() {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setCreateContextEnterpriseId(enterpriseId);
    setFactoriesState({ enterpriseId, items: [] });
    setCreateCategoryCode(null);
    setCreateAttributes({});
    setCreateFactoryId(undefined);
    setCreateProductionRelationType(undefined);
    setCreateOpen(true);
    try {
      const result = await apiFetch<{ items: FactoryOption[] }>(
        `workbench/factories?enterprise_id=${encodeURIComponent(enterpriseId)}`,
      );
      setFactoriesState((current) => current.enterpriseId === enterpriseId ? { enterpriseId, items: result.items || [] } : current);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  async function createProduct() {
    if (!selectedEnterpriseId || createContextEnterpriseId !== selectedEnterpriseId || !createName.trim() || !createFactoryId) {
      message.warning("请填写产品名称并选择实际生产工厂");
      return;
    }
    // F-01：生产关系必须来自用户的明确选择，缺失或不在后端真实枚举内时不得提交，
    // 避免落库时回退成 self_manufactured（后端默认值）而把合作工厂写成自行生产。
    if (!isProductionRelationType(createProductionRelationType)) {
      message.warning("请明确选择本产品在该工厂的实际生产关系");
      return;
    }
    // 硬门禁（UI-RV-03）：契约样例/未发布分类不得写入正式档案，即便界面被绕过。
    // 注意这里**不要求必须分类**：D-8 裁定「分类不可用不得阻断企业维护」，
    // 用户可只填企业自定义分类，或不填分类先建档案。
    if (createCategoryCode && !canPersistCategory(taxonomy.source)) {
      message.warning(categoryPersistBlockReason(taxonomy.source));
      return;
    }
    setCreateLoading(true);
    try {
      const payload = buildProductCreatePayload({
        enterpriseId: selectedEnterpriseId,
        productName: createName,
        // 兼容分类名称只承载企业自定义文本；平台分类走 /classification，不写路径快照。
        categoryName: createCategory,
        material: createMaterial,
        brandName: createBrand,
        description: createDescription,
        factoryId: createFactoryId,
        productionRelationType: createProductionRelationType,
      });
      const result = await apiFetch<{ product_id: string }>("workbench/products", {
        method: "POST",
        body: JSON.stringify(payload.body),
      });
      let classificationSaved = false;
      let attributesSaved = false;
      if (createCategoryCode) {
        const categoryId = categoryIdOf(createCategoryCode, taxonomy.categories);
        if (categoryId) {
          await apiFetch(`workbench/products/${result.product_id}/classification`, {
            method: "PUT",
            body: JSON.stringify({
              enterprise_id: selectedEnterpriseId,
              primary_category_id: categoryId,
            }),
          });
          classificationSaved = true;
          const values = attributeValuesPayload(createAttributes);
          if (values.length && createTemplate?.items.length) {
            // 分类写入会推进 configuration_version，属性写入必须用推进后的版本，
            // 否则必然撞乐观锁；这里显式回读一次，不猜版本号。
            const fresh = await apiFetch<{ configuration_version: number }>(
              `workbench/products/${result.product_id}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
            );
            await apiFetch(`workbench/products/${result.product_id}/attributes`, {
              method: "PUT",
              body: JSON.stringify({
                enterprise_id: selectedEnterpriseId,
                expected_configuration_version: fresh.configuration_version,
                values,
              }),
            });
            attributesSaved = true;
          }
        }
      }
      setCreateOpen(false);
      setCreateContextEnterpriseId(null);
      setCreateName("");
      setCreateCategory("");
      setCreateCategoryCode(null);
      setCreateAttributes({});
      setCreateTemplate(null);
      setCreateMaterial("");
      setCreateBrand("");
      setCreateDescription("");
      setCreateFactoryId(undefined);
      setCreateProductionRelationType(undefined);
      await loadProducts(selectedEnterpriseId);
      await openProduct(result.product_id);
      message.success(createSuccessMessage({ classificationSaved, attributesSaved, hasEnterpriseText: Boolean(createCategory.trim()) }));
    } catch (reason) {
      const serverDetail = apiErrorServerDetail(reason);
      message.error(serverDetail ? `创建失败：${serverDetail}` : apiErrorMessage(reason));
    } finally {
      setCreateLoading(false);
    }
  }

  /** 只提交非空属性值；空值留给服务端按「未填写」处理，不伪装成空串。 */
  function attributeValuesPayload(values: Record<string, string>) {
    return Object.entries(values)
      .map(([attribute_code, value]) => ({ attribute_code, value: value.trim() }))
      .filter((item) => item.value.length > 0);
  }

  function createSuccessMessage(input: { classificationSaved: boolean; attributesSaved: boolean; hasEnterpriseText: boolean }): string {
    if (input.classificationSaved && input.attributesSaved) return "产品已创建；平台主分类与属性值已写入。";
    if (input.classificationSaved) return "产品已创建；平台主分类已写入（该分类暂无属性模板，未提交属性值）。";
    if (input.hasEnterpriseText) return "产品已创建；企业自定义分类已按 enterprise_only 保存。";
    return "产品已创建（未设置分类，可稍后补充）。";
  }

  function startEditBasics() {
    if (!detail) return;
    setEditContextEnterpriseId(selectedEnterpriseId);
    setEditName(detail.product_name);
    setEditCategory(detail.categories[0]?.category_name || "");
    setEditMaterial(detail.material || "");
    setEditBrand(detail.brand_name || "");
    setEditDescription(detail.description || "");
    setEditCategoryCode(null);
    setEditAttributes({});
    setEditOpen(true);
  }

  async function saveProductBasics() {
    if (!selectedEnterpriseId || editContextEnterpriseId !== selectedEnterpriseId || !detail || !editName.trim()) {
      message.warning("产品名称不能为空");
      return;
    }
    // 产品创建允许「未设置分类」，后续补充；编辑基本资料必须同样允许。
    // 否则未分类产品会被永久卡在编辑入口，连产品名称/材质都无法更新。
    if (editCategoryCode && !canPersistCategory(taxonomy.source)) {
      message.warning(categoryPersistBlockReason(taxonomy.source));
      return;
    }
    // UI-RV-02：选 NOMI 分类保存会替换企业原分类（后端先 DELETE 再写入），必须显式确认。
    const overwrite = categoryOverwriteWarning(
      detail.categories.map((item) => item.category_name),
      editCategoryCode,
      taxonomy.categories,
    );
    if (overwrite) {
      setPendingOverwrite({ warning: overwrite, enterpriseId: selectedEnterpriseId, productId: detail.product_id });
      return;
    }
    await persistProductBasics(false);
  }

  /**
   * 覆盖确认的落库动作（finding FIX-004 #6）。
   * 弹窗存在期间企业/产品可能已变，先校验再落库；不一致就提示并关闭，避免静默无效。
   */
  async function confirmOverwriteAndSave() {
    if (!pendingOverwrite) return;
    const contextChanged = pendingOverwrite.enterpriseId !== selectedEnterpriseId
      || !detail || pendingOverwrite.productId !== detail.product_id;
    if (contextChanged) {
      setPendingOverwrite(null);
      message.warning("企业或产品上下文已变更，本次分类替换已取消，请在当前企业下重新选择分类后再保存");
      return;
    }
    await persistProductBasics(true);
  }

  async function persistProductBasics(replacedLegacyCategory: boolean) {
    if (!selectedEnterpriseId || !detail) return;
    setEditLoading(true);
    try {
      const payload = buildProductUpdatePayload({
        enterpriseId: selectedEnterpriseId,
        productName: editName,
        // 平台分类不再写进 category_name：这条通道只承载企业自定义文本（enterprise_only），
        // 平台主分类由 /classification 独立记录，避免顺带新增企业分类字典项。
        categoryName: editCategory,
        material: editMaterial,
        brandName: editBrand,
        description: editDescription,
      });
      const updated = await apiFetch<{ configuration_version?: number }>(`workbench/products/${detail.product_id}`, {
        method: "PUT",
        body: JSON.stringify(payload.body),
      });
      let classificationSaved = false;
      let attributesSaved = false;
      if (editCategoryCode) {
        const categoryId = categoryIdOf(editCategoryCode, taxonomy.categories);
        if (categoryId) {
          const version = typeof updated?.configuration_version === "number" ? updated.configuration_version : null;
          const classification = await apiFetch<{ configuration_version: number }>(
            `workbench/products/${detail.product_id}/classification`,
            {
              method: "PUT",
              body: JSON.stringify({
                enterprise_id: selectedEnterpriseId,
                primary_category_id: categoryId,
                ...(version === null ? {} : { expected_configuration_version: version }),
              }),
            },
          );
          classificationSaved = true;
          const values = attributeValuesPayload(editAttributes);
          if (values.length && editTemplate?.items.length) {
            await apiFetch(`workbench/products/${detail.product_id}/attributes`, {
              method: "PUT",
              body: JSON.stringify({
                enterprise_id: selectedEnterpriseId,
                expected_configuration_version: classification.configuration_version,
                values,
              }),
            });
            attributesSaved = true;
          }
        }
      }
      setEditOpen(false);
      setEditContextEnterpriseId(null);
      setPendingOverwrite(null);
      setEditCategoryCode(null);
      setEditAttributes({});
      setEditTemplate(null);
      await loadProducts(selectedEnterpriseId);
      await openProduct(detail.product_id);
      message.success(updateSuccessMessage({ classificationSaved, attributesSaved, replacedLegacyCategory }));
    } catch (reason) {
      const serverDetail = apiErrorServerDetail(reason);
      if (!confirmProductVersionReload(reason, detail.product_id, () => {
        setEditCategoryCode(null);
        setEditAttributes({});
      })) {
        message.error(serverDetail ? `保存失败，服务端原因：${serverDetail}` : apiErrorMessage(reason));
      }
    } finally {
      setEditLoading(false);
    }
  }

  function updateSuccessMessage(input: { classificationSaved: boolean; attributesSaved: boolean; replacedLegacyCategory: boolean }): string {
    if (input.classificationSaved && input.attributesSaved) {
      return "产品基本资料与平台主分类、属性值已更新；企业自定义分类保持不变。";
    }
    if (input.classificationSaved) {
      return "产品基本资料与平台主分类已更新（该分类暂无属性模板，未提交属性值）；企业自定义分类保持不变。";
    }
    if (input.replacedLegacyCategory) return "产品基本资料已更新。";
    return "产品基本资料已更新。";
  }

  async function loadProducts(enterpriseId: string) {
    const data = await apiFetch<{ items: ProductRow[] }>(`workbench/products?enterprise_id=${encodeURIComponent(enterpriseId)}`);
    setState({ enterpriseId, items: data.items || [], error: "" });
  }

  function openTermsEditor() {
    if (!detail) return;
    setTermsContextEnterpriseId(selectedEnterpriseId);
    setTermsContextProductId(detail.product_id);
    setMoqDrafts(detail.moqs.map((item) => ({
      moq_id: item.moq_id,
      model_id: item.model_id || undefined,
      variant_id: item.variant_id || undefined,
      minimum_quantity: String(item.minimum_quantity),
      unit_code: item.unit_code,
      note: item.note || "",
    })));
    setPriceTierDrafts(detail.price_tiers.map((item) => ({
      price_tier_id: item.price_tier_id,
      model_id: item.model_id || undefined,
      variant_id: item.variant_id || undefined,
      minimum_quantity: String(item.minimum_quantity),
      maximum_quantity: item.maximum_quantity == null ? "" : String(item.maximum_quantity),
      currency_code: item.currency_code,
      price_amount: String(item.price_amount),
      price_unit_code: item.price_unit_code,
      visibility_scope: item.visibility_scope,
      valid_from: item.valid_from?.slice(0, 10) || "",
      valid_until: item.valid_until?.slice(0, 10) || "",
    })));
    setTermsOpen(true);
  }

  function updateMoqDraft(index: number, patch: Partial<MoqDraft>) {
    setMoqDrafts((current) => current.map((item, i) => i === index ? { ...item, ...patch } : item));
  }

  function updatePriceTierDraft(index: number, patch: Partial<PriceTierDraft>) {
    setPriceTierDrafts((current) => current.map((item, i) => i === index ? { ...item, ...patch } : item));
  }

  function addMoqDraft() {
    setMoqDrafts((current) => [...current, { minimum_quantity: "", unit_code: "pcs", note: "" }]);
  }

  function addPriceTierDraft() {
    setPriceTierDrafts((current) => [...current, {
      minimum_quantity: "", maximum_quantity: "", currency_code: "USD", price_amount: "",
      price_unit_code: "pcs", visibility_scope: "private", valid_from: "", valid_until: "",
    }]);
  }

  function confirmProductVersionReload(
    reason: unknown,
    productId: string,
    discardDrafts: () => void,
  ): boolean {
    const conflict = productVersionConflict(reason);
    if (!conflict) return false;
    const versionNote = conflict.currentConfigurationVersion === null
      ? ""
      : `（当前配置版本 ${conflict.currentConfigurationVersion}）`;
    const serverDetail = apiErrorServerDetail(reason);
    modal.confirm({
      title: "产品资料已被其他成员修改",
      content: `你保存的编辑基于旧版本${versionNote}。重新加载会放弃当前未保存的草稿，并以最新 configuration_version 作为新的编辑基线。` +
        (serverDetail ? `服务端原因：${serverDetail}` : ""),
      okText: "放弃草稿并重新加载",
      cancelText: "保留当前草稿",
      onOk: async () => {
        discardDrafts();
        await openProduct(productId);
        message.info("已加载最新产品资料，请重新编辑后保存。");
      },
    });
    return true;
  }

  async function saveCommercialTerms() {
    if (!selectedEnterpriseId || termsContextEnterpriseId !== selectedEnterpriseId
      || termsContextProductId !== detail?.product_id || !detail || !canWrite) return;
    const invalidMoq = moqDrafts.some((item) => !item.minimum_quantity.trim() || Number(item.minimum_quantity) <= 0 || !item.unit_code.trim());
    const invalidTier = priceTierDrafts.some((item) =>
      !item.minimum_quantity.trim() || Number(item.minimum_quantity) <= 0
      || !item.price_amount.trim() || Number(item.price_amount) <= 0
      || !/^[A-Za-z]{3}$/.test(item.currency_code.trim())
      || !item.price_unit_code.trim()
      || (item.maximum_quantity.trim() && Number(item.maximum_quantity) < Number(item.minimum_quantity))
      || (item.valid_from && item.valid_until && item.valid_until < item.valid_from)
      || (item.variant_id && !item.model_id)
    );
    if (invalidMoq || invalidTier) {
      message.warning("请检查 MOQ、价格、币种、单位及有效期；数量和价格必须大于零。");
      return;
    }
    setTermsBusy(true);
    try {
      await apiFetch(`workbench/products/${detail.product_id}/commercial-terms`, {
        method: "PUT",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          expected_configuration_version: detail.configuration_version,
          moqs: moqDrafts.map((item) => ({
            moq_id: item.moq_id || null,
            model_id: item.model_id || null,
            variant_id: item.variant_id || null,
            minimum_quantity: item.minimum_quantity.trim(),
            unit_code: item.unit_code.trim(),
            note: item.note.trim() || null,
          })),
          price_tiers: priceTierDrafts.map((item) => ({
            price_tier_id: item.price_tier_id || null,
            model_id: item.model_id || null,
            variant_id: item.variant_id || null,
            minimum_quantity: item.minimum_quantity.trim(),
            maximum_quantity: item.maximum_quantity.trim() || null,
            currency_code: item.currency_code.trim().toUpperCase(),
            price_amount: item.price_amount.trim(),
            price_unit_code: item.price_unit_code.trim(),
            visibility_scope: item.visibility_scope,
            valid_from: item.valid_from || null,
            valid_until: item.valid_until || null,
          })),
        }),
      });
      setTermsOpen(false);
      setTermsContextEnterpriseId(null);
      setTermsContextProductId(null);
      await openProduct(detail.product_id);
      message.success("MOQ 与价格阶梯已保存");
    } catch (reason) {
      if (!confirmProductVersionReload(reason, detail.product_id, () => {
        setTermsOpen(false);
        setTermsContextEnterpriseId(null);
        setTermsContextProductId(null);
      })) {
        message.error(apiErrorMessage(reason));
      }
    } finally {
      setTermsBusy(false);
    }
  }

  /**
   * 打开结构编辑器前先读一次完整结构快照。
   *
   * `PUT /{id}/structure` 是整批替换：请求体里没带的型号/规格会被删除。
   * 若拿页面里可能已过期的 `detail` 当基线（例如另一标签页刚加了一个型号），
   * 保存就会把别人的新增静默抹掉。这里以服务端刚返回的快照作为草稿起点，
   * 并把版本号变化告诉用户。
   */
  async function openStructureEditor() {
    if (!detail || !selectedEnterpriseId) return;
    setStructureBusy(true);
    try {
      const fresh = await apiFetch<ProductDetail>(
        `workbench/products/${detail.product_id}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      );
      setStructureContextEnterpriseId(selectedEnterpriseId);
      setStructureContextProductId(fresh.product_id);
      setStructureFactories(fresh.factories || []);
      setModelDrafts(modelsToDrafts(fresh.models));
      setStructureOpen(true);
      if (fresh.configuration_version !== detail.configuration_version) {
        message.info(`已按最新结构快照（配置版本 ${fresh.configuration_version}）打开编辑器。`);
      }
    } catch (reason) {
      const serverDetail = apiErrorServerDetail(reason);
      message.error(serverDetail ? `读取结构快照失败：${serverDetail}` : apiErrorMessage(reason));
    } finally {
      setStructureBusy(false);
    }
  }

  function modelsToDrafts(models: ProductModel[]): ModelDraft[] {
    return models.map((model) => ({
      model_id: model.model_id,
      model_code: model.model_code || "",
      model_name: model.model_name || "",
      variants: model.variants.map((variant) => ({
        variant_id: variant.variant_id,
        variant_code: variant.variant_code || "",
        variant_name: variant.variant_name || "",
        specifications: variant.specifications.map((spec) => ({
          attribute_name: spec.attribute_name,
          attribute_value: spec.attribute_value,
          unit_code: spec.unit_code || "",
          sort_order: spec.sort_order,
        })),
      })),
    }));
  }

  function updateModelDraft(index: number, patch: Partial<ModelDraft>) {
    setModelDrafts((current) => current.map((model, i) => i === index ? { ...model, ...patch } : model));
  }
  function addModelDraft() {
    setModelDrafts((current) => [...current, { model_code: "", model_name: "", variants: [] }]);
  }
  function removeModelDraft(index: number) {
    setModelDrafts((current) => current.filter((_, i) => i !== index));
  }
  function updateVariantDraft(modelIndex: number, variantIndex: number, patch: Partial<VariantDraft>) {
    setModelDrafts((current) => current.map((model, i) => i === modelIndex ? {
      ...model, variants: model.variants.map((variant, j) => j === variantIndex ? { ...variant, ...patch } : variant),
    } : model));
  }
  function addVariantDraft(modelIndex: number) {
    setModelDrafts((current) => current.map((model, i) => i === modelIndex
      ? { ...model, variants: [...model.variants, { variant_code: "", variant_name: "", specifications: [] }] }
      : model));
  }
  function removeVariantDraft(modelIndex: number, variantIndex: number) {
    setModelDrafts((current) => current.map((model, i) => i === modelIndex
      ? { ...model, variants: model.variants.filter((_, j) => j !== variantIndex) }
      : model));
  }
  function updateSpecification(modelIndex: number, variantIndex: number, specIndex: number, patch: Partial<SpecificationDraft>) {
    setModelDrafts((current) => current.map((model, i) => i === modelIndex ? {
      ...model,
      variants: model.variants.map((variant, j) => j === variantIndex ? {
        ...variant, specifications: variant.specifications.map((spec, k) => k === specIndex ? { ...spec, ...patch } : spec),
      } : variant),
    } : model));
  }
  function addSpecification(modelIndex: number, variantIndex: number) {
    setModelDrafts((current) => current.map((model, i) => i === modelIndex ? {
      ...model,
      variants: model.variants.map((variant, j) => j === variantIndex
        ? { ...variant, specifications: [...variant.specifications, { attribute_name: "", attribute_value: "", unit_code: "" }] }
        : variant),
    } : model));
  }
  function removeSpecification(modelIndex: number, variantIndex: number, specIndex: number) {
    setModelDrafts((current) => current.map((model, i) => i === modelIndex ? {
      ...model,
      variants: model.variants.map((variant, j) => j === variantIndex
        ? { ...variant, specifications: variant.specifications.filter((_, k) => k !== specIndex) }
        : variant),
    } : model));
  }
  async function saveStructure() {
    if (!selectedEnterpriseId || structureContextEnterpriseId !== selectedEnterpriseId || structureContextProductId !== detail?.product_id || !detail || !canWrite) return;
    setStructureBusy(true);
    try {
      await apiFetch(`workbench/products/${detail.product_id}/structure`, {
        method: "PUT",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          expected_configuration_version: detail.configuration_version,
          factory_relations: structureFactories.map((factory) => ({
            factory_id: factory.factory_id,
            production_relation_type: factory.production_relation_type,
          })),
          models: modelDrafts.map((model) => ({
            model_id: model.model_id || null,
            model_code: model.model_code.trim() || null,
            model_name: model.model_name.trim() || null,
            variants: model.variants.map((variant) => ({
              variant_id: variant.variant_id || null,
              variant_code: variant.variant_code.trim() || null,
              variant_name: variant.variant_name.trim() || null,
              specifications: variant.specifications.map((spec, index) => ({
                attribute_name: spec.attribute_name.trim(),
                attribute_value: spec.attribute_value.trim(),
                unit_code: spec.unit_code?.trim() || null,
                sort_order: index,
              })),
            })),
          })),
        }),
      });
      setStructureOpen(false);
      setStructureContextEnterpriseId(null);
      setStructureContextProductId(null);
      await openProduct(detail.product_id);
      message.success("型号与规格已保存");
    } catch (reason) {
      const serverDetail = apiErrorServerDetail(reason);
      if (!confirmProductVersionReload(reason, detail.product_id, () => {
        setStructureOpen(false);
        setStructureContextEnterpriseId(null);
        setStructureContextProductId(null);
      })) {
        // 被引用的型号/规格不能删除：必须把服务端原因如实说出来，
        // 否则用户只会看到「操作不允许」，不知道要先去解哪条引用。
        message.error(serverDetail ? `保存失败，服务端原因：${serverDetail}` : apiErrorMessage(reason));
      }
    } finally {
      setStructureBusy(false);
    }
  }

  /** 材料明细整批替换：先以服务端快照为基线，保存带 expected_configuration_version。 */
  async function saveMaterials() {
    if (!selectedEnterpriseId || !detail || !canWrite) return;
    if (materialDrafts.some((item) => !item.material_name.trim())) {
      message.warning("材料名称不能为空；如需删除请点「删除」而不是留空");
      return;
    }
    const duplicate = materialDrafts.find((item, index) => materialDrafts.findIndex(
      (other) => other.material_name.trim().toLowerCase() === item.material_name.trim().toLowerCase()
        && other.material_role === item.material_role,
    ) !== index);
    if (duplicate) {
      message.warning(`材料「${duplicate.material_name.trim()}」在同一角色下重复，服务端会拒绝整批提交`);
      return;
    }
    setMaterialsBusy(true);
    setMaterialsNote("");
    try {
      const result = await apiFetch<{ configuration_version: number }>(
        `workbench/products/${detail.product_id}/materials`,
        {
          method: "PUT",
          body: JSON.stringify({
            enterprise_id: selectedEnterpriseId,
            expected_configuration_version: detail.configuration_version,
            materials: materialDrafts.map((item) => ({
              material_name: item.material_name.trim(),
              material_role: item.material_role,
              note: item.note?.trim() || null,
            })),
          }),
        },
      );
      setMaterialsNote(`材料明细已按整批替换保存（共 ${materialDrafts.length} 条，配置版本 ${result.configuration_version}）。`);
      await openProduct(detail.product_id);
      message.success("材料明细已保存");
    } catch (reason) {
      const serverDetail = apiErrorServerDetail(reason);
      if (!confirmProductVersionReload(reason, detail.product_id, () => setMaterialDrafts([]))) {
        message.error(serverDetail ? `保存失败，服务端原因：${serverDetail}` : apiErrorMessage(reason));
      }
    } finally {
      setMaterialsBusy(false);
    }
  }

  async function openImageUpload() {
    if (!selectedEnterpriseId || !detail) return;
    const enterpriseId = selectedEnterpriseId;
    setImageContextEnterpriseId(enterpriseId);
    setImageApplicationsState({ enterpriseId, items: [] });
    setImageApplicationId(undefined);
    setImageFile(null);
    setImageCaption("");
    setImageModelId(undefined);
    setImageVariantId(undefined);
    setImagePrimary(false);
    setImageModalOpen(true);
    setImageApplicationsLoading(true);
    try {
      const result = await apiFetch<{ items: ApplicationOption[] }>("supplier-applications");
      setImageApplicationsState((current) => current.enterpriseId === enterpriseId
        ? { enterpriseId, items: (result.items || []).filter((item) => item.enterprise_id === enterpriseId && ["draft", "supplement_required"].includes(item.status)) }
        : current);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setImageApplicationsLoading(false);
    }
  }

  async function bindImageAsset(pending: PendingImage) {
    await apiFetch(`workbench/products/${pending.productId}/images`, {
      method: "POST",
      body: JSON.stringify({
        enterprise_id: pending.enterpriseId,
        file_asset_id: pending.fileAssetId,
        file_asset_version_id: pending.fileAssetVersionId,
        model_id: pending.modelId || null,
        variant_id: pending.variantId || null,
        caption: pending.caption || null,
        sort_order: pending.sortOrder,
        is_primary: pending.isPrimary,
      }),
    });
  }

  async function submitImageUpload() {
    if (!selectedEnterpriseId || imageContextEnterpriseId !== selectedEnterpriseId || !detail || !imageApplicationId || !imageFile) {
      message.warning("请选择当前企业的申请和图片文件");
      return;
    }
    if (!["image/jpeg", "image/png"].includes(imageFile.type)) {
      message.error("产品图片仅支持 JPEG 或 PNG");
      return;
    }
    if (imageFile.size > 20 * 1024 * 1024) {
      message.error("图片不能超过 20 MB");
      return;
    }
    setImageBusy(true);
    try {
      const intent = await apiFetch<{ upload_path: string; upload_token: string }>(
        `workbench/products/${detail.product_id}/images/upload-intents`,
        {
          method: "POST",
          body: JSON.stringify({
            enterprise_id: selectedEnterpriseId,
            application_id: imageApplicationId,
            filename: imageFile.name,
            mime_type: imageFile.type,
            size_bytes: imageFile.size,
          }),
        },
      );
      const uploaded = await uploadToIntent(intent.upload_path, intent.upload_token, imageFile) as UploadedAsset;
      const pending: PendingImage = {
        enterpriseId: selectedEnterpriseId,
        productId: detail.product_id,
        fileAssetId: uploaded.file_asset_id,
        fileAssetVersionId: uploaded.file_asset_version_id,
        caption: imageCaption.trim(),
        modelId: imageModelId,
        variantId: imageVariantId,
        isPrimary: imagePrimary,
        sortOrder: detail.images.length,
      };
      try {
        await bindImageAsset(pending);
        setImageModalOpen(false);
        setImageContextEnterpriseId(null);
        await openProduct(detail.product_id);
        message.success("产品图片已添加");
      } catch (reason) {
        // F-02：按 PR #35 区分化的 409 detail 判定 awaiting/quarantined/rejected/unknown；
        // 只有 pending 才提示等待扫描，拒绝态显示服务端原因且不提供无意义重试，
        // 旧通用 409 按「状态无法确认」保守处理（F-07）。
        const kind = classifyMediaBindFailure(reason);
        const text = mediaBindErrorMessage(kind, apiErrorServerDetail(reason));
        const level = mediaBindMessageLevel(kind);
        if (level === "info") message.info(text);
        else if (level === "warning") message.warning(text);
        else message.error(text);
      }
    } catch (reason) {
      message.error(mediaUploadErrorMessage(apiErrorServerDetail(reason)));
    } finally {
      setImageBusy(false);
    }
  }

  async function updateImage(imageId: string, patch: { is_primary?: boolean; caption?: string | null; sort_order?: number }) {
    if (!selectedEnterpriseId || !detail) return;
    setImageBusy(true);
    try {
      await apiFetch(`workbench/products/${detail.product_id}/images/${imageId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      await openProduct(detail.product_id);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setImageBusy(false);
    }
  }

  async function removeImage(imageId: string) {
    if (!selectedEnterpriseId || !detail) return;
    setImageBusy(true);
    try {
      await apiFetch(`workbench/products/${detail.product_id}/images/${imageId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`, { method: "DELETE" });
      await openProduct(detail.product_id);
      message.success("产品图片已解除");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setImageBusy(false);
    }
  }

  async function openProduct(productId: string) {
    if (!selectedEnterpriseId) return;
    setSelectedProductId(productId);
    setSelectedProductEnterpriseId(selectedEnterpriseId);
    setDetailState({ enterpriseId: selectedEnterpriseId, productId, detail: null, loading: true, error: "" });
    try {
      const result = await apiFetch<ProductDetail>(
        `workbench/products/${productId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      );
      setDetailState((current) =>
        current.enterpriseId === selectedEnterpriseId && current.productId === productId
          ? { ...current, detail: result, loading: false }
          : current,
      );
    } catch (reason) {
      setDetailState((current) =>
        current.enterpriseId === selectedEnterpriseId && current.productId === productId
          ? { ...current, error: apiErrorMessage(reason), loading: false }
          : current,
      );
    }
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    const productId = new URLSearchParams(window.location.search).get("product_id");
    if (productId) void openProduct(productId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedEnterpriseId]);

  const detailMatches = detailState.enterpriseId === selectedEnterpriseId
    && detailState.enterpriseId === selectedProductEnterpriseId
    && detailState.productId === selectedProductId;
  const detail = detailMatches ? detailState.detail : null;
  const detailLoading = detailMatches && detailState.loading;
  const detailError = detailMatches ? detailState.error : "";
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");
  const taxonomyNotice = taxonomy.source === "api" ? "" : taxonomy.notice;
  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const columns: ColumnsType<ProductRow> = [
    { title: "产品名称", dataIndex: "product_name", key: "product_name", render: (value: string) => <strong>{value}</strong> },
    { title: "分类", dataIndex: "category_name", key: "category_name", render: (value?: string) => value || "未分类" },
    { title: "材质", dataIndex: "material", key: "material", render: (value?: string) => value || "—" },
    { title: "型号", dataIndex: "model_count", key: "model_count" },
    { title: "图片", dataIndex: "image_count", key: "image_count" },
    { title: "MOQ", dataIndex: "moq_count", key: "moq_count" },
    { title: "价格阶梯", dataIndex: "price_tier_count", key: "price_tier_count" },
    { title: "品牌", dataIndex: "brand_name", key: "brand_name", render: (value?: string) => value || "—" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>产品中心</Typography.Title>
          <Typography.Paragraph>查看企业产品目录、型号规格、MOQ、价格披露与产品图片。</Typography.Paragraph>
        </div>
        <Space>{canWrite && <Button type="primary" onClick={() => void openCreateProduct()}>新建产品</Button>}<Tag color="blue">企业内部资料</Tag></Space>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      {taxonomyNotice && (
        <Alert className="page-error" type="warning" showIcon
          message={`分类数据源：${TAXONOMY_SOURCE_LABEL[taxonomy.source]}`}
          description={taxonomyNotice} />
      )}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>产品目录</strong><span className="page-note">共 {items.length} 项 · 点击产品查看详情</span></div>
        <Table
          rowKey="product_id"
          columns={columns}
          dataSource={items}
          loading={loading}
          pagination={{ pageSize: 10 }}
          scroll={{ x: 900 }}
          onRow={(record) => ({ onClick: () => void openProduct(record.product_id), style: { cursor: "pointer" } })}
        />
      </div>
      <div className="content-panel">
        {/* key 用企业 ID：WorkbenchShell 切换企业时不会重挂 children，能力声明草稿会串到下一家企业（UI-RV-01）。 */}
        <EnterpriseProductCapability
          key={selectedEnterpriseId || "no-enterprise"}
          enterpriseId={selectedEnterpriseId || null}
          categories={taxonomy.categories}
          sourceLabel={TAXONOMY_SOURCE_LABEL[taxonomy.source]}
          source={taxonomy.source}
          canWrite={canWrite}
          factories={factories}
        />
      </div>
      <Drawer
        title={detail?.product_name || "产品详情"}
        open={Boolean(selectedProductId && selectedProductEnterpriseId === selectedEnterpriseId)}
        onClose={() => { setSelectedProductId(null); setSelectedProductEnterpriseId(null); }}
        width={760}
      >
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <Space direction="vertical" size={22} style={{ width: "100%" }}>
            {canWrite && <Space wrap><Button onClick={startEditBasics}>编辑基本资料</Button><Button onClick={openStructureEditor}>编辑型号与规格</Button><Button onClick={openTermsEditor}>编辑 MOQ 与价格</Button></Space>}
            <Descriptions column={1} size="small" bordered items={[
              { key: "name", label: "产品名称", children: detail.product_name },
              { key: "category", label: "产品分类", children: detail.categories.map((item) => item.category_name).join("、") || "未分类" },
              { key: "material", label: "材质", children: detail.material || "未填写" },
              { key: "brand", label: "品牌", children: detail.brand_name || "未填写" },
              { key: "description", label: "产品描述", children: detail.description || "未填写" },
            ]} />
            <section>
              <Typography.Title level={5}>平台分类与属性</Typography.Title>
              <Space wrap>
                <Tag color={detail.classification_status === "platform_classified" ? "green" : "default"}>
                  {CLASSIFICATION_STATUS_LABELS[detail.classification_status || "unclassified"] || detail.classification_status}
                </Tag>
                {detail.primary_platform_category ? (
                  <Typography.Text>
                    平台主分类：
                    {categoryPathLabel(
                      taxonomy.categories.find((item) => item.category_id === detail.primary_platform_category?.category_id)?.code,
                      taxonomy.categories,
                    ) || detail.primary_platform_category.category_name || detail.primary_platform_category.category_code || "（未知分类）"}
                  </Typography.Text>
                ) : <Typography.Text type="secondary">尚未关联平台主分类</Typography.Text>}
              </Space>
              <Typography.Paragraph className="page-note">
                企业自定义分类：{detail.categories.map((item) => item.category_name).join("、") || "未设置"}。
                平台主分类由 PUT /workbench/products/&#123;id&#125;/classification 单独记录，不改写企业自定义分类，也不新增企业分类字典项。
                分类与属性值的编辑入口在「编辑基本资料」。
              </Typography.Paragraph>
              <Typography.Text strong>已保存的属性值</Typography.Text>
              {persistedAttributes.error ? (
                <Alert type="error" showIcon message={`属性值读取失败：${persistedAttributes.error}`} />
              ) : persistedAttributes.items.length ? (
                <Descriptions column={1} size="small" bordered items={persistedAttributes.items.map((item) => ({
                  key: item.attribute_code,
                  label: item.label,
                  children: `${item.value_text}${item.unit_code ? ` ${item.unit_code}` : ""}`,
                }))} />
              ) : (
                <Typography.Text type="secondary">该产品尚未保存属性值（属性只能在其分类已有已发布模板时写入）。</Typography.Text>
              )}
            </section>
            <section>
              <Typography.Title level={5}>材料明细</Typography.Title>
              <ProductMaterialEditor
                legacyMaterial={detail.material}
                materials={materialDrafts}
                onChange={setMaterialDrafts}
                disabled={!canWrite}
                pendingBackend={false}
              />
              {materialsNote && <Alert className="materials-saved-note" type="success" showIcon message={materialsNote} />}
              {canWrite && (
                <Space>
                  <Button loading={materialsBusy} onClick={() => void saveMaterials()}>保存材料明细</Button>
                  <Typography.Text className="page-note">
                    PUT /workbench/products/&#123;id&#125;/materials 为整批替换：提交的列表就是保存后的全部材料。
                  </Typography.Text>
                </Space>
              )}
            </section>
            <section>
              <Typography.Title level={5}>产品工艺路线</Typography.Title>
              <ProductProcessRoute steps={processSteps} onChange={setProcessSteps} disabled />
            </section>
            <section>
              <Typography.Title level={5}>实际生产工厂</Typography.Title>
              {detail.factories.length ? (
                <List size="small" dataSource={detail.factories} renderItem={(item) => (
                  <List.Item>
                    {item.factory_name}
                    <Tag>{productionRelationLabel(item.production_relation_type)}</Tag>
                    <Typography.Text className="table-subtext">关系状态：{item.relation_status}</Typography.Text>
                  </List.Item>
                )} />
              ) : <Typography.Text type="secondary">尚未关联工厂</Typography.Text>}
              <Typography.Paragraph className="page-note">
                关系类型与资料来源以企业/工厂申报为准：产品关联不推导工厂所有权，也不代表 NOMI 认证。
                供应商资料池按企业主动提交的展示资料向采购客户呈现，不要求采购客户逐个工厂申请授权。
              </Typography.Paragraph>
            </section>
            <section>
              <Space style={{ width: "100%", justifyContent: "space-between" }}>
                <Typography.Title level={5}>产品图片</Typography.Title>
                {canWrite && <Button onClick={() => void openImageUpload()}>上传图片</Button>}
              </Space>
              <div className="product-image-grid">
                {detail.images.map((item) => (
                  <div key={item.image_id} className="product-image-item">
                    <Image
                      width={112}
                      height={84}
                      style={{ objectFit: "cover" }}
                      src={`/api/backend/workbench/products/${detail.product_id}/images/${item.image_id}/content?enterprise_id=${encodeURIComponent(selectedEnterpriseId || "")}`}
                      alt={item.caption || item.original_filename}
                    />
                    <div className="table-subtext">{item.caption || item.original_filename}</div>
                    {item.is_primary ? <Tag color="blue">主图</Tag> : null}
                    {canWrite && <Space direction="vertical" size={4} style={{ width: "100%" }}>
                      <Input key={`${item.image_id}-caption-${item.caption || ""}`} size="small" placeholder="图片说明" defaultValue={item.caption || ""}
                        onBlur={(event) => { const value = event.target.value.trim(); if (value !== (item.caption || "")) void updateImage(item.image_id, { caption: value || null }); }} />
                      <Input key={`${item.image_id}-order-${item.sort_order}`} size="small" type="number" aria-label="图片排序" defaultValue={item.sort_order}
                        onBlur={(event) => { const value = Number.parseInt(event.target.value, 10); if (Number.isInteger(value) && value !== item.sort_order) void updateImage(item.image_id, { sort_order: value }); }} />
                      <Space size={4}>
                        {!item.is_primary && <Button size="small" type="link" loading={imageBusy} onClick={() => void updateImage(item.image_id, { is_primary: true })}>设为主图</Button>}
                        <Button size="small" type="link" danger loading={imageBusy} onClick={() => void removeImage(item.image_id)}>删除</Button>
                      </Space>
                    </Space>}
                  </div>
                ))}
                {!detail.images.length && <Typography.Text type="secondary">尚未上传产品图片</Typography.Text>}
              </div>
            </section>
            <section>
              <Typography.Title level={5}>型号与规格</Typography.Title>
              {detail.models.length ? detail.models.map((model) => (
                <div className="detail-subsection" key={model.model_id}>
                  <strong>{model.model_code || "未设置型号编码"} · {model.model_name || "未命名型号"}</strong>
                  {model.variants.map((variant) => (
                    <div className="variant-line" key={variant.variant_id}>
                      <div>{variant.variant_code || "—"} · {variant.variant_name || "未命名规格"}</div>
                      <div className="table-subtext">{variant.specifications.map((spec) => `${spec.attribute_name}: ${spec.attribute_value}${spec.unit_code ? ` ${spec.unit_code}` : ""}`).join(" / ") || "未填写规格参数"}</div>
                    </div>
                  ))}
                </div>
              )) : <Typography.Text type="secondary">尚未登记型号</Typography.Text>}
            </section>
            <section>
              <Typography.Title level={5}>最小起订量（MOQ）</Typography.Title>
              {detail.moqs.length ? <List size="small" dataSource={detail.moqs} renderItem={(item) => <List.Item>{item.minimum_quantity} {item.unit_code}{item.note ? <span className="table-subtext">{item.note}</span> : null}</List.Item>} /> : <Typography.Text type="secondary">未设置 MOQ</Typography.Text>}
            </section>
            <section>
              <Typography.Title level={5}>价格阶梯</Typography.Title>
              {detail.price_tiers.length ? <List size="small" dataSource={detail.price_tiers} renderItem={(item) => <List.Item><Space wrap>{item.minimum_quantity}{item.maximum_quantity ? `–${item.maximum_quantity}` : "+"} · {item.currency_code} {item.price_amount}/{item.price_unit_code}<Tag>{item.visibility_scope}</Tag></Space></List.Item>} /> : <Typography.Text type="secondary">未设置价格阶梯</Typography.Text>}
              <Typography.Paragraph className="page-note">
                价格阶梯属企业内部商业条款：产品对外档案（采购客户可见）只展示 MOQ，不展示阶梯价格。
                本区块的可见性是内部数据范围，不是对外披露开关。
              </Typography.Paragraph>
            </section>
          </Space>
        ) : null}
      </Drawer>
      <Modal
        title="编辑型号与规格"
        open={structureOpen && structureContextEnterpriseId === selectedEnterpriseId && structureContextProductId === selectedProductId}
        onCancel={() => { setStructureOpen(false); setStructureContextEnterpriseId(null); setStructureContextProductId(null); }}
        onOk={() => void saveStructure()}
        confirmLoading={structureBusy}
        okText="保存型号与规格"
        width={900}
      >
        <Typography.Paragraph className="page-note">
          保留现有型号和规格的 ID。已被拼单、图片、MOQ 或价格阶梯引用的型号/规格不能直接删除；服务端会阻止不安全删除。
        </Typography.Paragraph>
        <Space direction="vertical" style={{ width: "100%" }} size={16}>
          {modelDrafts.map((model, modelIndex) => (
            <div className="model-editor" key={model.model_id || `new-model-${modelIndex}`}>
              <div className="panel-toolbar">
                <strong>型号 {modelIndex + 1}</strong>
                <Button danger type="link" onClick={() => removeModelDraft(modelIndex)}>删除型号</Button>
              </div>
              <div className="form-grid-two">
                <div className="invite-field"><Typography.Text strong>型号编码</Typography.Text><Input value={model.model_code} onChange={(event) => updateModelDraft(modelIndex, { model_code: event.target.value })} maxLength={160} /></div>
                <div className="invite-field"><Typography.Text strong>型号名称</Typography.Text><Input value={model.model_name} onChange={(event) => updateModelDraft(modelIndex, { model_name: event.target.value })} maxLength={240} /></div>
              </div>
              {model.variants.map((variant, variantIndex) => (
                <div className="variant-editor" key={variant.variant_id || `new-variant-${modelIndex}-${variantIndex}`}>
                  <div className="panel-toolbar"><strong>规格组合 {variantIndex + 1}</strong><Button danger type="link" onClick={() => removeVariantDraft(modelIndex, variantIndex)}>删除规格组合</Button></div>
                  <div className="form-grid-two">
                    <div className="invite-field"><Typography.Text strong>规格编码</Typography.Text><Input value={variant.variant_code} onChange={(event) => updateVariantDraft(modelIndex, variantIndex, { variant_code: event.target.value })} maxLength={160} /></div>
                    <div className="invite-field"><Typography.Text strong>规格名称</Typography.Text><Input value={variant.variant_name} onChange={(event) => updateVariantDraft(modelIndex, variantIndex, { variant_name: event.target.value })} maxLength={240} /></div>
                  </div>
                  <Typography.Text strong>规格参数</Typography.Text>
                  {variant.specifications.map((spec, specIndex) => (
                    <div className="spec-editor-row" key={`${modelIndex}-${variantIndex}-${specIndex}`}>
                      <Input placeholder="参数名称" value={spec.attribute_name} onChange={(event) => updateSpecification(modelIndex, variantIndex, specIndex, { attribute_name: event.target.value })} />
                      <Input placeholder="参数值" value={spec.attribute_value} onChange={(event) => updateSpecification(modelIndex, variantIndex, specIndex, { attribute_value: event.target.value })} />
                      <Input placeholder="单位" value={spec.unit_code || ""} onChange={(event) => updateSpecification(modelIndex, variantIndex, specIndex, { unit_code: event.target.value })} />
                      <Button danger type="link" onClick={() => removeSpecification(modelIndex, variantIndex, specIndex)}>删除</Button>
                    </div>
                  ))}
                  <Button size="small" onClick={() => addSpecification(modelIndex, variantIndex)}>添加参数</Button>
                </div>
              ))}
              <Button size="small" onClick={() => addVariantDraft(modelIndex)}>添加规格组合</Button>
            </div>
          ))}
          <Button type="dashed" block onClick={addModelDraft}>添加型号</Button>
        </Space>
      </Modal>
      <Modal
        title="编辑 MOQ 与价格阶梯"
        open={termsOpen && termsContextEnterpriseId === selectedEnterpriseId && termsContextProductId === selectedProductId}
        onCancel={() => { setTermsOpen(false); setTermsContextEnterpriseId(null); setTermsContextProductId(null); }}
        onOk={() => void saveCommercialTerms()}
        confirmLoading={termsBusy}
        okText="保存商业条款"
        width={980}
      >
        <Typography.Paragraph className="page-note">
          不关联型号表示适用于整个产品。MOQ 可进入产品对外档案；价格阶梯仅企业内部维护、不对外展示。
          价格披露范围默认私有，只有明确授权后才选择平台或指定合作伙伴可见。
        </Typography.Paragraph>
        <section>
          <div className="panel-toolbar"><strong>最小起订量（MOQ）</strong><Button size="small" onClick={addMoqDraft}>添加 MOQ</Button></div>
          <Space direction="vertical" style={{ width: "100%" }} size={10}>
            {moqDrafts.map((item, index) => (
              <div className="model-editor" key={item.moq_id || `new-moq-${index}`}>
                <div className="panel-toolbar"><strong>MOQ {index + 1}</strong><Button danger type="link" onClick={() => setMoqDrafts((current) => current.filter((_, i) => i !== index))}>删除</Button></div>
                <div className="form-grid-two">
                  <div className="invite-field"><Typography.Text strong>适用型号</Typography.Text><Select allowClear style={{ width: "100%" }} value={item.model_id} onChange={(value) => updateMoqDraft(index, { model_id: value, variant_id: undefined })} options={detail?.models.map((model) => ({ value: model.model_id, label: [model.model_code, model.model_name].filter(Boolean).join(" · ") })) || []} /></div>
                  <div className="invite-field"><Typography.Text strong>适用规格</Typography.Text><Select allowClear style={{ width: "100%" }} value={item.variant_id} disabled={!item.model_id} onChange={(value) => updateMoqDraft(index, { variant_id: value })} options={detail?.models.find((model) => model.model_id === item.model_id)?.variants.map((variant) => ({ value: variant.variant_id, label: [variant.variant_code, variant.variant_name].filter(Boolean).join(" · ") })) || []} /></div>
                  <div className="invite-field"><Typography.Text strong>最小数量</Typography.Text><Input type="number" min={0} value={item.minimum_quantity} onChange={(event) => updateMoqDraft(index, { minimum_quantity: event.target.value })} /></div>
                  <div className="invite-field"><Typography.Text strong>计量单位</Typography.Text><Input value={item.unit_code} onChange={(event) => updateMoqDraft(index, { unit_code: event.target.value })} maxLength={48} /></div>
                </div>
                <div className="invite-field"><Typography.Text strong>备注</Typography.Text><Input value={item.note} onChange={(event) => updateMoqDraft(index, { note: event.target.value })} maxLength={500} /></div>
              </div>
            ))}
            {!moqDrafts.length && <Typography.Text type="secondary">尚未设置 MOQ。</Typography.Text>}
          </Space>
        </section>
        <section style={{ marginTop: 24 }}>
          <div className="panel-toolbar"><strong>价格阶梯</strong><Button size="small" onClick={addPriceTierDraft}>添加价格阶梯</Button></div>
          <Space direction="vertical" style={{ width: "100%" }} size={10}>
            {priceTierDrafts.map((item, index) => (
              <div className="model-editor" key={item.price_tier_id || `new-price-tier-${index}`}>
                <div className="panel-toolbar"><strong>价格阶梯 {index + 1}</strong><Button danger type="link" onClick={() => setPriceTierDrafts((current) => current.filter((_, i) => i !== index))}>删除</Button></div>
                <div className="form-grid-two">
                  <div className="invite-field"><Typography.Text strong>适用型号</Typography.Text><Select allowClear style={{ width: "100%" }} value={item.model_id} onChange={(value) => updatePriceTierDraft(index, { model_id: value, variant_id: undefined })} options={detail?.models.map((model) => ({ value: model.model_id, label: [model.model_code, model.model_name].filter(Boolean).join(" · ") })) || []} /></div>
                  <div className="invite-field"><Typography.Text strong>适用规格</Typography.Text><Select allowClear style={{ width: "100%" }} value={item.variant_id} disabled={!item.model_id} onChange={(value) => updatePriceTierDraft(index, { variant_id: value })} options={detail?.models.find((model) => model.model_id === item.model_id)?.variants.map((variant) => ({ value: variant.variant_id, label: [variant.variant_code, variant.variant_name].filter(Boolean).join(" · ") })) || []} /></div>
                  <div className="invite-field"><Typography.Text strong>起订数量</Typography.Text><Input type="number" min={0} value={item.minimum_quantity} onChange={(event) => updatePriceTierDraft(index, { minimum_quantity: event.target.value })} /></div>
                  <div className="invite-field"><Typography.Text strong>结束数量（可空）</Typography.Text><Input type="number" min={0} value={item.maximum_quantity} onChange={(event) => updatePriceTierDraft(index, { maximum_quantity: event.target.value })} /></div>
                  <div className="invite-field"><Typography.Text strong>币种</Typography.Text><Input value={item.currency_code} onChange={(event) => updatePriceTierDraft(index, { currency_code: event.target.value.toUpperCase() })} maxLength={3} /></div>
                  <div className="invite-field"><Typography.Text strong>单价</Typography.Text><Input type="number" min={0} value={item.price_amount} onChange={(event) => updatePriceTierDraft(index, { price_amount: event.target.value })} /></div>
                  <div className="invite-field"><Typography.Text strong>价格单位</Typography.Text><Input value={item.price_unit_code} onChange={(event) => updatePriceTierDraft(index, { price_unit_code: event.target.value })} maxLength={48} /></div>
                  <div className="invite-field"><Typography.Text strong>披露范围</Typography.Text><Select style={{ width: "100%" }} value={item.visibility_scope} onChange={(value) => updatePriceTierDraft(index, { visibility_scope: value })} options={[{ value: "private", label: "仅企业内部" }, { value: "platform", label: "平台目录可见" }, { value: "selected_partners", label: "指定合作伙伴" }]} /></div>
                  <div className="invite-field"><Typography.Text strong>生效日期</Typography.Text><Input type="date" value={item.valid_from} onChange={(event) => updatePriceTierDraft(index, { valid_from: event.target.value })} /></div>
                  <div className="invite-field"><Typography.Text strong>失效日期</Typography.Text><Input type="date" value={item.valid_until} onChange={(event) => updatePriceTierDraft(index, { valid_until: event.target.value })} /></div>
                </div>
              </div>
            ))}
            {!priceTierDrafts.length && <Typography.Text type="secondary">尚未设置价格阶梯。</Typography.Text>}
          </Space>
        </section>
      </Modal>
      <Modal
        title="上传产品图片"
        open={imageModalOpen && imageContextEnterpriseId === selectedEnterpriseId}
        onCancel={() => { setImageModalOpen(false); setImageContextEnterpriseId(null); }}
        onOk={() => void submitImageUpload()}
        confirmLoading={imageBusy}
        okText="上传并绑定"
      >
        {!imageApplicationsLoading && imageApplications.length === 0 && (
          <Alert type="warning" showIcon message="当前企业没有可用的草稿或待补充申请"
            description="产品图片上传目前复用入库申请附件的安全扫描通道；请先创建或恢复一份草稿/待补充申请。独立企业文件上传仍在后续开发计划中。" />
        )}
        <div className="invite-field">
          <Typography.Text strong>关联供应商申请</Typography.Text>
          <Select loading={imageApplicationsLoading} disabled={imageApplicationsLoading || imageApplications.length === 0}
            style={{ width: "100%" }} value={imageApplicationId} onChange={setImageApplicationId}
            options={imageApplications.map((item) => ({ value: item.id, label: `${item.application_kind} · ${item.status} · ${item.id.slice(0, 8)}` }))} />
        </div>
        <div className="invite-field">
          <Typography.Text strong>选择图片（JPEG/PNG，最大 20 MB）</Typography.Text>
          <input className="file-input" type="file" accept="image/jpeg,image/png" onChange={(event) => setImageFile(event.target.files?.[0] || null)} />
          {imageFile && <Typography.Text type="secondary">{imageFile.name} · {(imageFile.size / 1024 / 1024).toFixed(2)} MB</Typography.Text>}
        </div>
        <div className="invite-field">
          <Typography.Text strong>图片说明</Typography.Text>
          <Input value={imageCaption} onChange={(event) => setImageCaption(event.target.value)} maxLength={300} />
        </div>
        <div className="form-grid-two">
          <div className="invite-field">
            <Typography.Text strong>关联型号</Typography.Text>
            <Select allowClear style={{ width: "100%" }} value={imageModelId}
              options={(detail?.models || []).map((item) => ({ value: item.model_id, label: [item.model_code, item.model_name].filter(Boolean).join(" · ") }))}
              onChange={(value) => { setImageModelId(value); setImageVariantId(undefined); }} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>关联规格</Typography.Text>
            <Select allowClear style={{ width: "100%" }} value={imageVariantId} disabled={!imageModelId}
              options={(detail?.models.find((item) => item.model_id === imageModelId)?.variants || []).map((item) => ({ value: item.variant_id, label: [item.variant_code, item.variant_name].filter(Boolean).join(" · ") }))}
              onChange={setImageVariantId} />
          </div>
        </div>
        <div className="invite-field">
          <label className="inline-checkbox"><input type="checkbox" checked={imagePrimary} onChange={(event) => setImagePrimary(event.target.checked)} /> 设为产品主图</label>
        </div>
        <Typography.Paragraph className="page-note">上传后必须通过安全扫描才可绑定和展示。图片由企业自主提交，不代表平台核验产品真实性。</Typography.Paragraph>
      </Modal>
      <Modal
        title="确认设为平台主分类"
        open={Boolean(pendingOverwrite)}
        onCancel={() => setPendingOverwrite(null)}
        onOk={() => void confirmOverwriteAndSave()}
        okText={pendingOverwrite?.warning.confirm_text || "确认替换并保存"}
        cancelText="取消，保留原分类"
        confirmLoading={editLoading}
        okButtonProps={{ danger: true }}
        width={560}
      >
        <Typography.Paragraph className="category-overwrite-warning">
          {pendingOverwrite?.warning.detail}
        </Typography.Paragraph>
        <Typography.Paragraph className="page-note">
          保存会调用 <code>PUT /workbench/products/&#123;id&#125;/classification</code> 把该分类记为平台主分类。
          企业自定义分类不会被删除，也不会新增或复用企业分类字典项；两者并行保留。
        </Typography.Paragraph>
      </Modal>
      <Modal title="新建产品档案" open={createOpen && createContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setCreateOpen(false); setCreateContextEnterpriseId(null); }} onOk={() => void createProduct()} confirmLoading={createLoading} okText="创建产品" width={620}>
        <div className="invite-field"><Typography.Text strong>产品名称</Typography.Text><Input value={createName} onChange={(event) => setCreateName(event.target.value)} maxLength={300} /></div>
        <ProductCategorySelect
          categories={taxonomy.categories}
          value={createCategoryCode}
          onChange={(code) => { setCreateCategoryCode(code); setCreateAttributes({}); }}
          legacyValue={createCategory}
          onLegacyChange={setCreateCategory}
          sourceLabel={TAXONOMY_SOURCE_LABEL[taxonomy.source]}
          source={taxonomy.source}
          idPrefix="create-category"
          writebackPending
        />
        {createCategoryCode && (
          <ProductAttributeTemplate
            template={createTemplate}
            values={createAttributes}
            onChange={(code, value) => setCreateAttributes((current) => ({ ...current, [code]: value }))}
            categoryLabel={categoryPathLabel(createCategoryCode, taxonomy.categories)}
            pendingBackend={false}
          />
        )}
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>材质</Typography.Text><Input value={createMaterial} onChange={(event) => setCreateMaterial(event.target.value)} maxLength={240} /></div>
          <div className="invite-field"><Typography.Text strong>品牌</Typography.Text><Input value={createBrand} onChange={(event) => setCreateBrand(event.target.value)} maxLength={240} /></div>
          <div className="invite-field">
            <Typography.Text strong>实际生产工厂</Typography.Text>
            <Select style={{ width: "100%" }} value={createFactoryId}
              onChange={(value) => {
                setCreateFactoryId(value);
                const relationType = factories.find((item) => item.factory_id === value)?.relation_type;
                if ((relationType === "partner" || relationType === "other") && createProductionRelationType === "self_manufactured") {
                  setCreateProductionRelationType(undefined);
                }
              }}
              options={factories.map((item) => ({
                value: item.factory_id,
                label: `${item.profile_name} · ${enterpriseFactoryRelationLabel(item.relation_type)}`,
              }))} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>产品生产关系</Typography.Text>
            <Select style={{ width: "100%" }} value={createProductionRelationType} onChange={setCreateProductionRelationType}
              options={createRelationOptions} placeholder="请按实际申报选择，系统不会自动推导" />
          </div>
        </div>
        <div className="invite-field"><Typography.Text strong>产品描述</Typography.Text><Input.TextArea rows={3} value={createDescription} onChange={(event) => setCreateDescription(event.target.value)} /></div>
        <Typography.Paragraph className="page-note">{RELATION_TYPE_NOTICE}</Typography.Paragraph>
        {(createFactoryRelationType === "partner" || createFactoryRelationType === "other") && (
          <Typography.Paragraph className="page-note">{PARTNER_RELATION_NOTICE}</Typography.Paragraph>
        )}
        <Typography.Paragraph className="page-note">新产品必须关联当前企业已登记的实际生产工厂并明确选择生产关系。型号、规格、MOQ 和价格阶梯可在后续配置阶段补充。</Typography.Paragraph>
      </Modal>
      <Modal title="编辑产品基本资料" open={editOpen && editContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setEditOpen(false); setEditContextEnterpriseId(null); }} onOk={() => void saveProductBasics()} confirmLoading={editLoading} okText="保存">
        <div className="invite-field"><Typography.Text strong>产品名称</Typography.Text><Input value={editName} onChange={(event) => setEditName(event.target.value)} maxLength={300} /></div>
        <ProductCategorySelect
          categories={taxonomy.categories}
          value={editCategoryCode}
          onChange={(code) => { setEditCategoryCode(code); setEditAttributes({}); }}
          legacyValue={editCategory}
          onLegacyChange={setEditCategory}
          sourceLabel={TAXONOMY_SOURCE_LABEL[taxonomy.source]}
          source={taxonomy.source}
          idPrefix="edit-category"
          writebackPending
        />
        {editCategoryCode && (
          <ProductAttributeTemplate
            template={editTemplate}
            values={editAttributes}
            onChange={(code, value) => setEditAttributes((current) => ({ ...current, [code]: value }))}
            categoryLabel={categoryPathLabel(editCategoryCode, taxonomy.categories)}
            pendingBackend={false}
          />
        )}
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>材质</Typography.Text><Input value={editMaterial} onChange={(event) => setEditMaterial(event.target.value)} maxLength={240} /></div>
          <div className="invite-field"><Typography.Text strong>品牌</Typography.Text><Input value={editBrand} onChange={(event) => setEditBrand(event.target.value)} maxLength={240} /></div>
        </div>
        <div className="invite-field"><Typography.Text strong>产品描述</Typography.Text><Input.TextArea rows={3} value={editDescription} onChange={(event) => setEditDescription(event.target.value)} /></div>
      </Modal>
    </>
  );
}
