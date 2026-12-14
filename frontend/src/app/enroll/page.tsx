"use client";

import {
  Alert, App as AntApp, Button, Col, Divider, Drawer, Empty, Input, List,
  Row, Select, Space, Spin, Steps, Table, Tag, Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useRouter } from "next/navigation";
import { apiErrorMessage, apiFetch, uploadToIntent } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { ProductCategorySelect } from "@/components/product-category-select";
import {
  NOMI_TAXONOMY_FIXTURE,
  TAXONOMY_SOURCE_LABEL,
  canPersistCategory,
  categoryPathLabel,
  loadProductTaxonomy,
  type CategorySourceKind,
  type NomiCategory,
} from "@/lib/product-taxonomy";
import { sanitizeRevisionProductRows } from "@/lib/product-save-payload";

type StepCode = "enterprise" | "factory" | "products" | "equipment_capacity" | "quality_qualification" | "site_media";
interface ApplicationSummary {
  id: string;
  application_kind: string;
  enterprise_id?: string | null;
  target_factory_profile_id?: string | null;
  status: string;
  current_revision_no: number;
  created_at: string;
  updated_at: string;
}
interface ApplicationStep {
  step_code: StepCode | "submit";
  step_status: string;
  draft_payload: Record<string, unknown>;
  updated_at: string;
}
interface ApplicationDetail extends ApplicationSummary { steps: ApplicationStep[]; }
interface Attachment {
  id: string;
  step_code: StepCode;
  file_name: string;
  detected_mime_type: string;
  file_size_bytes: number;
  sha256: string;
  attachment_status: string;
  scan_status: string;
  created_at: string;
}

const attachmentScanLabels: Record<string, string> = {
  pending: "安全扫描中",
  not_scanned: "等待扫描",
  clean: "扫描通过",
  infected: "发现安全风险",
  error: "扫描异常",
  unknown: "扫描状态未知",
};
const attachmentStatusLabels: Record<string, string> = {
  pending_validation: "待处理",
  available: "可用",
  quarantined: "隔离中",
  rejected: "不可用",
};
interface Revision {
  id: string;
  revision_no: number;
  payload: Record<string, unknown>;
  content_sha256: string;
  submitted_at: string;
}
interface ApplicationState {
  applicationId: string | null;
  detail: ApplicationDetail | null;
  attachments: Attachment[];
  loading: boolean;
  error: string;
}

const stepItems: { key: StepCode; title: string; description: string }[] = [
  { key: "enterprise", title: "企业资料", description: "主体信息" },
  { key: "factory", title: "工厂资料", description: "生产主体" },
  { key: "products", title: "产品目录", description: "产品与型号" },
  { key: "equipment_capacity", title: "设备与产能", description: "企业申报" },
  { key: "quality_qualification", title: "质量与资质", description: "管理体系" },
  { key: "site_media", title: "现场资料", description: "图片与文件" },
];
const textFields: Record<StepCode, { key: string; label: string; multiline?: boolean; placeholder?: string }[]> = {
  enterprise: [
    { key: "legal_name", label: "企业法定名称" },
    { key: "country_code", label: "国家/地区代码（两位）", placeholder: "例如 CN、SG、US" },
    { key: "registered_city", label: "注册城市" },
    { key: "registered_admin_area_1", label: "省/州/一级行政区" },
    { key: "website", label: "企业官网" },
    { key: "business_description", label: "主营业务介绍", multiline: true },
  ],
  factory: [
    { key: "profile_name", label: "工厂名称" },
    { key: "profile_description", label: "工厂简介", multiline: true },
    { key: "country_code", label: "国家/地区代码（两位）", placeholder: "例如 CN、SG、US" },
    { key: "admin_area_1", label: "省/州/一级行政区" },
    { key: "city", label: "所在城市" },
    { key: "admin_area_2", label: "区/县/二级行政区" },
    { key: "address_line", label: "生产地址" },
    { key: "postal_code", label: "邮政编码" },
    { key: "production_status", label: "生产状态（operating / temporarily_stopped / under_construction / closed / unknown）" },
    { key: "production_scope", label: "主要生产范围", multiline: true },
  ],
  products: [
    { key: "product_category_summary", label: "主要产品类别" },
    { key: "products_json", label: "产品清单（JSON 数组）", multiline: true, placeholder: '[{"product_name":"产品名称","category_name":"分类","material":"材质","brand_name":"品牌"}]' },
  ],
  equipment_capacity: [
    { key: "equipment_json", label: "设备登记（JSON 数组）", multiline: true, placeholder: '[{"equipment_name":"设备名称","brand":"品牌","model":"型号","quantity":1,"equipment_status":"in_use"}]' },
    { key: "capacity_records_json", label: "产能记录（JSON 数组）", multiline: true, placeholder: '[{"product_name":"产品","capacity_type":"monthly","quantity":1000,"quantity_unit":"pieces","period_type":"month"}]' },
  ],
  quality_qualification: [
    { key: "quality_description", label: "质量管理说明", multiline: true },
    { key: "qualifications_json", label: "资质/证书名称（JSON 数组）", multiline: true, placeholder: '["质量管理体系","产品认证"]' },
  ],
  site_media: [
    { key: "site_description", label: "生产场地与现场说明", multiline: true },
    { key: "site_photos_json", label: "现场图片说明（JSON 数组，可选）", multiline: true, placeholder: '["生产车间","仓储区域"]' },
  ],
};


