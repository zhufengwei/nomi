"use client";

import { Alert, App, Button, Input, Select, Space, Table, Tag, Tooltip } from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatBytes, formatDateTime, statusColor, statusText } from "@/lib/format";
import { downloadAttachment } from "@/lib/platform-admin-client";
import type { FileRow } from "@/lib/platform-admin-types";

export default function FilesPage() {
  const { message } = App.useApp();
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [scanStatus, setScanStatus] = useState<string | undefined>();
  const [downloading, setDownloading] = useState<string | null>(null);

  const filters = useMemo(
    () => [
      { field: "q", operator: "contains" as const, value: submittedQ },
      { field: "scan_status", operator: "eq" as const, value: scanStatus },
    ],
    [submittedQ, scanStatus],
  );

  const table = usePlatformTable<FileRow>("files", filters);

  const download = async (row: FileRow) => {
    setDownloading(row.id);
    try {
      await downloadAttachment(row.application_id, row.id);
      message.success("已通过受控下载接口获取文件");
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "下载失败");
    } finally {
      setDownloading(null);
    }
  };

  return (
    <>
      <PageHeader
        title="文件"
        description="展示入库申请附件元数据与扫描状态。下载复用既有平台附件下载接口：仅当附件属于当前不可变提交快照、标记可用且扫描为 clean 时允许下载；本后台不提供绕过扫描的入口。"
        status="partial"
        statusNote="文件中心通用资产下载与隔离 / 清理操作尚无平台 API；当前仅支持入库申请附件。"
        apis={[
          "GET /api/v1/platform/admin/files",
          "GET /api/v1/platform/supplier-applications/{application_id}/attachments/{attachment_id}/download",
        ]}
      />

      <div className="pa-toolbar">
        <Input.Search
          placeholder="搜索文件名"
          allowClear
          value={q}
          onChange={(event) => setQ(event.target.value)}
          onSearch={(value) => setSubmittedQ(value.trim())}
          style={{ maxWidth: 320 }}
        />
        <Select
          allowClear
          placeholder="扫描状态"
          style={{ width: 160 }}
          value={scanStatus}
          onChange={setScanStatus}
          options={[
            { value: "unknown", label: "未知" },
            { value: "pending", label: "扫描中" },
            { value: "clean", label: "干净" },
            { value: "infected", label: "已感染" },
            { value: "error", label: "扫描错误" },
          ]}
        />
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          刷新
        </Button>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="文件列表加载失败" description={table.error.message} />
      ) : null}

      <Table<FileRow>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1200 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 个附件`,
          onChange: table.setCurrent,
        }}
        columns={[
          {
            title: "文件名",
            dataIndex: "file_name",
            render: (value: string | null) => value || "（未命名）",
          },
          {
            title: "企业",
            dataIndex: "enterprise_name",
            width: 200,
            render: (value: string | null) => value || "—",
          },
          { title: "步骤", dataIndex: "step_code", width: 150 },
          {
            title: "类型",
            dataIndex: "detected_mime_type",
            width: 160,
            render: (value: string | null) => value || "—",
          },
          {
            title: "大小",
            dataIndex: "file_size_bytes",
            width: 100,
            align: "right",
            render: (value: number | null) => formatBytes(value),
          },
          {
            title: "附件状态",
            dataIndex: "attachment_status",
            width: 140,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "扫描状态",
            dataIndex: "scan_status",
            width: 120,
            render: (value: string, row) => (
              <Tooltip
                title={`最近扫描任务：${row.latest_scan_job_status || "无"} / ${
                  row.latest_scan_verdict || "无结论"
                }`}
              >
                <Tag color={statusColor(value)}>{statusText(value)}</Tag>
              </Tooltip>
            ),
          },
          {
            title: "上传时间",
            dataIndex: "created_at",
            width: 180,
            render: (value: string) => formatDateTime(value),
          },
          {
            title: "操作",
            key: "actions",
            width: 120,
            fixed: "right",
            render: (_, row) => (
              <Space>
                <Button
                  size="small"
                  loading={downloading === row.id}
                  disabled={row.scan_status !== "clean"}
                  onClick={() => void download(row)}
                >
                  下载
                </Button>
              </Space>
            ),
          },
        ]}
      />
    </>
  );
}
