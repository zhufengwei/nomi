"use client";

import {
  Alert, Button, Descriptions, Drawer, Input, List, Modal, Select, Space, Spin, Table, Tag, Typography,
} from "antd";
import { App as AntApp } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch, uploadToIntent } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface FileRow {
  file_asset_id: string;
  original_name: string;
  mime_type: string;
  byte_size: number;
  visibility: string;
  version_count: number;
  attachment_status?: string | null;
  scan_status?: string | null;
  is_owner?: boolean;
  uploaded_by?: string | null;
  created_at: string;
}
interface FileVersion {
  file_asset_version_id: string;
  version_no: number;
  sha256: string;
  byte_size: number;
  original_name?: string | null;
  detected_mime_type?: string | null;
  attachment_status?: string | null;
  scan_status?: string | null;
  created_at: string;
}
interface FileRelation {
  relation_id: string;
  relation_type: string;
  enterprise_id?: string | null;
  factory_profile_id?: string | null;
  product_id?: string | null;
  enterprise_name?: string | null;
  factory_name?: string | null;
  product_name?: string | null;
  created_at: string;
}
interface FileDetail extends FileRow {
  sha256: string;
  archived_at?: string | null;
  is_owner?: boolean;
  versions: FileVersion[];
  relations: FileRelation[];
}
interface FileState {
  enterpriseId: string | null;
  items: FileRow[];
  total: number;
  loading: boolean;
  error: string;
}
interface FactoryOption { factory_id: string; profile_name: string; }
interface ProductOption { product_id: string; product_name: string; }

type StepCode = "enterprise" | "factory" | "products" | "equipment_capacity" | "quality_qualification" | "site_media";
type RelationType = "enterprise_document" | "factory_document" | "product_document";

function fileStatus(row: { attachment_status?: string | null; scan_status?: string | null }, lang: "zh" | "en"): { label: string; color: string } {
  const zh = lang === "zh";
  if (row.attachment_status === "quarantined") return { label: zh ? "已隔离" : "Quarantined", color: "error" };
  if (row.attachment_status === "rejected") return { label: zh ? "已拒绝" : "Rejected", color: "error" };
  if (row.attachment_status === "pending_validation") return { label: zh ? "待验证" : "Pending validation", color: "warning" };
  switch (row.scan_status) {
    case "clean": return { label: zh ? "扫描通过" : "Clean", color: "success" };
    case "pending": return { label: zh ? "扫描中" : "Scanning", color: "processing" };
    case "infected": return { label: zh ? "发现威胁" : "Infected", color: "error" };
    case "error": return { label: zh ? "扫描失败" : "Scan error", color: "error" };
    case "not_scanned": return { label: zh ? "未扫描" : "Not scanned", color: "default" };
    default: return { label: zh ? "状态未知" : "Unknown", color: "default" };
  }
}

