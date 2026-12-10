"use client";

import {
  Alert, Button, Descriptions, Drawer, List, Modal, Select, Space, Spin, Table, Tag, Typography,
} from "antd";
import { App as AntApp } from "antd";
import type { ColumnsType } from "antd/es/table";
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
  created_at: string;
}
interface FileVersion {
  file_asset_version_id: string;
  version_no: number;
  sha256: string;
  byte_size: number;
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
  created_at: string;
}
interface FileDetail extends FileRow {
  sha256: string;
  archived_at?: string | null;
  versions: FileVersion[];
  relations: FileRelation[];
}
interface FileState {
  enterpriseId: string | null;
  items: FileRow[];
  error: string;
}
interface ApplicationOption {
  id: string;
  enterprise_id?: string | null;
  application_kind: string;
  status: string;
  updated_at: string;
}
interface FactoryOption { factory_id: string; profile_name: string; }
interface ProductOption { product_id: string; product_name: string; }

type StepCode = "enterprise" | "factory" | "products" | "equipment_capacity" | "quality_qualification" | "site_media";
type RelationType = "enterprise_document" | "factory_document" | "product_document";

export default function FilesPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<FileState>({ enterpriseId: null, items: [], error: "" });
  const [selectedAssetId, setSelectedAssetId] = useState<string | null>(null);
  const [detailState, setDetailState] = useState<{
    enterpriseId: string | null; assetId: string | null; detail: FileDetail | null; loading: boolean; error: string;
  }>({ enterpriseId: null, assetId: null, detail: null, loading: false, error: "" });

  const [uploadOpen, setUploadOpen] = useState(false);
  const [applicationsState, setApplicationsState] = useState<{ enterpriseId: string | null; items: ApplicationOption[] }>({ enterpriseId: null, items: [] });
  const applications = applicationsState.enterpriseId === selectedEnterpriseId ? applicationsState.items : [];
  const [uploadContextEnterpriseId, setUploadContextEnterpriseId] = useState<string | null>(null);
  const [applicationsLoading, setApplicationsLoading] = useState(false);
  const [applicationId, setApplicationId] = useState<string>();
  const [stepCode, setStepCode] = useState<StepCode>("site_media");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);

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

  async function loadFiles(enterpriseId: string) {
    const data = await apiFetch<{ items: FileRow[] }>(`workbench/files?enterprise_id=${encodeURIComponent(enterpriseId)}`);
    setState({ enterpriseId, items: data.items || [], error: "" });
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: FileRow[] }>(`workbench/files?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
      .then((data) => { if (active) setState({ enterpriseId: selectedEnterpriseId, items: data.items || [], error: "" }); })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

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

  async function openUpload() {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setUploadContextEnterpriseId(enterpriseId);
    setApplicationsState({ enterpriseId, items: [] });
    setApplicationId(undefined);
    setSelectedFile(null);
    setUploadOpen(true);
    setApplicationsLoading(true);
    try {
      const result = await apiFetch<{ items: ApplicationOption[] }>("supplier-applications");
      setApplicationsState((current) => current.enterpriseId === enterpriseId
        ? { enterpriseId, items: (result.items || []).filter((item) => item.enterprise_id === enterpriseId && ["draft", "supplement_required"].includes(item.status)) }
        : current);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setApplicationsLoading(false);
    }
  }

  async function submitUpload() {
    if (!selectedEnterpriseId || uploadContextEnterpriseId !== selectedEnterpriseId || !applicationId || !selectedFile) {
      message.warning("请选择供应商申请和文件");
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
          application_id: applicationId,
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
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const detailMatches = detailState.enterpriseId === selectedEnterpriseId && detailState.assetId === selectedAssetId;
  const detail = detailMatches ? detailState.detail : null;
  const detailLoading = detailMatches && detailState.loading;
  const detailError = detailMatches ? detailState.error : "";

  const columns: ColumnsType<FileRow> = [
    { title: "文件名称", dataIndex: "original_name", key: "original_name", render: (value: string) => <strong>{value}</strong> },
    { title: "类型", dataIndex: "mime_type", key: "mime_type" },
    { title: "大小", dataIndex: "byte_size", key: "byte_size", render: (value: number) => value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / 1024 / 1024).toFixed(1)} MB` },
    { title: "版本", dataIndex: "version_count", key: "version_count" },
    { title: "扫描状态", dataIndex: "scan_status", key: "scan_status", render: (value?: string) => <Tag color={value === "clean" ? "success" : "default"}>{value || "未扫描"}</Tag> },
    { title: "披露范围", dataIndex: "visibility", key: "visibility", render: (value: string) => ({ restricted: "受限", shared: "合作企业可见" } as Record<string, string>)[value] || "企业内部" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>企业文件</Typography.Title>
          <Typography.Paragraph>上传并管理企业文件资产、版本、业务关联与安全扫描状态。</Typography.Paragraph>
        </div>
        {canWrite && <Button type="primary" onClick={() => void openUpload()}>上传文件</Button>}
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>文件列表</strong><span className="page-note">共 {items.length} 项 · 点击查看详情</span></div>
        <Table rowKey="file_asset_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 900 }}
          onRow={(record) => ({ onClick: () => void openFile(record.file_asset_id), style: { cursor: "pointer" } })} />
      </div>

      <Modal title="上传企业文件" open={uploadOpen && uploadContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setUploadOpen(false); setUploadContextEnterpriseId(null); }} onOk={() => void submitUpload()} confirmLoading={uploading} okText="上传文件" width={560}>
        <div className="invite-field">
          <Typography.Text strong>关联供应商申请</Typography.Text>
          <Select
            style={{ width: "100%" }}
            showSearch
            optionFilterProp="label"
            loading={applicationsLoading}
            value={applicationId}
            onChange={setApplicationId}
            placeholder="选择当前企业的供应商申请"
            options={applications.map((item) => ({ value: item.id, label: `${item.application_kind} · ${item.status} · ${item.id.slice(0, 8)}` }))}
          />
        </div>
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
        <Typography.Paragraph className="page-note">上传依赖同企业的供应商申请。文件必须经过安全扫描，扫描 clean 前不可下载或绑定业务对象。</Typography.Paragraph>
      </Modal>

      <Drawer
        title={detail?.original_name || "文件详情"}
        open={Boolean(selectedAssetId && detailState.enterpriseId === selectedEnterpriseId)}
        onClose={() => setSelectedAssetId(null)}
        width={680}
      >
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <Space direction="vertical" size={20} style={{ width: "100%" }}>
            <Descriptions size="small" bordered column={1} items={[
              { key: "name", label: "文件名称", children: detail.original_name },
              { key: "mime", label: "文件类型", children: detail.mime_type },
              { key: "size", label: "文件大小", children: `${(detail.byte_size / 1024).toFixed(1)} KB` },
              { key: "hash", label: "SHA-256", children: <span className="hash-text">{detail.sha256}</span> },
              { key: "visibility", label: "披露范围", children: detail.visibility === "restricted" ? "受限（仅所有者/管理员）" : detail.visibility === "shared" ? "合作企业可见（需有效合作关系）" : "企业内部" },
            ]} />
            <section>
              <Typography.Title level={5}>文件版本</Typography.Title>
              <List
                dataSource={detail.versions}
                renderItem={(version) => (
                  <List.Item
                    actions={version.scan_status === "clean" && version.attachment_status === "available" ? [
                      <a key="download" href={`/api/backend/workbench/files/${detail.file_asset_id}/content?enterprise_id=${encodeURIComponent(selectedEnterpriseId || "")}&version_id=${version.file_asset_version_id}`}>下载</a>,
                    ] : []}
                  >
                    <List.Item.Meta
                      title={<Space><strong>版本 {version.version_no}</strong><Tag color={version.scan_status === "clean" ? "success" : "default"}>{version.scan_status || "待扫描"}</Tag></Space>}
                      description={`${(version.byte_size / 1024).toFixed(1)} KB · ${new Date(version.created_at).toLocaleString()}`}
                    />
                  </List.Item>
                )}
              />
            </section>
            <section>
              <Typography.Title level={5}>业务关联</Typography.Title>
              <List
                dataSource={detail.relations}
                locale={{ emptyText: "尚未关联工厂或产品" }}
                renderItem={(relation) => (
                  <List.Item actions={canWrite ? [<Button key="remove" type="link" danger loading={saving} onClick={() => void removeRelation(relation.relation_id)}>解除关联</Button>] : []}>
                    <List.Item.Meta
                      title={relation.relation_type}
                      description={relation.factory_profile_id || relation.product_id || relation.enterprise_id || "—"}
                    />
                  </List.Item>
                )}
              />
              <div className="form-grid-two">
                <div className="invite-field">
                  <Typography.Text strong>关联类型</Typography.Text>
                  <Select style={{ width: "100%" }} value={relationType} onChange={(value) => { setRelationType(value as RelationType); setRelationTarget(undefined); }}
                    options={[{ value: "enterprise_document", label: "企业文件" }, { value: "factory_document", label: "工厂文件" }, { value: "product_document", label: "产品文件" }]} />
                </div>
                {relationType !== "enterprise_document" && (
                  <div className="invite-field">
                    <Typography.Text strong>目标对象</Typography.Text>
                    <Select style={{ width: "100%" }} value={relationTarget} onChange={setRelationTarget}
                      options={relationType === "factory_document"
                        ? factories.map((item) => ({ value: item.factory_id, label: item.profile_name }))
                        : products.map((item) => ({ value: item.product_id, label: item.product_name }))} />
                  </div>
                )}
              </div>
              {canWrite && <Button onClick={() => void addRelation()} loading={saving}>添加关联</Button>}
            </section>
            {canManageVisibility && (
              <section>
                <Typography.Title level={5}>披露范围</Typography.Title>
                <Space>
                  <Select value={visibility} onChange={(value) => selectedEnterpriseId && selectedAssetId && setVisibilityState({ enterpriseId: selectedEnterpriseId, assetId: selectedAssetId, value: value as "private" | "restricted" | "shared" })} options={[{ value: "private", label: "企业内部" }, { value: "restricted", label: "仅所有者/管理员" }, { value: "shared", label: "合作企业可见" }]} />
                  <Button onClick={() => void saveVisibility()} loading={saving}>保存</Button>
                </Space>
              </section>
            )}
          </Space>
        ) : null}
      </Drawer>
    </>
  );
}
