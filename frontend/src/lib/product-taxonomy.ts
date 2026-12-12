/**
 * NOMI 产品分类与属性模板 —— 前端逻辑层。
 *
 * 依据 docs/product/NOMI_PRODUCT_TAXONOMY_AND_ATTRIBUTE_MODEL_V1.md（PR #18）：
 * - NOMI 自维护分类树（scheme_code=NOMI, scheme_version=v1），GS1/UNSPSC/ETIM 只作映射参考；
 * - 分类回答“是什么产品”，材料/工序不是分类层级；
 * - 一个产品一个主分类；企业自定义分类与历史自由文本保留兼容，但不再是唯一入口。
 *
 * 这里的分类与属性模板是**契约样例（contract fixture）**，不是生产主数据：
 * 后端 `GET /platform/product-categories` 与属性模板接口就绪后，由 client 层替换数据源，
 * UI 必须把 `source` 明确显示出来，禁止把 fixture 当线上数据。
 */

export type AttributeDataType =
  | "text"
  | "decimal"
  | "integer"
  | "boolean"
  | "single_select"
  | "multi_select"
  | "measurement"
  | "range";

export interface NomiCategory {
  /** 契约 §1 的 `category_id`（UUID），写入主分类时需要；本地样例没有该值。 */
  category_id?: string;
  code: string;
  name: string;
  parent_code: string | null;
  scheme_code: "NOMI";
  scheme_version: "v1";
  is_active: boolean;
}

export interface AttributeOption {
  value: string;
  label: string;
}

export interface ProductAttributeDefinition {
  attribute_code: string;
  label: string;
  data_type: AttributeDataType;
  /** 模板默认必填；具体子类可覆盖，不能把样例一律设成强制。 */
  required: boolean;
  unit?: string;
  options?: AttributeOption[];
  description?: string;
}

export interface AttributeTemplate {
  category_code: string;
  /** 模板实际来源分类（子类未单独配置时向上继承）。 */
  template_from: string;
  inherited: boolean;
  items: ProductAttributeDefinition[];
}

export type CategorySourceKind = "api" | "contract_fixture" | "not_published";

export const TAXONOMY_SOURCE_LABEL: Record<CategorySourceKind, string> = {
  api: "平台分类接口",
  contract_fixture: "本地契约样例（平台接口未就绪，非生产数据）",
  not_published: "平台分类体系尚未发布（taxonomy not published）",
};

/** 一级分类：与设计文档 §3 的 N01–N18 一致。 */
const TOP_LEVEL: { code: string; name: string }[] = [
  { code: "N01", name: "纺织与面料" },
  { code: "N02", name: "服装与服饰" },
  { code: "N03", name: "鞋靴与箱包" },
  { code: "N04", name: "家纺与家居纺织" },
  { code: "N05", name: "家具" },
  { code: "N06", name: "家居与收纳用品" },
  { code: "N07", name: "厨房与餐饮用品" },
  { code: "N08", name: "塑料与橡胶制品" },
  { code: "N09", name: "金属与五金制品" },
  { code: "N10", name: "机械与设备" },
  { code: "N11", name: "机械零部件" },
  { code: "N12", name: "电气与电子产品" },
  { code: "N13", name: "建筑与装饰材料" },
  { code: "N14", name: "纸品与包装" },
  { code: "N15", name: "竹木藤与工艺制品" },
  { code: "N16", name: "化工与材料" },
  { code: "N17", name: "医疗与实验室用品" },
  { code: "N18", name: "运动、户外与休闲用品" },
];