export default function FilesPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const router = useRouter();
  const [lang, setLang] = useState<"zh" | "en">("zh");
  const l = (zh: string, en: string) => lang === "zh" ? zh : en;
  const [state, setState] = useState<FileState>({ enterpriseId: null, items: [], total: 0, loading: false, error: "" });
  const [selectedAssetId, setSelectedAssetId] = useState<string | null>(null);
  const [detailState, setDetailState] = useState<{
    enterpriseId: string | null; assetId: string | null; detail: FileDetail | null; loading: boolean; error: string;
  }>({ enterpriseId: null, assetId: null, detail: null, loading: false, error: "" });
  const [queryInput, setQueryInput] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [scanFilter, setScanFilter] = useState("");
  const [attachmentFilter, setAttachmentFilter] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadContextEnterpriseId, setUploadContextEnterpriseId] = useState<string | null>(null);
  const [stepCode, setStepCode] = useState<StepCode>("site_media");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [versionUploadOpen, setVersionUploadOpen] = useState(false);
  const [versionFile, setVersionFile] = useState<File | null>(null);
  const [uploadingVersion, setUploadingVersion] = useState(false);

  const [factories, setFactories] = useState<FactoryOption[]>([]);
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [relationType, setRelationType] = useState<RelationType>("enterprise_document");
  const [relationTarget, setRelationTarget] = useState<string>();
  const [visibilityState, setVisibilityState] = useState<{ enterpriseId: string | null; assetId: string | null; value: "private" | "restricted" | "shared" }>({ enterpriseId: null, assetId: null, value: "private" });
  const visibility = visibilityState.enterpriseId === selectedEnterpriseId && visibilityState.assetId === selectedAssetId
    ? visibilityState.value
    : "private";
  const [saving, setSaving] = useState(false);

  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canManageVisibility = organization?.membership_role === "owner" || organization?.membership_role === "admin";
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");

  function filesPath(
    enterpriseId: string,
    pageNo: number,
    query: string,
    scan: string,
    attachment: string,
  ) {
    const params = new URLSearchParams({
      enterprise_id: enterpriseId,
      limit: String(pageSize),
      offset: String((pageNo - 1) * pageSize),
    });
    if (query.trim()) params.set("q", query.trim());
    if (scan) params.set("scan_status", scan);
    if (attachment) params.set("attachment_status", attachment);
    return `workbench/files?${params.toString()}`;
  }

  async function loadFiles(enterpriseId: string) {
    setState((current) => ({ ...current, enterpriseId, loading: true, error: "" }));
    try {
      const data = await apiFetch<{ items: FileRow[]; total: number }>(
        filesPath(enterpriseId, page, appliedQuery, scanFilter, attachmentFilter),
      );
      setState({ enterpriseId, items: data.items || [], total: data.total || 0, loading: false, error: "" });
    } catch (reason) {
      setState({ enterpriseId, items: [], total: 0, loading: false, error: apiErrorMessage(reason) });
    }
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    setState((current) => ({ ...current, enterpriseId: selectedEnterpriseId, loading: true, error: "" }));
    apiFetch<{ items: FileRow[]; total: number }>(
      filesPath(selectedEnterpriseId, page, appliedQuery, scanFilter, attachmentFilter),
    )
      .then((data) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: data.items || [], total: data.total || 0, loading: false, error: "" });
      })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], total: 0, loading: false, error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId, page, appliedQuery, scanFilter, attachmentFilter]);

  async function openFile(assetId: string) {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setSelectedAssetId(assetId);
    setDetailState({ enterpriseId, assetId, detail: null, loading: true, error: "" });
    try {
      const [detail, factoryData, productData] = await Promise.all([
        apiFetch<FileDetail>(`workbench/files/${assetId}?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: FactoryOption[] }>(`workbench/factories?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: ProductOption[] }>(`workbench/products?enterprise_id=${encodeURIComponent(enterpriseId)}`),
      ]);
      setFactories(factoryData.items || []);
      setProducts(productData.items || []);
      setVisibilityState({ enterpriseId, assetId, value: detail.visibility === "restricted" ? "restricted" : detail.visibility === "shared" ? "shared" : "private" });
      setDetailState((current) => current.enterpriseId === enterpriseId && current.assetId === assetId
        ? { enterpriseId, assetId, detail, loading: false, error: "" }
        : current);
    } catch (reason) {
      setDetailState((current) => current.enterpriseId === enterpriseId && current.assetId === assetId
        ? { ...current, loading: false, error: apiErrorMessage(reason) }
        : current);
    }
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    const assetId = new URLSearchParams(window.location.search).get("asset_id");
    if (assetId) void openFile(assetId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedEnterpriseId]);

  useEffect(() => {
    if (window.localStorage.getItem("nomi-language") === "en") {
      const timer = window.setTimeout(() => setLang("en"), 0);
      return () => window.clearTimeout(timer);
    }
  }, []);

  function changeLanguage(next: "zh" | "en") {
    setLang(next);
    window.localStorage.setItem("nomi-language", next);
  }

  function openUpload() {
    if (!selectedEnterpriseId) return;
    setUploadContextEnterpriseId(selectedEnterpriseId);
    setSelectedFile(null);
    setUploadOpen(true);
  }

  async function submitUpload() {
    if (!selectedEnterpriseId || uploadContextEnterpriseId !== selectedEnterpriseId || !selectedFile) {
      message.warning("请选择文件");
      return;
    }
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
      const intent = await apiFetch<{ upload_path: string; upload_token: string }>("workbench/files/upload-intents", {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          step_code: stepCode,
          filename: selectedFile.name,
          mime_type: mimeType,
          size_bytes: selectedFile.size,
        }),
      });
      await uploadToIntent(intent.upload_path, intent.upload_token, selectedFile);
      setUploadOpen(false);
      setUploadContextEnterpriseId(null);
      setSelectedFile(null);
      await loadFiles(selectedEnterpriseId);
      message.success("文件已上传，正在等待安全扫描；扫描 clean 后才可下载");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setUploading(false);
    }
  }

  function openVersionUpload() {
    setVersionFile(null);
    setVersionUploadOpen(true);
  }

  async function submitVersionUpload() {
    if (!selectedEnterpriseId || !selectedAssetId || !versionFile) {
      message.warning("请选择文件");
      return;
    }
    const mimeType = versionFile.type;
    if (!["application/pdf", "image/jpeg", "image/png"].includes(mimeType)) {
      message.error("仅支持 PDF、JPEG、PNG 文件");
      return;
    }
    if (versionFile.size > 20 * 1024 * 1024) {
      message.error("文件不能超过 20 MB");
      return;
    }
    setUploadingVersion(true);
    try {
      const intent = await apiFetch<{ upload_path: string; upload_token: string }>(
        `workbench/files/${selectedAssetId}/versions/upload-intents`,
        {
          method: "POST",
          body: JSON.stringify({
            enterprise_id: selectedEnterpriseId,
            filename: versionFile.name,
            mime_type: mimeType,
            size_bytes: versionFile.size,
          }),
        },
      );
      await uploadToIntent(intent.upload_path, intent.upload_token, versionFile);
      setVersionUploadOpen(false);
      setVersionFile(null);
      await Promise.all([loadFiles(selectedEnterpriseId), openFile(selectedAssetId)]);
      message.success("新版本已上传，正在等待安全扫描；扫描 clean 前旧版本仍保留，合作企业共享读取暂不可用");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setUploadingVersion(false);
    }
  }

  async function addRelation() {
    if (!selectedEnterpriseId || !selectedAssetId) return;
    if (relationType !== "enterprise_document" && !relationTarget) {
      message.warning("请选择要关联的工厂或产品");
      return;
    }
    setSaving(true);
    try {
      await apiFetch(`workbench/files/${selectedAssetId}/relations`, {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          relation_type: relationType,
          factory_profile_id: relationType === "factory_document" ? relationTarget : null,
          product_id: relationType === "product_document" ? relationTarget : null,
        }),
      });
      await openFile(selectedAssetId);
      message.success("文件关联已添加");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  async function removeRelation(relationId: string) {
    if (!selectedEnterpriseId || !selectedAssetId) return;
    setSaving(true);
    try {
      await apiFetch(
        `workbench/files/${selectedAssetId}/relations/${relationId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "DELETE" },
      );
      await openFile(selectedAssetId);
      message.success("文件关联已解除");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  async function saveVisibility() {
    if (!selectedEnterpriseId || !selectedAssetId) return;
    setSaving(true);
    try {
      await apiFetch(`workbench/files/${selectedAssetId}/visibility`, {
        method: "PATCH",
        body: JSON.stringify({ enterprise_id: selectedEnterpriseId, visibility }),
      });
      await loadFiles(selectedEnterpriseId);
      await openFile(selectedAssetId);
      message.success("文件披露范围已更新");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = state.loading || Boolean(selectedEnterpriseId && !current);
  const total = current ? state.total : 0;
  const error = current ? state.error : "";
  const detailMatches = detailState.enterpriseId === selectedEnterpriseId && detailState.assetId === selectedAssetId;
  const detail = detailMatches ? detailState.detail : null;
  const detailLoading = detailMatches && detailState.loading;
  const detailError = detailMatches ? detailState.error : "";
  const detailIsOwner = detail?.is_owner !== false;
  const canEditRelations = canWrite && detailIsOwner;
  const canUploadVersion = canWrite && detailIsOwner;
  const canManageDetailVisibility = canManageVisibility && detailIsOwner;

  const columns: ColumnsType<FileRow> = [
    { title: l("文件名称", "File name"), dataIndex: "original_name", key: "original_name", render: (value: string) => <strong>{value || l("未命名文件", "Untitled file")}</strong> },
    { title: l("类型", "Type"), dataIndex: "mime_type", key: "mime_type" },
    { title: l("大小", "Size"), dataIndex: "byte_size", key: "byte_size", render: (value: number) => value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / 1024 / 1024).toFixed(1)} MB` },
    { title: l("版本", "Versions"), dataIndex: "version_count", key: "version_count" },
    { title: l("安全状态", "Safety status"), dataIndex: "scan_status", key: "scan_status", render: (_value: string | null, row) => <Tag color={fileStatus(row, lang).color}>{fileStatus(row, lang).label}</Tag> },
    { title: l("披露范围", "Visibility"), dataIndex: "visibility", key: "visibility", render: (value: string) => ({ restricted: l("受限", "Restricted"), shared: l("合作企业可见", "Shared with partners") } as Record<string, string>)[value] || l("企业内部", "Enterprise only") },
    { title: l("上传者", "Uploaded by"), dataIndex: "uploaded_by", key: "uploaded_by", render: (value?: string | null) => value || "—" },
  ];

  function openRelation(relation: FileRelation) {
    if (relation.factory_profile_id) {
      router.push(`/workbench/factories?factory_id=${encodeURIComponent(relation.factory_profile_id)}`);
    } else if (relation.product_id) {
      router.push(`/workbench/products?product_id=${encodeURIComponent(relation.product_id)}`);
    }
  }

  function relationLabel(relation: FileRelation) {
    if (relation.factory_profile_id) return relation.factory_name || `工厂 ${relation.factory_profile_id.slice(0, 8)}`;
    if (relation.product_id) return relation.product_name || `产品 ${relation.product_id.slice(0, 8)}`;
    return relation.enterprise_name || "企业文件";
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>{l("文件中心", "File center")}</Typography.Title>
          <Typography.Paragraph>{l("上传并管理企业文件资产、版本、业务关联与安全扫描状态。", "Upload and manage enterprise file assets, versions, business links and scan status.")}</Typography.Paragraph>
        </div>
        <Space>
          <Select
            aria-label={l("切换语言", "Switch language")}
            value={lang}
            onChange={(value) => changeLanguage(value as "zh" | "en")}
            options={[{ value: "zh", label: "中文" }, { value: "en", label: "EN" }]}
            style={{ width: 96 }}
          />
          {canWrite && <Button type="primary" onClick={() => void openUpload()}>{l("上传文件", "Upload file")}</Button>}
        </Space>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="search-toolbar">
          <Input.Search
            value={queryInput}
            onChange={(event) => setQueryInput(event.target.value)}
            onSearch={(value) => { setPage(1); setAppliedQuery(value.trim()); }}
            placeholder={l("按文件名搜索", "Search by file name")}
            enterButton={l("搜索", "Search")}
            maxLength={160}
            allowClear
          />
          <Select
            value={scanFilter}
            onChange={(value) => { setPage(1); setScanFilter(value); }}
            options={[
              { value: "", label: l("全部扫描状态", "All scan statuses") },
              { value: "clean", label: l("扫描通过", "Clean") },
              { value: "pending", label: l("扫描中", "Scanning") },
              { value: "not_scanned", label: l("未扫描", "Not scanned") },
              { value: "infected", label: l("发现威胁", "Infected") },
              { value: "error", label: l("扫描失败", "Scan error") },
              { value: "unknown", label: l("状态未知", "Unknown") },
            ]}
          />
          <Select
            value={attachmentFilter}
            onChange={(value) => { setPage(1); setAttachmentFilter(value); }}
            options={[
              { value: "", label: l("全部附件状态", "All attachment statuses") },
              { value: "available", label: l("可用", "Available") },
              { value: "pending_validation", label: l("待验证", "Pending validation") },
              { value: "quarantined", label: l("已隔离", "Quarantined") },
              { value: "rejected", label: l("已拒绝", "Rejected") },
            ]}
          />
        </div>
        <div className="panel-toolbar"><strong>{l("文件列表", "Files")}</strong><span className="page-note">{l(`共 ${total} 项`, `${total} items`)} · {l("点击查看详情", "Select a row for details")}</span></div>
        <Table rowKey="file_asset_id" columns={columns} dataSource={items} loading={loading}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: false,
            onChange: (nextPage) => setPage(nextPage),
          }}
          scroll={{ x: 900 }}
          onRow={(record) => ({ onClick: () => void openFile(record.file_asset_id), style: { cursor: "pointer" } })} />
      </div>

      <Modal title={l("上传企业文件", "Upload enterprise file")} open={uploadOpen && uploadContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setUploadOpen(false); setUploadContextEnterpriseId(null); }} onOk={() => void submitUpload()} confirmLoading={uploading} okText={l("上传文件", "Upload")} cancelText={l("取消", "Cancel")} width={560}>
        <div className="invite-field">
          <Typography.Text strong>资料类别</Typography.Text>
          <Select
            style={{ width: "100%" }}
            value={stepCode}
            onChange={(value) => setStepCode(value as StepCode)}
            options={[
              { value: "enterprise", label: "企业资料" },
              { value: "factory", label: "工厂资料" },
              { value: "products", label: "产品资料" },
              { value: "equipment_capacity", label: "设备与产能" },
              { value: "quality_qualification", label: "质量与资质" },
              { value: "site_media", label: "现场与其他资料" },
            ]}
          />
        </div>
        <div className="invite-field">
          <Typography.Text strong>选择文件（PDF/JPEG/PNG，最大 20 MB）</Typography.Text>
          <input className="file-input" type="file" accept=".pdf,image/jpeg,image/png" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} />
          {selectedFile && <Typography.Text type="secondary">{selectedFile.name} · {(selectedFile.size / 1024 / 1024).toFixed(2)} MB</Typography.Text>}
        </div>
        <Typography.Paragraph className="page-note">上传使用企业通用上传会话，不依赖供应商申请。文件必须经过安全扫描，扫描 clean 前不可下载或绑定业务对象。</Typography.Paragraph>
      </Modal>

      <Modal title={l("上传新版本", "Upload new version")} open={versionUploadOpen} onCancel={() => { setVersionUploadOpen(false); setVersionFile(null); }} onOk={() => void submitVersionUpload()} confirmLoading={uploadingVersion} okText={l("上传新版本", "Upload version")} cancelText={l("取消", "Cancel")} width={560}>
        <div className="invite-field">
          <Typography.Text strong>{l("选择文件（PDF/JPEG/PNG，最大 20 MB）", "Choose file (PDF/JPEG/PNG, max 20 MB)")}</Typography.Text>
          <input className="file-input" type="file" accept=".pdf,image/jpeg,image/png" onChange={(event) => setVersionFile(event.target.files?.[0] || null)} />
          {versionFile && <Typography.Text type="secondary">{versionFile.name} · {(versionFile.size / 1024 / 1024).toFixed(2)} MB</Typography.Text>}
        </div>
        <Typography.Paragraph className="page-note">{l("新版本作为同一文件的不可变版本保存，不覆盖或删除旧版本；必须经过安全扫描，扫描 clean 前不可下载。新版本未通过扫描期间，合作企业共享读取会按 fail-closed 拒绝，不会回退旧版本。", "The new version is stored as an immutable version of the same file without overwriting or deleting older versions. It must pass the security scan before download; while the newest version is not clean, partner shared reads fail closed instead of falling back to an older version.")}</Typography.Paragraph>
      </Modal>

      <Drawer
        title={detail?.original_name || l("文件详情", "File details")}
        open={Boolean(selectedAssetId && detailState.enterpriseId === selectedEnterpriseId)}
        onClose={() => { setSelectedAssetId(null); setVersionUploadOpen(false); setVersionFile(null); }}
        width="min(680px, 100vw)"
      >
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <Space direction="vertical" size={20} style={{ width: "100%" }}>
            <Descriptions size="small" bordered column={1} items={[
              { key: "name", label: l("文件名称", "File name"), children: detail.original_name },
              { key: "mime", label: l("文件类型", "MIME type"), children: detail.mime_type },
              { key: "size", label: l("文件大小", "Size"), children: `${(detail.byte_size / 1024).toFixed(1)} KB` },
              { key: "hash", label: "SHA-256", children: <span className="hash-text">{detail.sha256}</span> },
              { key: "uploader", label: l("上传者", "Uploaded by"), children: detail.uploaded_by || "—" },
              { key: "created", label: l("上传时间", "Uploaded at"), children: new Date(detail.created_at).toLocaleString() },
              { key: "visibility", label: l("披露范围", "Visibility"), children: detail.visibility === "restricted" ? l("受限（仅所有者/管理员）", "Restricted (owner/admin only)") : detail.visibility === "shared" ? l("合作企业可见（需有效合作关系）", "Shared with partners (active cooperation required)") : l("企业内部", "Enterprise only") },
              ...(detailIsOwner ? [] : [{ key: "shared", label: l("访问方式", "Access"), children: l("合作企业共享（只读，仅显示当前最新版本）", "Partner share (read-only, current version only)") }]),
            ]} />
            <section>
              <Space style={{ width: "100%", justifyContent: "space-between" }}>
                <Typography.Title level={5}>{l("文件版本", "Versions")}</Typography.Title>
                {canUploadVersion && <Button onClick={openVersionUpload}>{l("上传新版本", "Upload new version")}</Button>}
              </Space>
              <List
                dataSource={detail.versions}
                renderItem={(version) => (
                  <List.Item
                    actions={version.scan_status === "clean" && version.attachment_status === "available" ? [
                      <a key="download" href={`/api/backend/workbench/files/${detail.file_asset_id}/content?enterprise_id=${encodeURIComponent(selectedEnterpriseId || "")}&version_id=${version.file_asset_version_id}`}>{l("下载", "Download")}</a>,
                    ] : []}
                  >
                    <List.Item.Meta
                      title={<Space><strong>{l("版本", "Version")} {version.version_no}</strong><Tag color={fileStatus(version, lang).color}>{fileStatus(version, lang).label}</Tag></Space>}
                      description={`${version.original_name || detail.original_name} · ${(version.byte_size / 1024).toFixed(1)} KB · ${new Date(version.created_at).toLocaleString()}`}
                    />
                  </List.Item>
                )}
              />
            </section>
            <section>
              <Typography.Title level={5}>{l("业务关联", "Business links")}</Typography.Title>
              <List
                dataSource={detail.relations}
                locale={{ emptyText: l("尚未关联工厂或产品", "No factory or product linked yet") }}
                renderItem={(relation) => (
                  <List.Item actions={canEditRelations ? [<Button key="remove" type="link" danger loading={saving} onClick={() => void removeRelation(relation.relation_id)}>{l("解除关联", "Unlink")}</Button>] : []}>
                    <List.Item.Meta
                      title={<Button type="link" style={{ padding: 0 }} disabled={!relation.factory_profile_id && !relation.product_id} onClick={() => openRelation(relation)}>{relationLabel(relation)}</Button>}
                      description={({ enterprise_document: l("企业文件", "Enterprise file"), factory_document: l("工厂文件", "Factory file"), product_document: l("产品文件", "Product file") } as Record<string, string>)[relation.relation_type] || relation.relation_type}
                    />
                  </List.Item>
                )}
              />
              {canEditRelations && (
                <>
                  <div className="form-grid-two">
                    <div className="invite-field">
                      <Typography.Text strong>{l("关联类型", "Link type")}</Typography.Text>
                      <Select style={{ width: "100%" }} value={relationType} onChange={(value) => { setRelationType(value as RelationType); setRelationTarget(undefined); }}
                        options={[{ value: "enterprise_document", label: l("企业文件", "Enterprise file") }, { value: "factory_document", label: l("工厂文件", "Factory file") }, { value: "product_document", label: l("产品文件", "Product file") }]} />
                    </div>
                    {relationType !== "enterprise_document" && (
                      <div className="invite-field">
                        <Typography.Text strong>{l("目标对象", "Target")}</Typography.Text>
                        <Select style={{ width: "100%" }} value={relationTarget} onChange={setRelationTarget}
                          options={relationType === "factory_document"
                            ? factories.map((item) => ({ value: item.factory_id, label: item.profile_name }))
                            : products.map((item) => ({ value: item.product_id, label: item.product_name }))} />
                      </div>
                    )}
                  </div>
                  <Button onClick={() => void addRelation()} loading={saving}>{l("添加关联", "Add link")}</Button>
                </>
              )}
            </section>
            {canManageDetailVisibility && (
              <section>
                <Typography.Title level={5}>{l("披露范围", "Visibility")}</Typography.Title>
                <Space>
                  <Select value={visibility} onChange={(value) => selectedEnterpriseId && selectedAssetId && setVisibilityState({ enterpriseId: selectedEnterpriseId, assetId: selectedAssetId, value: value as "private" | "restricted" | "shared" })} options={[{ value: "private", label: l("企业内部", "Enterprise only") }, { value: "restricted", label: l("仅所有者/管理员", "Owner/admin only") }, { value: "shared", label: l("合作企业可见", "Shared with partners") }]} />
                  <Button onClick={() => void saveVisibility()} loading={saving}>{l("保存", "Save")}</Button>
                </Space>
              </section>
            )}
          </Space>
        ) : null}
      </Drawer>
    </>
  );
}
