"use client";

import { Alert, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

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

interface ProductState {
  enterpriseId: string | null;
  items: ProductRow[];
  error: string;
}

export default function ProductsPage() {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<ProductState>({ enterpriseId: null, items: [], error: "" });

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
          <Typography.Paragraph>维护产品、型号、规格、MOQ 与价格披露资料。</Typography.Paragraph>
        </div>
        <Tag color="blue">企业私有资料</Tag>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>产品目录</strong><span className="page-note">共 {items.length} 项</span></div>
        <Table rowKey="product_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 900 }} />
      </div>
    </>
  );
}