/** 二级/三级仅覆盖本轮验收需要的样例方向，其余留给产品运营扩展。 */
const SUB_LEVEL: { code: string; name: string; parent_code: string }[] = [
  { code: "N02-01", name: "上衣", parent_code: "N02" },
  { code: "N02-01-01", name: "T 恤", parent_code: "N02-01" },
  { code: "N02-01-02", name: "衬衫", parent_code: "N02-01" },
  { code: "N02-02", name: "外套", parent_code: "N02" },
  { code: "N02-02-01", name: "夹克", parent_code: "N02-02" },
  { code: "N02-03", name: "下装", parent_code: "N02" },
  { code: "N02-03-01", name: "长裤", parent_code: "N02-03" },
  { code: "N05-01", name: "椅类", parent_code: "N05" },
  { code: "N05-01-01", name: "餐椅", parent_code: "N05-01" },
  { code: "N05-01-02", name: "办公椅", parent_code: "N05-01" },
  { code: "N05-02", name: "桌类", parent_code: "N05" },
  { code: "N06-01", name: "家居篮", parent_code: "N06" },
  { code: "N06-01-01", name: "藤编家居篮", parent_code: "N06-01" },
  { code: "N06-02", name: "洗衣收纳", parent_code: "N06" },
  { code: "N06-02-01", name: "洗衣篮", parent_code: "N06-02" },
  { code: "N06-03", name: "储物容器", parent_code: "N06" },
  { code: "N06-03-01", name: "储物箱", parent_code: "N06-03" },
  { code: "N08-01", name: "注塑与成型件", parent_code: "N08" },
  { code: "N08-01-01", name: "注塑件", parent_code: "N08-01" },
  { code: "N09-02", name: "冲压与钣金件", parent_code: "N09" },
  { code: "N09-02-01", name: "冲压件", parent_code: "N09-02" },
  { code: "N10-01", name: "加工设备", parent_code: "N10" },
  { code: "N10-01-01", name: "数控加工设备", parent_code: "N10-01" },
  { code: "N15-01", name: "竹木藤制品", parent_code: "N15" },
  { code: "N15-01-01", name: "藤编收纳", parent_code: "N15-01" },
];

export const NOMI_TAXONOMY_FIXTURE: NomiCategory[] = [
  ...TOP_LEVEL.map((item) => ({ ...item, parent_code: null, scheme_code: "NOMI" as const, scheme_version: "v1" as const, is_active: true })),
  ...SUB_LEVEL.map((item) => ({ ...item, scheme_code: "NOMI" as const, scheme_version: "v1" as const, is_active: true })),
];