export default function EnrollmentPage() {
  const { account, loading: authLoading, selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const router = useRouter();
  const [applications, setApplications] = useState<ApplicationSummary[]>([]);
  const [applicationsLoading, setApplicationsLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selectedIdRef = useRef<string | null>(null);
  const [appState, setAppState] = useState<ApplicationState>({
    applicationId: null, detail: null, attachments: [], loading: false, error: "",
  });
  const [activeStep, setActiveStep] = useState<StepCode>("enterprise");
  const [draftValues, setDraftValues] = useState<Record<string, string>>({});
  const [structuredDrafts, setStructuredDrafts] = useState<Record<string, Record<string, string>[]>>({});
  const [stepDraftCache, setStepDraftCache] = useState<Record<StepCode, { values: Record<string, string>; structured: Record<string, Record<string, string>[]> }>>({} as Record<StepCode, { values: Record<string, string>; structured: Record<string, Record<string, string>[]> }>);
  const [saving, setSaving] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [revisionsOpen, setRevisionsOpen] = useState(false);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [revisionLoading, setRevisionLoading] = useState(false);
  const [taxonomy, setTaxonomy] = useState<{ source: CategorySourceKind; categories: NomiCategory[]; notice: string }>({
    source: "contract_fixture",
    categories: NOMI_TAXONOMY_FIXTURE,
    notice: "正在读取平台分类接口…",
  });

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
    if (!authLoading && !account) router.replace("/login");
  }, [account, authLoading, router]);

  async function loadApplications() {
    const result = await apiFetch<{ items: ApplicationSummary[] }>("supplier-applications");
    setApplications(result.items || []);
  }

  useEffect(() => {
    let active = true;
    apiFetch<{ items: ApplicationSummary[] }>("supplier-applications")
      .then((result) => {
        if (active) {
          const items = result.items || [];
          setApplications(items);
          setApplicationsLoading(false);
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          message.error(apiErrorMessage(reason));
          setApplicationsLoading(false);
        }
      });
    return () => { active = false; };
  }, [message]);

  function rowsFromPayload(value: unknown): Record<string, string>[] {
    if (!Array.isArray(value)) return [];
    return value.map((item) => {
      if (typeof item === "string") return { value: item };
      if (!item || typeof item !== "object" || Array.isArray(item)) return { value: String(item ?? "") };
      return Object.fromEntries(Object.entries(item as Record<string, unknown>).map(([key, entry]) => [
        key,
        entry == null ? "" : typeof entry === "object" ? `__NOMI_JSON__${JSON.stringify(entry)}` : String(entry),
      ]));
    });
  }

  function hydrateDraft(step: StepCode, payload: Record<string, unknown>, force = false) {
    const cached = !force ? stepDraftCache[step] : undefined;
    if (cached) {
      setDraftValues(cached.values);
      setStructuredDrafts((current) => ({ ...current, ...cached.structured }));
      return;
    }
    const values: Record<string, string> = {};
    for (const field of textFields[step]) {
      if (field.key.endsWith("_json")) continue;
      const value = payload[field.key];
      values[field.key] = typeof value === "string" ? value : value == null ? "" : String(value);
    }
    const lists: Record<string, Record<string, string>[]> = {};
    if (step === "products") lists.products = rowsFromPayload(payload.products);
    if (step === "equipment_capacity") {
      lists.equipment = rowsFromPayload(payload.equipment);
      lists.capacity_records = rowsFromPayload(payload.capacity_records);
    }
    if (step === "quality_qualification") lists.qualifications = rowsFromPayload(payload.qualifications);
    if (step === "site_media") lists.site_photos = rowsFromPayload(payload.site_photos);
    setDraftValues(values);
    setStructuredDrafts((current) => ({ ...current, ...lists }));
  }

  function updateStructuredRow(listKey: string, index: number, patch: Record<string, string>) {
    setStructuredDrafts((current) => ({
      ...current,
      [listKey]: (current[listKey] || []).map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row),
    }));
  }

  function addStructuredRow(listKey: string, defaults: Record<string, string>) {
    setStructuredDrafts((current) => ({ ...current, [listKey]: [...(current[listKey] || []), defaults] }));
  }

  function removeStructuredRow(listKey: string, index: number) {
    setStructuredDrafts((current) => ({
      ...current,
      [listKey]: (current[listKey] || []).filter((_, rowIndex) => rowIndex !== index),
    }));
  }

  function renderStructuredList(
    title: string,
    listKey: string,
    fields: { key: string; label: string; type?: string; options?: { value: string; label: string }[] }[],
    defaults: Record<string, string>,
    custom?: Record<string, (row: Record<string, string>, patch: (value: Record<string, string>) => void, index: number) => ReactNode>,
  ) {
    const rows = structuredDrafts[listKey] || [];
    return (
      <section className="structured-list-editor">
        <div className="panel-toolbar">
          <Typography.Title level={5}>{title}</Typography.Title>
          <Button size="small" onClick={() => addStructuredRow(listKey, defaults)} disabled={!editable}>添加一项</Button>
        </div>
        {rows.map((row, index) => (
          <div className="structured-list-row" key={`${listKey}-${index}`}>
            <div className="panel-toolbar">
              <Typography.Text strong>{title} {index + 1}</Typography.Text>
              <Button type="link" danger size="small" disabled={!editable} onClick={() => removeStructuredRow(listKey, index)}>删除</Button>
            </div>
            <Row gutter={[12, 8]}>
              {fields.map((field) => {
                const customField = custom?.[field.key];
                return (
                  <Col xs={24} md={customField ? 24 : 12} key={field.key}>
                    {customField ? customField(row, (value) => updateStructuredRow(listKey, index, value), index) : (
                      <div className="invite-field">
                        <Typography.Text>{field.label}</Typography.Text>
                        {field.options ? (
                          <Select
                            style={{ width: "100%" }}
                            value={row[field.key] || undefined}
                            options={field.options}
                            onChange={(value) => updateStructuredRow(listKey, index, { [field.key]: value })}
                            disabled={!editable}
                          />
                        ) : (
                          <Input
                            type={field.type || "text"}
                            value={row[field.key] || ""}
                            onChange={(event) => updateStructuredRow(listKey, index, { [field.key]: event.target.value })}
                            disabled={!editable}
                          />
                        )}
                      </div>
                    )}
                  </Col>
                );
              })}
            </Row>
          </div>
        ))}
        {!rows.length && <Typography.Text type="secondary">暂无记录，可按需添加。</Typography.Text>}
      </section>
    );
  }

  async function selectApplication(applicationId: string, preserveDrafts = false) {
    selectedIdRef.current = applicationId;
    setSelectedId(applicationId);
    if (!preserveDrafts) {
      setStructuredDrafts({});
      setStepDraftCache({} as Record<StepCode, { values: Record<string, string>; structured: Record<string, Record<string, string>[]> }>);
      setActiveStep("enterprise");
    }
    setAppState({ applicationId, detail: null, attachments: [], loading: true, error: "" });
    try {
      const [detail, attachments] = await Promise.all([
        apiFetch<ApplicationDetail>(`supplier-applications/${applicationId}`),
        apiFetch<{ items: Attachment[] }>(`supplier-applications/${applicationId}/attachments`),
      ]);
      if (selectedIdRef.current !== applicationId) return;
      setAppState({ applicationId, detail, attachments: attachments.items || [], loading: false, error: "" });
      const next = stepItems.find((item) => detail.steps.find((step) => step.step_code === item.key)?.step_status !== "complete");
      const step = next?.key || "enterprise";
      setActiveStep(step);
      const saved = detail.steps.find((item) => item.step_code === step);
      hydrateDraft(step, saved?.draft_payload || {}, !preserveDrafts);
    } catch (reason) {
      if (selectedIdRef.current === applicationId) {
        setAppState({ applicationId, detail: null, attachments: [], loading: false, error: apiErrorMessage(reason) });
      }
    }
  }

  async function createApplication() {
    try {
      const application = await apiFetch<ApplicationSummary>("supplier-applications", {
        method: "POST",
        body: JSON.stringify({ application_kind: "new_supplier", enterprise_id: selectedEnterpriseId || null }),
      });
      await loadApplications();
      await selectApplication(application.id);
      message.success("已创建供应商入库申请");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  function changeStep(step: StepCode) {
    setStepDraftCache((current) => ({
      ...current,
      [activeStep]: {
        values: draftValues,
        structured: Object.fromEntries(
          Object.entries(structuredDrafts).filter(([key]) =>
            (activeStep === "products" && key === "products")
            || (activeStep === "equipment_capacity" && ["equipment", "capacity_records"].includes(key))
            || (activeStep === "quality_qualification" && key === "qualifications")
            || (activeStep === "site_media" && key === "site_photos"),
          ),
        ),
      },
    }));
    setActiveStep(step);
    const cached = stepDraftCache[step];
    if (cached) {
      setDraftValues(cached.values);
      setStructuredDrafts((current) => ({ ...current, ...cached.structured }));
    } else {
      const saved = appState.detail?.steps.find((item) => item.step_code === step);
      hydrateDraft(step, saved?.draft_payload || {}, true);
    }
    setSelectedFile(null);
  }

  function buildPayload(): Record<string, unknown> {
    const payload: Record<string, unknown> = {};
    for (const field of textFields[activeStep]) {
      if (!field.key.endsWith("_json")) {
        const value = draftValues[field.key]?.trim();
        if (value) payload[field.key] = value;
      }
    }
    const cleanRows = (listKey: string, requiredField: string) => (structuredDrafts[listKey] || [])
      .filter((row) => Boolean(row[requiredField]?.trim()))
      .map((row) => Object.fromEntries(Object.entries(row).map(([key, value]) => {
        if (value.startsWith("__NOMI_JSON__")) return [key, JSON.parse(value.slice("__NOMI_JSON__".length))];
        if (["quantity"].includes(key)) return [key, value.trim() ? Number(value) : null];
        return [key, value.trim() || null];
      })));
    if (activeStep === "products") {
      const rows = cleanRows("products", "product_name");
      if (canPersistCategory(taxonomy.source)) {
        payload.products = rows;
      } else {
        /**
         * 硬门禁（UI-RV-04）：契约样例/未发布分类的 code 与 version 不得进入申请 revision 快照，
         * 否则复审方会误以为平台已发布该编码。
         *
         * 名称清洗**不按黑名单**：企业自定义分类可能就叫「家具」「家居与收纳用品」，
         * 名称匹配会误删合法企业文本。改由 `sanitizeRevisionProductRows` 按来源判定 ——
         * 只有带 NOMI `category_code` 的行（名称来自选择器）才连带清除路径快照。
         */
        payload.products = sanitizeRevisionProductRows(rows);
      }
    }
    if (activeStep === "equipment_capacity") {
      payload.equipment = cleanRows("equipment", "equipment_name");
      payload.capacity_records = cleanRows("capacity_records", "quantity");
    }
    if (activeStep === "quality_qualification") {
      payload.qualifications = (structuredDrafts.qualifications || []).map((row) => row.value?.trim()).filter(Boolean);
    }
    if (activeStep === "site_media") {
      payload.site_photos = (structuredDrafts.site_photos || []).map((row) => row.value?.trim()).filter(Boolean);
    }
    return payload;
  }

  async function saveStep(stepStatus: "in_progress" | "complete") {
    if (!selectedId) return;
    let payload: Record<string, unknown>;
    try {
      payload = buildPayload();
    } catch {
      message.error("资料字段格式不正确，请检查必填名称、数量和单位。");
      return;
    }
    if (stepStatus === "complete" && activeStep === "products") {
      const products = (structuredDrafts.products || []).filter((row) => row.product_name?.trim());
      if (!products.length || products.some((row) => !row.production_factory_name?.trim())) {
        message.warning("请至少添加一个产品，并填写该产品的实际生产工厂");
        return;
      }
    }
    if (stepStatus === "complete" && activeStep === "equipment_capacity") {
      const equipment = structuredDrafts.equipment || [];
      const capacity = structuredDrafts.capacity_records || [];
      if (!equipment.some((row) => row.equipment_name?.trim()) && !capacity.some((row) => row.quantity?.trim())) {
        message.warning("请至少登记一项设备或一条产能记录");
        return;
      }
      if (equipment.some((row) => row.equipment_name?.trim() && (!row.equipment_category?.trim() || !row.quantity?.trim() || !Number.isFinite(Number(row.quantity)) || Number(row.quantity) <= 0))) {
        message.warning("设备类别、名称必填，设备数量必须是大于零的数字");
        return;
      }
      if (capacity.some((row) => row.quantity?.trim() && (!Number.isFinite(Number(row.quantity)) || Number(row.quantity) < 0 || !row.quantity_unit?.trim() || !row.period_type?.trim() || !row.statistic_date?.trim()))) {
        message.warning("产能记录请填写有效数量、单位、周期和统计日期");
        return;
      }
    }
    setStepDraftCache((current) => ({
      ...current,
      [activeStep]: {
        values: draftValues,
        structured: Object.fromEntries(
          Object.entries(structuredDrafts).filter(([key]) =>
            (activeStep === "products" && key === "products")
            || (activeStep === "equipment_capacity" && ["equipment", "capacity_records"].includes(key))
            || (activeStep === "quality_qualification" && key === "qualifications")
            || (activeStep === "site_media" && key === "site_photos"),
          ),
        ),
      },
    }));
    setSaving(true);
    try {
      await apiFetch(`supplier-applications/${selectedId}/steps/${activeStep}`, {
        method: "PUT",
        body: JSON.stringify({ payload, step_status: stepStatus }),
      });
      await selectApplication(selectedId, true);
      message.success(stepStatus === "complete" ? "该步骤已标记完成" : "草稿已保存");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  async function uploadAttachment() {
    if (!selectedId || !selectedFile) return;
    const mimeType = selectedFile.type;
    if (!["application/pdf", "image/jpeg", "image/png"].includes(mimeType)) {
      message.error("仅支持 PDF、JPEG、PNG 文件");
      return;
    }
    if (selectedFile.size > 20 * 1024 * 1024) {
      message.error("文件不能超过 20 MB");
      return;
    }
    setUploading(true);
    try {
      const intent = await apiFetch<{ upload_path: string; upload_token: string }>(
        `supplier-applications/${selectedId}/upload-intents`,
        {
          method: "POST",
          body: JSON.stringify({
            step_code: activeStep,
            filename: selectedFile.name,
            mime_type: mimeType,
            size_bytes: selectedFile.size,
          }),
        },
      );
      await uploadToIntent(intent.upload_path, intent.upload_token, selectedFile);
      const attachments = await apiFetch<{ items: Attachment[] }>(`supplier-applications/${selectedId}/attachments`);
      setAppState((current) => current.applicationId === selectedId
        ? { ...current, attachments: attachments.items || [] }
        : current);
      setSelectedFile(null);
      message.success("附件已上传，等待安全扫描");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setUploading(false);
    }
  }

  async function submitApplication() {
    if (!selectedId) return;
    setSaving(true);
    try {
      await apiFetch(`supplier-applications/${selectedId}/submit`, { method: "POST" });
      await loadApplications();
      await selectApplication(selectedId);
      message.success("申请已提交，已生成不可变版本快照");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  async function openRevisions() {
    if (!selectedId) return;
    setRevisionsOpen(true);
    setRevisionLoading(true);
    try {
      const result = await apiFetch<{ items: Revision[] }>(`supplier-applications/${selectedId}/revisions`);
      setRevisions(result.items || []);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setRevisionLoading(false);
    }
  }

  const selectedApplication = applications.find((item) => item.id === selectedId);
  const currentOrganization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canCreate = !selectedEnterpriseId || ["owner", "admin", "editor"].includes(currentOrganization?.membership_role || "viewer");
  const currentDetail = appState.applicationId === selectedId ? appState.detail : null;
  const currentStep = currentDetail?.steps.find((step) => step.step_code === activeStep);
  const editable = selectedApplication ? ["draft", "supplement_required"].includes(selectedApplication.status) : false;
  const completedCount = stepItems.filter((item) =>
    currentDetail?.steps.find((step) => step.step_code === item.key)?.step_status === "complete",
  ).length;
  const currentAttachments = appState.applicationId === selectedId
    ? appState.attachments.filter((item) => item.step_code === activeStep)
    : [];
  const stepIndex = stepItems.findIndex((item) => item.key === activeStep);

  const applicationColumns: ColumnsType<ApplicationSummary> = [
    { title: "申请类型", dataIndex: "application_kind", key: "application_kind", render: (value: string) => value === "new_supplier" ? "新供应商入库" : "现有工厂入库" },
    { title: "状态", dataIndex: "status", key: "status", render: (value: string) => <Tag>{value}</Tag> },
    { title: "版本", dataIndex: "current_revision_no", key: "current_revision_no" },
    { title: "更新时间", dataIndex: "updated_at", key: "updated_at", render: (value: string) => new Date(value).toLocaleString() },
    { title: "操作", key: "action", render: (_, row) => <Button type="link" onClick={() => void selectApplication(row.id)}>打开申请</Button> },
  ];

  if (authLoading || !account) return <div className="auth-screen"><Spin size="large" /></div>;

  return (
    <div className="enrollment-page">
      <header className="enrollment-topbar">
        <div className="brand"><div className="brand-mark">N</div><div><div className="brand-name">NOMI</div><div className="brand-sub">SUPPLIER NETWORK</div></div></div>
        <Space><Button type="link" onClick={() => router.push("/workbench")}>返回工作台</Button></Space>
      </header>
      <main className="enrollment-content">
        <div className="page-heading">
          <div>
            <Typography.Title level={2}>供应商入库申请</Typography.Title>
            <Typography.Paragraph>由企业自主申报主体、工厂、产品、设备、产能与质量资料。提交后由平台审核。</Typography.Paragraph>
          </div>
          <Button type="primary" disabled={!canCreate} onClick={() => void createApplication()}>新建申请</Button>
        </div>
        <Alert type="info" showIcon message="企业自主申报说明" description="NOMI 收集和管理企业提交的资料及附件，不代表平台已完成现场核验、认证或第三方检验。资料提交后将形成带版本号和 SHA-256 摘要的申请快照。" />
        <div className="content-panel enrollment-list">
          <div className="panel-toolbar"><strong>我的申请</strong><span className="page-note">共 {applications.length} 项</span></div>
          <Table rowKey="id" columns={applicationColumns} dataSource={applications} loading={applicationsLoading} pagination={{ pageSize: 5 }} scroll={{ x: 720 }} />
        </div>

        {selectedId && (
          <div className="content-panel enrollment-editor">
            <div className="panel-toolbar">
              <div><strong>申请资料填写</strong><div className="page-note">{selectedId} · {selectedApplication?.status || "加载中"}</div></div>
              <Space>
                <Button onClick={() => void openRevisions()}>修订历史</Button>
                {editable && <Button type="primary" disabled={appState.loading || appState.applicationId !== selectedId || completedCount !== stepItems.length} loading={saving} onClick={() => void submitApplication()}>提交申请</Button>}
              </Space>
            </div>
            {appState.error && <Alert type="error" showIcon message={appState.error} />}
            {appState.loading ? <div className="panel-body"><Spin /></div> : appState.detail ? (
              <>
                <div className="panel-body">
                  <div className="enrollment-progress">
                    <Typography.Text strong>步骤完成情况：{completedCount} / {stepItems.length}</Typography.Text>
                    <Steps current={stepIndex} size="small" items={stepItems.map((item) => ({
                      title: item.title,
                      status: appState.detail?.steps.find((step) => step.step_code === item.key)?.step_status === "complete" ? "finish" : undefined,
                    }))} onChange={(index) => changeStep(stepItems[index].key)} />
                  </div>
                  <Divider />
                  <div className="page-heading compact-heading">
                    <div><Typography.Title level={4}>{stepItems[stepIndex]?.title}</Typography.Title><Typography.Text type="secondary">{stepItems[stepIndex]?.description}</Typography.Text></div>
                    <Tag color={currentStep?.step_status === "complete" ? "success" : "default"}>{currentStep?.step_status || "empty"}</Tag>
                  </div>
                  {!editable && <Alert type="warning" showIcon message="当前申请已提交或已结束，资料只读。" />}
                  <Row gutter={[16, 12]}>
                    {textFields[activeStep].filter((field) => !field.key.endsWith("_json")).map((field) => (
                      <Col xs={24} md={field.multiline ? 24 : 12} key={field.key}>
                        <div className="invite-field">
                          <Typography.Text strong>{field.label}</Typography.Text>
                          {field.multiline ? (
                            <Input.TextArea
                              rows={field.key.endsWith("_json") ? 7 : 4}
                              value={draftValues[field.key] || ""}
                              onChange={(event) => setDraftValues((current) => ({ ...current, [field.key]: event.target.value }))}
                              placeholder={field.placeholder}
                              disabled={!editable}
                            />
                          ) : (
                            <Input
                              value={draftValues[field.key] || ""}
                              onChange={(event) => setDraftValues((current) => ({ ...current, [field.key]: event.target.value }))}
                              placeholder={field.placeholder}
                              disabled={!editable}
                            />
                          )}
                        </div>
                      </Col>
                    ))}
                  </Row>
                  {activeStep === "products" && <>
                    {taxonomy.source !== "api" && (
                      <Alert type="warning" showIcon
                        message={`分类数据源：${TAXONOMY_SOURCE_LABEL[taxonomy.source]}`}
                        description={taxonomy.notice} />
                    )}
                    {renderStructuredList("产品", "products", [
                      { key: "product_name", label: "产品名称（必填）" },
                      { key: "category_name", label: "产品分类" },
                      { key: "material", label: "材质" },
                      { key: "brand_name", label: "品牌" },
                      { key: "production_factory_name", label: "实际生产工厂" },
                    ], { product_name: "", category_code: "", category_name: "", category_version: "", material: "", brand_name: "", production_factory_name: "" }, {
                      category_name: (row, patch, index) => (
                        <div className="invite-field">
                          <ProductCategorySelect
                            categories={taxonomy.categories}
                            value={row.category_code || null}
                            onChange={(code) => patch({
                              category_code: code || "",
                              category_name: code ? categoryPathLabel(code, taxonomy.categories) : "",
                              category_version: code ? "v1" : "",
                            })}
                            legacyValue={row.category_code ? "" : row.category_name}
                            onLegacyChange={(value) => patch({ category_name: value, category_code: "", category_version: "" })}
                            disabled={!editable}
                            sourceLabel={TAXONOMY_SOURCE_LABEL[taxonomy.source]}
                            source={taxonomy.source}
                            idPrefix={`enroll-category-${index}`}
                          />
                        </div>
                      ),
                    })}
                    <Typography.Paragraph className="page-note">
                      分类代码、分类版本与分类名称快照随申请一起冻结，不随平台分类后续更新而变化；申请快照不会自动创建正式产品档案。
                    </Typography.Paragraph>
                  </>}
                  {activeStep === "equipment_capacity" && <>
                    {renderStructuredList("设备登记", "equipment", [
                      { key: "equipment_category", label: "设备类别（必填）" },
                      { key: "equipment_name", label: "设备名称（必填）" },
                      { key: "brand", label: "品牌" },
                      { key: "model", label: "型号" },
                      { key: "quantity", label: "数量", type: "number" },
                      { key: "equipment_status", label: "使用状态", options: [
                        { value: "in_use", label: "使用中" }, { value: "idle", label: "闲置" },
                        { value: "stopped", label: "停用" }, { value: "unknown", label: "未知" },
                      ] },
                      { key: "equipment_source", label: "设备来源", options: [
                        { value: "owned", label: "自有" }, { value: "leased", label: "租赁" },
                        { value: "partner_provided", label: "合作方提供" }, { value: "unknown", label: "未知" },
                      ] },
                    ], { equipment_category: "", equipment_name: "", brand: "", model: "", quantity: "1", equipment_status: "unknown", equipment_source: "unknown" })}
                    {renderStructuredList("产能记录", "capacity_records", [
                      { key: "product_name", label: "对应产品" },
                      { key: "capacity_type", label: "记录类型", options: [
                        { value: "normal", label: "常规产能" }, { value: "actual_output", label: "实际产量" },
                      ] },
                      { key: "quantity", label: "数量", type: "number" },
                      { key: "quantity_unit", label: "单位" },
                      { key: "period_type", label: "周期", options: [
                        { value: "day", label: "每日" }, { value: "month", label: "每月" },
                        { value: "year", label: "每年" }, { value: "period", label: "自定义周期" },
                      ] },
                      { key: "period_start", label: "周期开始日期", type: "date" },
                      { key: "period_end", label: "周期结束日期", type: "date" },
                      { key: "statistic_date", label: "统计日期", type: "date" },
                    ], { product_name: "", capacity_type: "normal", quantity: "", quantity_unit: "件", period_type: "month", period_start: "", period_end: "", statistic_date: "" })}
                  </>}
                  {activeStep === "quality_qualification" && renderStructuredList("质量资质", "qualifications", [
                    { key: "value", label: "资质/证书名称" },
                  ], { value: "" })}
                  {activeStep === "site_media" && renderStructuredList("现场图片说明", "site_photos", [
                    { key: "value", label: "图片说明（图片文件请在下方上传）" },
                  ], { value: "" })}
                  <Divider />
                  <section className="attachment-guide" aria-labelledby="attachment-guide-title">
                    <div className="panel-toolbar">
                      <div>
                        <Typography.Title level={5} id="attachment-guide-title">本步骤可以上传哪些材料？</Typography.Title>
                        <Typography.Text type="secondary">下面是材料示例，帮助您了解可以提供什么，不要求每一项都上传。暂时没有的材料可以先跳过，按实际情况填写。</Typography.Text>
                      </div>
                    </div>
                    <Row gutter={[12, 8]}>
                      {((
                        {
                          enterprise: [
                            ["营业执照 / 企业注册证明", "用于说明企业登记主体及法定名称。"],
                            ["企业登记信息页或官方登记摘录", "如所在国家或地区不使用营业执照，可提供当地等效文件。"],
                          ],
                          factory: [
                            ["工厂外观与厂区照片", "帮助了解工厂位置、厂区及建筑外观。"],
                            ["厂房产权或租赁证明（如有）", "用于补充说明生产场地的使用情况。"],
                            ["生产地址相关资料", "如有，可提供能对应到申报生产地址的材料。"],
                          ],
                          products: [
                            ["产品照片", "建议提供清晰的实物图、不同角度或细节图。"],
                            ["产品目录 / 说明书", "用于了解产品用途、型号和基本信息。"],
                            ["规格参数表 / 物料说明", "可提供尺寸、材质、工艺等参数资料。"],
                          ],
                          equipment_capacity: [
                            ["生产设备照片", "建议拍摄设备整体外观，便于对应设备登记信息。"],
                            ["设备铭牌照片", "尽量拍清设备名称、品牌、型号等铭牌信息。"],
                            ["设备清单 / 产能记录", "可提供企业内部设备清单或有统计周期的产能记录。"],
                          ],
                          quality_qualification: [
                            ["质量管理体系证书", "例如 ISO 9001 等；如有请提供证书完整页面。"],
                            ["产品认证 / 检测报告", "提供与所申报产品相关的证书或检测报告。"],
                            ["其他质量管理文件", "例如检验流程、质量控制说明等。"],
                          ],
                          site_media: [
                            ["生产车间照片", "建议展示真实生产区域及主要工序。"],
                            ["生产线 / 设备运行照片", "帮助了解现场生产环境和设备配置。"],
                            ["仓库 / 成品区域照片", "可展示原材料、半成品或成品存放区域。"],
                          ],
                        } as Record<StepCode, [string, string][]>
                      )[activeStep]).map(([name, description]) => (
                        <Col xs={24} md={12} key={name}>
                          <div className="attachment-guide-item">
                            <Typography.Text strong>{name}</Typography.Text>
                            <div><Typography.Text type="secondary">{description}</Typography.Text></div>
                          </div>
                        </Col>
                      ))}
                    </Row>
                    <Alert
                      type="info"
                      showIcon
                      message="材料提交说明"
                      description="请只上传真实、清晰且与本次申请相关的材料。暂时没有的项目可跳过，后续如需补充可再提交。上传材料仅作为企业申报资料，不代表 NOMI 已完成真实性核验、现场核查、认证或第三方检验。"
                    />
                  </section>
                  <div className="attachment-toolbar">
                    <div>
                      <Typography.Title level={5}>本步骤附件</Typography.Title>
                      <Typography.Text type="secondary">支持 PDF、JPG、PNG，单个文件最大 20 MB；暂不支持视频。上传后先进行安全扫描，扫描通过且文件可用后才能下载。</Typography.Text>
                    </div>
                    {editable && <Space><input className="file-input" type="file" accept=".pdf,image/jpeg,image/png" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} /><Button disabled={!selectedFile} loading={uploading} onClick={() => void uploadAttachment()}>上传附件</Button></Space>}
                  </div>
                  <List
                    size="small"
                    dataSource={currentAttachments}
                    locale={{ emptyText: "本步骤尚无附件" }}
                    renderItem={(attachment) => (
                      <List.Item actions={attachment.scan_status === "clean" && attachment.attachment_status === "available" ? [
                        <a key="download" href={`/api/backend/supplier-applications/${selectedId}/attachments/${attachment.id}/download`}>下载</a>,
                      ] : []}>
                        <List.Item.Meta
                          title={<Space><strong>{attachment.file_name}</strong><Tag color={attachment.scan_status === "clean" ? "success" : ["infected", "error"].includes(attachment.scan_status) ? "error" : "processing"}>{attachmentScanLabels[attachment.scan_status] || attachmentScanLabels.unknown}</Tag><Tag>{attachmentStatusLabels[attachment.attachment_status] || "状态处理中"}</Tag></Space>}
                          description={`${attachment.detected_mime_type} · ${(attachment.file_size_bytes / 1024).toFixed(1)} KB · ${new Date(attachment.created_at).toLocaleString()}`}
                        />
                      </List.Item>
                    )}
                  />
                  <Divider />
                  <Space>
                    <Button disabled={!editable} loading={saving} onClick={() => void saveStep("in_progress")}>保存草稿</Button>
                    <Button type="primary" disabled={!editable} loading={saving} onClick={() => void saveStep("complete")}>保存并标记完成</Button>
                  </Space>
                </div>
              </>
            ) : <Empty description="无法读取申请详情" />}
          </div>
        )}
      </main>
      <Drawer title="申请修订历史" open={revisionsOpen} onClose={() => setRevisionsOpen(false)} width={680}>
        {revisionLoading ? <Spin /> : (
          <List
            dataSource={revisions}
            locale={{ emptyText: "暂无已提交版本" }}
            renderItem={(revision) => (
              <List.Item>
                <List.Item.Meta
                  title={<strong>版本 {revision.revision_no}</strong>}
                  description={<><div>{new Date(revision.submitted_at).toLocaleString()}</div><div className="hash-text">{revision.content_sha256}</div></>}
                />
              </List.Item>
            )}
          />
        )}
      </Drawer>
    </div>
  );
}
