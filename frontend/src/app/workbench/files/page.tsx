"use client";

import { Alert, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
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

interface FileState {
  enterpriseId: string | null;
  items: FileRow[];
  error: string;
}

export default function FilesPage() {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<FileState>({ enterpriseId: null, items: [], error: "" });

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

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const columns: ColumnsType<FileRow> = [
    { title: "文件名称", dataIndex: "original_name", key: "original_name", render: (value: string) => <strong>{value}</strong> },
    { title: "类型", dataIndex: "mime_type", key: "mime_type" },
    { title: "大小", dataIndex: "byte_size", key: "byte_size", render: (value: number) => value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / 1024 / 1024).toFixed(1)} MB` },
    { title: "版本", dataIndex: "version_count", key: "version_count" },
    { title: "扫描状态", dataIndex: "scan_status", key: "scan_status", render: (value?: string) => <Tag color={value === "clean" ? "success" : "default"}>{value || "未扫描"}</Tag> },
    { title: "披露范围", dataIndex: "visibility", key: "visibility", render: (value: string) => value === "restricted" ? "受限" : "企业内部" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>企业文件</Typography.Title>
          <Typography.Paragraph>查看企业已上传的文件资产、版本与安全扫描状态。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>文件列表</strong><span className="page-note">共 {items.length} 项</span></div>
        <Table rowKey="file_asset_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 900 }} />
      </div>
    </>
  );
}