const ATTRIBUTE_TEMPLATES: Record<string, ProductAttributeDefinition[]> = {
  "N02-01-01": [
    { attribute_code: "fabric_composition", label: "面料成分", data_type: "text", required: true, description: "企业原始填写，如 100% 棉、60% 棉 40% 涤纶" },
    { attribute_code: "fabric_type", label: "面料类型", data_type: "single_select", required: true, options: [
      { value: "knitted", label: "针织" }, { value: "woven", label: "梭织" }, { value: "other", label: "其他" },
    ] },
    { attribute_code: "fabric_weight", label: "克重", data_type: "measurement", required: false, unit: "g/m²" },
    { attribute_code: "fit", label: "版型", data_type: "single_select", required: false, options: [
      { value: "slim", label: "修身" }, { value: "regular", label: "常规" }, { value: "loose", label: "宽松" },
    ] },
    { attribute_code: "neckline", label: "领型", data_type: "single_select", required: false, options: [
      { value: "crew", label: "圆领" }, { value: "lapel", label: "翻领" }, { value: "other", label: "其他" },
    ] },
    { attribute_code: "audience", label: "适用人群", data_type: "multi_select", required: false, options: [
      { value: "men", label: "男" }, { value: "women", label: "女" }, { value: "unisex", label: "中性" }, { value: "kids", label: "儿童" },
    ] },
    { attribute_code: "season", label: "季节", data_type: "multi_select", required: false, options: [
      { value: "spring", label: "春" }, { value: "summer", label: "夏" }, { value: "autumn", label: "秋" }, { value: "winter", label: "冬" },
    ] },
    { attribute_code: "size_system", label: "尺码体系", data_type: "single_select", required: false, options: [
      { value: "cn", label: "中国码" }, { value: "eu", label: "欧码" }, { value: "us", label: "美码" },
    ] },
  ],
  "N06-02-01": [
    { attribute_code: "material", label: "材料", data_type: "single_select", required: true, options: [
      { value: "pp", label: "PP" }, { value: "pe", label: "PE" }, { value: "rattan", label: "藤" },
      { value: "bamboo", label: "竹" }, { value: "metal", label: "金属" }, { value: "other", label: "其他" },
    ] },
    { attribute_code: "forming", label: "成型方式", data_type: "single_select", required: true, options: [
      { value: "injection", label: "注塑" }, { value: "weaving", label: "编织" }, { value: "welding", label: "焊接" }, { value: "other", label: "其他" },
    ] },
    { attribute_code: "structure", label: "结构", data_type: "single_select", required: false, options: [
      { value: "with_lid", label: "有盖" }, { value: "no_lid", label: "无盖" }, { value: "foldable", label: "可折叠" },
    ] },
    { attribute_code: "volume", label: "容量", data_type: "measurement", required: false, unit: "L" },
    { attribute_code: "load_bearing", label: "承重", data_type: "measurement", required: false, unit: "kg" },
    { attribute_code: "stackable", label: "可叠放", data_type: "boolean", required: false },
    { attribute_code: "usage_env", label: "使用环境", data_type: "single_select", required: false, options: [
      { value: "indoor", label: "室内" }, { value: "outdoor", label: "室外" }, { value: "both", label: "室内外" },
    ] },
  ],
  "N06-01-01": [
    { attribute_code: "material", label: "材料", data_type: "single_select", required: true, options: [
      { value: "rattan", label: "藤" }, { value: "bamboo", label: "竹" }, { value: "mixed", label: "混编" },
    ] },
    { attribute_code: "forming", label: "编织/成型方式", data_type: "single_select", required: true, options: [
      { value: "hand_woven", label: "手工编织" }, { value: "machine_woven", label: "机器编织" },
    ] },
    { attribute_code: "size", label: "尺寸", data_type: "text", required: false, description: "长×宽×高，保留企业原始写法" },
    { attribute_code: "usage_env", label: "使用环境", data_type: "single_select", required: false, options: [
      { value: "indoor", label: "室内" }, { value: "outdoor", label: "室外" }, { value: "both", label: "室内外" },
    ] },
  ],
  "N05-01": [
    { attribute_code: "main_material", label: "主材质", data_type: "single_select", required: true, options: [
      { value: "metal", label: "金属" }, { value: "wood", label: "木质" }, { value: "plastic", label: "塑料" }, { value: "mixed", label: "混合" },
    ] },
    { attribute_code: "load_bearing", label: "承重", data_type: "measurement", required: false, unit: "kg" },
    { attribute_code: "disassemblable", label: "可拆装", data_type: "boolean", required: false },
  ],
  "N05-01-02": [
    { attribute_code: "main_material", label: "主材质", data_type: "single_select", required: true, options: [
      { value: "metal", label: "金属" }, { value: "wood", label: "木质" }, { value: "plastic", label: "塑料" }, { value: "mixed", label: "混合" },
    ] },
    { attribute_code: "surface", label: "表面处理", data_type: "text", required: false },
    { attribute_code: "structure", label: "结构方式", data_type: "text", required: false },
    { attribute_code: "load_bearing", label: "承重", data_type: "measurement", required: false, unit: "kg" },
    { attribute_code: "disassemblable", label: "可拆装", data_type: "boolean", required: false },
    { attribute_code: "scene", label: "使用场景", data_type: "multi_select", required: false, options: [
      { value: "office", label: "办公" }, { value: "home", label: "家用" }, { value: "public", label: "公共空间" },
    ] },
  ],
  "N08-01-01": [
    { attribute_code: "material_grade", label: "材料牌号", data_type: "text", required: true, description: "如 PP-H、ABS-757" },
    { attribute_code: "forming", label: "成型方式", data_type: "single_select", required: true, options: [
      { value: "injection", label: "注塑" }, { value: "blow", label: "吹塑" }, { value: "other", label: "其他" },
    ] },
    { attribute_code: "wall_thickness", label: "壁厚", data_type: "measurement", required: false, unit: "mm" },
    { attribute_code: "heat_resistance", label: "耐温", data_type: "measurement", required: false, unit: "°C" },
    { attribute_code: "color", label: "颜色", data_type: "text", required: false },
  ],
  "N09-02-01": [
    { attribute_code: "base_material", label: "基材", data_type: "text", required: true },
    { attribute_code: "grade", label: "牌号", data_type: "text", required: false },
    { attribute_code: "surface", label: "表面处理", data_type: "text", required: false },
    { attribute_code: "tolerance", label: "公差", data_type: "measurement", required: false, unit: "mm" },
    { attribute_code: "strength_grade", label: "强度等级", data_type: "text", required: false },
  ],
  "N10-01-01": [
    { attribute_code: "equipment_type", label: "设备类型", data_type: "text", required: true },
    { attribute_code: "workpiece", label: "加工对象", data_type: "text", required: false },
    { attribute_code: "work_range", label: "加工范围", data_type: "text", required: false },
    { attribute_code: "power", label: "功率", data_type: "measurement", required: false, unit: "kW" },
    { attribute_code: "voltage", label: "电压", data_type: "measurement", required: false, unit: "V" },
    { attribute_code: "control_mode", label: "控制方式", data_type: "single_select", required: false, options: [
      { value: "cnc", label: "数控" }, { value: "manual", label: "手动" }, { value: "plc", label: "PLC" },
    ] },
  ],
};

