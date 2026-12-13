"use client";

import { Alert, App as AntApp, Button, Input, Select, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { PartnerDetailDrawer } from "@/components/partner-detail-drawer";
import { DirectoryProductDetailDrawer } from "@/components/directory-product-detail-drawer";

interface SearchResult {
  entity_type: "enterprise" | "factory" | "product";
  entity_id: string;
  name: string | null;
  enterprise_id: string;
  enterprise_name: string | null;
  location?: string | null;
  summary?: string | null;
}
interface SearchResponse { items: SearchResult[]; total: number; limit: number; offset: number; }

export default function SearchPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const [query, setQuery] = useState("");
  const [entityType, setEntityType] = useState("all");
  const [items, setItems] = useState<SearchResult[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [partnerDetailId, setPartnerDetailId] = useState<string | null>(null);
  /** F-06：产品搜索结果点开目录产品详情，消费 GET /directory/products/{id} 的 moqs。 */
  const [directoryProductId, setDirectoryProductId] = useState<string | null>(null);
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");

  async function search(offset = 0) {
    if (!selectedEnterpriseId || query.trim().length < 2) {
      message.warning("请输入至少两个字符的搜索词");
      return;
    }
    setPage(Math.floor(offset / 20) + 1);
    setLoading(true);
    setError("");
    try {
      const result = await apiFetch<SearchResponse>(
        `workbench/search?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}&q=${encodeURIComponent(query.trim())}&entity_type=${entityType}&limit=20&offset=${offset}`,
      );
      setItems(result.items || []);
      setTotal(result.total || 0);
    } catch (reason) {
      setError(apiErrorMessage(reason));
      setItems([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }

  async function addPartner(targetEnterpriseId: string) {
    if (!selectedEnterpriseId) return;
    try {
      await apiFetch("workbench/partners", {
        method: "POST",
        body: JSON.stringify({ enterprise_id: selectedEnterpriseId, target_enterprise_id: targetEnterpriseId }),
      });
      message.success("已加入合作伙伴收藏");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  const columns: ColumnsType<SearchResult> = [
    { title: "名称", dataIndex: "name", key: "name", render: (value: string | null, row) => <><strong>{value || "未披露名称"}</strong>{row.enterprise_name ? <div className="table-subtext">{row.enterprise_name}</div> : null}</> },
    { title: "类型", dataIndex: "entity_type", key: "entity_type", render: (value: string) => <Tag>{({ enterprise: "企业", factory: "工厂", product: "产品" } as Record<string, string>)[value] || value}</Tag> },
    { title: "位置", dataIndex: "location", key: "location", render: (value?: string) => value || "企业未披露" },
    { title: "摘要", dataIndex: "summary", key: "summary", render: (value?: string) => value || "—" },
    { title: "操作", key: "actions", render: (_, row) => <Space>
      <Button type="link" onClick={() => setPartnerDetailId(row.enterprise_id)}>企业资料</Button>
      {row.entity_type === "product" && <Button type="link" onClick={() => setDirectoryProductId(row.entity_id)}>产品详情</Button>}
      {canWrite && row.entity_type === "enterprise" && row.enterprise_id !== selectedEnterpriseId
        ? <Button type="link" onClick={() => void addPartner(row.enterprise_id)}>收藏企业</Button> : null}
    </Space> },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>企业搜索</Typography.Title>
          <Typography.Paragraph>按企业、工厂或产品寻找潜在合作伙伴与供应商。</Typography.Paragraph>
        </div>
      </div>
      <Alert className="page-error" type="info" showIcon message="搜索结果遵循企业自主披露范围。未公开的企业、工厂和产品资料不会出现在搜索结果中。" />
      <div className="content-panel">
        <div className="search-toolbar">
          <Input.Search
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onSearch={() => void search(0)}
            placeholder="输入企业名称、工厂名称或产品关键词"
            enterButton="搜索"
            maxLength={160}
          />
          <Select
            value={entityType}
            onChange={setEntityType}
            options={[
              { value: "all", label: "全部类型" },
              { value: "enterprise", label: "企业" },
              { value: "factory", label: "工厂" },
              { value: "product", label: "产品" },
            ]}
          />
        </div>
        {error && <Alert className="page-error" type="error" showIcon message={error} />}
        <div className="panel-toolbar"><strong>搜索结果</strong><span className="page-note">共 {total} 条</span></div>
        <Table
          rowKey={(row) => `${row.entity_type}:${row.entity_id}`}
          columns={columns}
          dataSource={items}
          loading={loading}
          pagination={{
            current: page,
            pageSize: 20,
            total,
            onChange: (page) => void search((page - 1) * 20),
            showSizeChanger: false,
          }}
          scroll={{ x: 850 }}
        />
      </div>
      <PartnerDetailDrawer open={Boolean(partnerDetailId)} enterpriseId={partnerDetailId} onClose={() => setPartnerDetailId(null)} />
      <DirectoryProductDetailDrawer open={Boolean(directoryProductId)} productId={directoryProductId} onClose={() => setDirectoryProductId(null)} />
    </>
  );
}
