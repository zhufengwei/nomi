"use client";

import { Alert, Button, Input, Select, Table, Tag } from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import type { FactoryRow } from "@/lib/platform-admin-types";

export default function FactoriesPage() {
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [profileStatus, setProfileStatus] = useState<string | undefined>();

  const filters = useMemo(
    () => [
      { field: "q", operator: "contains" as const, value: submittedQ },
      { field: "profile_status", operator: "eq" as const, value: profileStatus },
    ],
    [submittedQ, profileStatus],
  );

  const table = usePlatformTable<FactoryRow>("factories", filters);

  return (
    <>
      <PageHeader
        title="工厂"
        description="平台侧工厂档案只读视图。工厂与企业的归属关系、设备和产能记录数量来自真实数据库；本版不提供平台直接编辑工厂资料的接口。"
        status="partial"
        statusNote="只读：工厂资料编辑仍由企业工作台负责，平台侧处理接口尚未定义。"
        apis={["GET /api/v1/platform/admin/factories"]}
      />

      <div className="pa-toolbar">
        <Input.Search
          placeholder="搜索工厂名称"
          allowClear
          value={q}
          onChange={(event) => setQ(event.target.value)}
          onSearch={(value) => setSubmittedQ(value.trim())}
          style={{ maxWidth: 320 }}
        />
        <Select
          allowClear
          placeholder="工厂状态"
          style={{ width: 160 }}
          value={profileStatus}
          onChange={setProfileStatus}
          options={[
            { value: "active", label: "启用" },
            { value: "under_review", label: "审核中" },
            { value: "inactive", label: "停用" },
            { value: "disputed", label: "有争议" },
            { value: "archived", label: "归档" },
          ]}
        />
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          刷新
        </Button>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="工厂列表加载失败" description={table.error.message} />
      ) : null}

      <Table<FactoryRow>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1000 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 个工厂档案`,
          onChange: table.setCurrent,
        }}
        columns={[
          { title: "工厂名称", dataIndex: "profile_name" },
          {
            title: "状态",
            dataIndex: "profile_status",
            width: 110,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "所属企业",
            dataIndex: "enterprises",
            width: 260,
            render: (value: string | null) => value || "—",
          },
          { title: "场地", dataIndex: "facility_count", width: 80, align: "right" },
          { title: "设备记录", dataIndex: "equipment_count", width: 100, align: "right" },
          {
            title: "产能记录",
            dataIndex: "capacity_record_count",
            width: 100,
            align: "right",
          },
          {
            title: "创建时间",
            dataIndex: "created_at",
            width: 180,
            render: (value: string) => formatDateTime(value),
          },
        ]}
      />
    </>
  );
}