export function categoryByCode(code: string | null | undefined, categories: NomiCategory[] = NOMI_TAXONOMY_FIXTURE): NomiCategory | null {
  if (!code) return null;
  return categories.find((item) => item.code === code && item.is_active) || null;
}

/** 分类路径（一级 → 末级），用于界面显示与快照。 */
export function categoryPath(code: string | null | undefined, categories: NomiCategory[] = NOMI_TAXONOMY_FIXTURE): NomiCategory[] {
  const path: NomiCategory[] = [];
  let current = categoryByCode(code, categories);
  let guard = 0;
  while (current && guard < 10) {
    path.unshift(current);
    current = categoryByCode(current.parent_code, categories);
    guard += 1;
  }
  return path;
}

export function categoryPathLabel(code: string | null | undefined, categories: NomiCategory[] = NOMI_TAXONOMY_FIXTURE): string {
  const path = categoryPath(code, categories);
  return path.length ? path.map((item) => item.name).join(" / ") : "";
}

export interface TreeSelectNode {
  value: string;
  title: string;
  key: string;
  children?: TreeSelectNode[];
}

/** 生成 antd TreeSelect 需要的树结构；只含启用节点，保持 code 稳定。 */
export function buildCategoryTree(categories: NomiCategory[] = NOMI_TAXONOMY_FIXTURE): TreeSelectNode[] {
  const active = categories.filter((item) => item.is_active);
  const byParent = new Map<string | null, NomiCategory[]>();
  for (const item of active) {
    const list = byParent.get(item.parent_code) || [];
    list.push(item);
    byParent.set(item.parent_code, list);
  }
  const build = (parent: string | null): TreeSelectNode[] =>
    (byParent.get(parent) || []).map((item) => {
      const children = build(item.code);
      return { value: item.code, title: item.name, key: item.code, ...(children.length ? { children } : {}) };
    });
  return build(null);
}

/**
 * 按分类取属性模板：子类未配置时向上继承最近的已配置祖先。
 * 返回 null 表示该分类暂无模板（界面应显示“该分类尚未配置属性模板”，而不是编造字段）。
 */
export function attributeTemplateFor(code: string | null | undefined, categories: NomiCategory[] = NOMI_TAXONOMY_FIXTURE): AttributeTemplate | null {
  const path = categoryPath(code, categories);
  for (let i = path.length - 1; i >= 0; i -= 1) {
    const items = ATTRIBUTE_TEMPLATES[path[i].code];
    if (items) {
      return {
        category_code: code as string,
        template_from: path[i].code,
        inherited: path[i].code !== code,
        items: items.map((item) => ({ ...item })),
      };
    }
  }
  return null;
}

export interface LegacyCategoryCompat {
  label: string;
  /** 仅当旧自由文本与平台分类名称完全一致时给出建议，且需要用户显式确认。 */
  suggested_code: string | null;
  suggestion_only: true;
}

