"use client";

import { Alert, Button, Input, Table } from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime } from "@/lib/format";
import type { ProductRow } from "@/lib/platform-admin-types";

export default function ProductsPage() {
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");

  const filters = useMemo(
    () => [{ field: "q", operator: "contains" as const, value: submittedQ }],
    [submittedQ],
  );

  const table = usePlatformTable<ProductRow>("products", filters);

  return (
    <>
      <PageHeader
        title="产品"
        description="平台侧产品只读视图：产品名称、所属企业、型号 / 图片数量与平台主分类。产品编辑仍由企业工作台执行，平台处理接口尚未实现。"
        status="partial"
        statusNote="只读：本版没有平台产品下架 / 合并 / 审核处理 API。"
        apis={["GET /api/v1/platform/admin/products"]}
      />

      <div className="pa-toolbar">
        <Input.Search
          placeholder="搜索产品名称"
          allowClear
          value={q}
          onChange={(event) => setQ(event.target.value)}
          onSearch={(value) => setSubmittedQ(value.trim())}
          style={{ maxWidth: 320 }}
        />
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          刷新
        </Button>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="产品列表加载失败" description={table.error.message} />
      ) : null}

      <Table<ProductRow>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1000 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 个产品`,
          onChange: table.setCurrent,
        }}
        columns={[
          { title: "产品名称", dataIndex: "product_name" },
          {
            title: "所属企业",
            dataIndex: "enterprise_name",
            render: (value: string | null) => value || "—",
          },
          {
            title: "平台主分类",
            dataIndex: "primary_category",
            width: 220,
            render: (value: string | null) => value || "—",
          },
          { title: "型号", dataIndex: "model_count", width: 80, align: "right" },
          { title: "图片", dataIndex: "image_count", width: 80, align: "right" },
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
