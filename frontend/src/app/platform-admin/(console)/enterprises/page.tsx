"use client";

import { Alert, Button, Input, Select, Space, Table, Tag } from "antd";
import Link from "next/link";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import type { EnterpriseRow } from "@/lib/platform-admin-types";

export default function EnterprisesPage() {
  const [q, setQ] = useState("");
  const [recordStatus, setRecordStatus] = useState<string | undefined>();
  const [submittedQ, setSubmittedQ] = useState("");

  const filters = useMemo(
    () => [
      { field: "q", operator: "contains" as const, value: submittedQ },
      { field: "record_status", operator: "eq" as const, value: recordStatus },
    ],
    [submittedQ, recordStatus],
  );

  const table = usePlatformTable<EnterpriseRow>("enterprises", filters);

  return (
    <>
      <PageHeader
        title="企业审核"
        description="企业列表、详情与记录状态。企业申请材料的审核动作在「审核中心」完成；此处不提供企业资料字段的在线编辑，避免与工作台写入路径产生第二套事实源。"
        status="partial"
        statusNote="资料审核为部分实现：可查看申请与审核记录，不提供企业资料在线改稿。"
        apis={[
          "GET /api/v1/platform/admin/enterprises",
          "GET /api/v1/platform/admin/enterprises/{id}",
          "POST /api/v1/platform/admin/enterprises/{id}/status",
        ]}
      />

      <div className="pa-toolbar">
        <Input.Search
          placeholder="搜索企业名称"
          allowClear
          value={q}
          onChange={(event) => setQ(event.target.value)}
          onSearch={(value) => setSubmittedQ(value.trim())}
          style={{ maxWidth: 320 }}
        />
        <Select
          allowClear
          placeholder="记录状态"
          style={{ width: 160 }}
          value={recordStatus}
          onChange={setRecordStatus}
          options={[
            { value: "active", label: "启用" },
            { value: "archived", label: "归档" },
          ]}
        />
        <Button
          onClick={() => {
            setQ("");
            setSubmittedQ("");
            setRecordStatus(undefined);
          }}
        >
          重置
        </Button>
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          刷新
        </Button>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="企业列表加载失败" description={table.error.message} />
      ) : null}

      <Table<EnterpriseRow>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1100 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 家企业`,
          onChange: table.setCurrent,
        }}
        columns={[
          {
            title: "企业名称",
            dataIndex: "legal_name",
            render: (value: string, row) => (
              <Link href={`/platform-admin/enterprises/${row.id}`}>{value}</Link>
            ),
          },
          { title: "国家/地区", dataIndex: "country_code", width: 100 },
          {
            title: "记录状态",
            dataIndex: "record_status",
            width: 110,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "最近准入",
            dataIndex: "admission_status",
            width: 110,
            render: (value: string | null) =>
              value ? (
                <Tag color={statusColor(value)}>{statusText(value)}</Tag>
              ) : (
                <span>—</span>
              ),
          },
          { title: "成员", dataIndex: "membership_count", width: 80, align: "right" },
          { title: "工厂", dataIndex: "factory_count", width: 80, align: "right" },
          { title: "产品", dataIndex: "product_count", width: 80, align: "right" },
          {
            title: "创建时间",
            dataIndex: "created_at",
            width: 180,
            render: (value: string) => formatDateTime(value),
          },
          {
            title: "操作",
            key: "actions",
            width: 110,
            fixed: "right",
            render: (_, row) => (
              <Space>
                <Link href={`/platform-admin/enterprises/${row.id}`}>详情</Link>
              </Space>
            ),
          },
        ]}
      />
    </>
  );
}