/** 企业自定义/历史自由文本分类：保留展示，不自动改写、不静默丢弃。 */
export function legacyCategoryCompat(
  legacyName: string | null | undefined,
  categories: NomiCategory[] = NOMI_TAXONOMY_FIXTURE,
): LegacyCategoryCompat {
  const label = (legacyName || "").trim();
  if (!label) return { label: "", suggested_code: null, suggestion_only: true };
  const exact = categories.find((item) => item.is_active && item.name === label);
  return { label, suggested_code: exact ? exact.code : null, suggestion_only: true };
}

export interface ProcessStep {
  process_name: string;
  process_description?: string;
}

/** 工序路线：企业自由填写，顺序即 step_order；空名称的行保留但不计入提交。 */
export function normalizeProcessSteps(steps: ProcessStep[]): (ProcessStep & { step_order: number })[] {
  return steps
    .map((step) => ({ process_name: step.process_name.trim(), process_description: (step.process_description || "").trim() }))
    .filter((step) => step.process_name.length > 0)
    .map((step, index) => ({ ...step, step_order: index + 1 }));
}

export function moveProcessStep<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || from >= list.length || to < 0 || to >= list.length) return [...list];
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

export function validateProcessSteps(steps: ProcessStep[]): string[] {
  const errors: string[] = [];
  if (!steps.length) errors.push("至少需要一道工序");
  const seen = new Set<string>();
  steps.forEach((step, index) => {
    const name = step.process_name.trim();
    if (!name) errors.push(`第 ${index + 1} 道工序缺少名称`);
    if (name && seen.has(name)) errors.push(`工序名称重复：${name}`);
    if (name) seen.add(name);
  });
  return errors;
}

export type CapabilityScope = "self_performed" | "outsourced" | "partner_supported" | "mixed";

export interface ProductCapabilityDeclaration {
  category_code: string;
  category_version: "v1";
  category_label: string;
  capability_scope: CapabilityScope;
  declaration_note: string;
  factory_profile_id: string | null;
  source_kind: "enterprise_declared";
  status: "draft" | "active" | "withdrawn";
}

export const CAPABILITY_DISCLAIMER = "企业自主申报，非 NOMI 认证";

/**
 * 企业可生产产品类型：独立能力声明。
 * 明确不包含 product_id 等产品档案字段；声明不会自动创建产品，也不写工厂工艺能力/产能。
 */
export function createCapabilityDeclaration(input: {
  category_code: string;
  category_label: string;
  capability_scope?: CapabilityScope;
  declaration_note?: string;
  factory_profile_id?: string | null;
}): ProductCapabilityDeclaration {
  return {
    category_code: input.category_code,
    category_version: "v1",
    category_label: input.category_label,
    capability_scope: input.capability_scope || "self_performed",
    declaration_note: (input.declaration_note || "").trim(),
    factory_profile_id: input.factory_profile_id || null,
    source_kind: "enterprise_declared",
    status: "draft",
  };
}

export const CAPABILITY_SCOPE_LABELS: Record<CapabilityScope, string> = {
  self_performed: "自行生产",
  outsourced: "外协生产",
  partner_supported: "合作方支持",
  mixed: "混合",
};

/* ------------------------------------------------------------------ *
 * 数据源选择层（原 product-taxonomy-client）
 *
 * 契约来源：PR #19 `docs/product/PRODUCT_TAXONOMY_API_CONTRACT_V1.md` §1
 *   GET /api/v1/workbench/product-categories?scheme_code=NOMI&scheme_version=v1
 *   → { scheme_code, scheme_version,
 *       items: [{ category_id, category_code, category_name, parent_id,
 *                 is_active, sort_order, ... }] }
 *
 * 两点必须照契约实现（曾经写错，已修正）：
 *   1. 路由在 `workbench/` 下；`apiFetch` 只拼 `/api/v1/`，因此这里必须带前缀。
 *   2. 响应是**扁平**列表，父子关系只由 `parent_id`（UUID）表达，没有
 *      `parent_code`；客户端要自行建 id→code 映射再构树，否则树会退化为平铺。
 *   3. 空 `items` 表示分类体系**尚未发布**，须显示 "taxonomy not published"，
 *      既不是加载失败、也不得回退本地样例。
 *
 * 网络/5xx 失败时**不静默**降级：返回 contract_fixture 数据源，并要求界面把
 * `notice` 显示给用户。禁止把 fixture 当作线上主数据。
 * ------------------------------------------------------------------ */

export const TAXONOMY_API_PATH = "workbench/product-categories?scheme_code=NOMI&scheme_version=v1";

export interface TaxonomyApiItem {
  category_id?: string;
  category_code?: string;
  category_name?: string;
  parent_code?: string | null;
  parent_id?: string | null;
  is_active?: boolean;
}

export interface TaxonomyLoadResult {
  source: CategorySourceKind;
  categories: NomiCategory[];
  notice: string;
  api_error?: string;
}

type Fetcher = (path: string, init?: RequestInit) => Promise<unknown>;

/**
 * 宽松映射：字段缺失或类型不符时返回 null，由调用方决定是否丢弃，不臆造节点。
 * 父节点优先取显式 `parent_code`（契约之外的兼容字段），否则用 `parent_id`
 * 经 `resolveParentId` 解析；解析不到或不认识一律视为根节点，不猜层级。
 */
export function mapApiCategory(
  raw: TaxonomyApiItem,
  resolveParentId?: (parentId: string) => string | null,
): NomiCategory | null {
  const code = (raw.category_code || "").trim();
  const name = (raw.category_name || "").trim();
  if (!code || !name) return null;
  const explicitParent = typeof raw.parent_code === "string" && raw.parent_code.trim()
    ? raw.parent_code.trim()
    : null;
  const parentId = typeof raw.parent_id === "string" && raw.parent_id.trim()
    ? raw.parent_id.trim()
    : null;
  const resolvedParent = parentId && resolveParentId ? resolveParentId(parentId) : null;
  const categoryId = (raw.category_id || "").trim();
  return {
    code,
    name,
    parent_code: explicitParent ?? resolvedParent ?? null,
    scheme_code: "NOMI",
    scheme_version: "v1",
    is_active: raw.is_active !== false,
    ...(categoryId ? { category_id: categoryId } : {}),
  };
}

/**
 * 契约 §1 的响应是扁平列表，父子关系只由 `parent_id` 表达。先建 id→code 映射，
 * 再逐条解析父节点，避免依赖后端返回顺序。
 */
export function mapApiCategories(items: TaxonomyApiItem[]): NomiCategory[] {
  const idToCode = new Map<string, string>();
  for (const item of items) {
    const id = (item.category_id || "").trim();
    const code = (item.category_code || "").trim();
    if (id && code) idToCode.set(id, code);
  }
  const resolveParentId = (parentId: string): string | null => idToCode.get(parentId.trim()) ?? null;
  return items
    .map((item) => mapApiCategory(item, resolveParentId))
    .filter((item): item is NomiCategory => item !== null);
}

export async function loadProductTaxonomy(fetcher: Fetcher): Promise<TaxonomyLoadResult> {
  try {
    const payload = await fetcher(TAXONOMY_API_PATH) as { items?: TaxonomyApiItem[] } | null;
    const categories = mapApiCategories(payload?.items || []);
    if (!categories.length) {
      // 契约 §1：空 items 是「尚未发布」，不是加载失败，更不能拿本地样例顶替。
      return {
        source: "not_published",
        categories: [],
        notice: "平台分类体系尚未发布（taxonomy not published）：接口返回空分类。请先在平台发布 NOMI v1 分类，本页不使用本地样例替代。",
        api_error: "empty_items",
      };
    }
    return { source: "api", categories, notice: "" };
  } catch (reason) {
    const apiError = reason instanceof Error ? reason.message : String(reason);
    return {
      source: "contract_fixture",
      categories: NOMI_TAXONOMY_FIXTURE,
      notice: "平台分类接口尚未就绪或不稳定，当前展示的是本地契约样例，不代表线上分类主数据。",
      api_error: apiError,
    };
  }
}
