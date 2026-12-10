"use client";

import { Alert, App as AntApp, Button, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface Bookmark {
  enterprise_id: string;
  legal_name: string;
  country_code: string;
  registered_city?: string | null;
  note?: string | null;
  created_at: string;
}
interface Relationship {
  relationship_id: string;
  enterprise_id: string;
  legal_name: string;
  country_code: string;
  registered_city?: string | null;
  relationship_type: string;
  accepted_at?: string | null;
  direction: "initiated" | "received";
}
interface PartnerState {
  enterpriseId: string | null;
  items: Bookmark[];
  relationships: Relationship[];
  error: string;
}

export default function PartnersPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<PartnerState>({ enterpriseId: null, items: [], relationships: [], error: "" });
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");

  async function load(enterpriseId: string) {
    const result = await apiFetch<{ items: Bookmark[]; relationships: Relationship[] }>(
      `workbench/partners?enterprise_id=${encodeURIComponent(enterpriseId)}`,
    );
    setState({ enterpriseId, items: result.items || [], relationships: result.relationships || [], error: "" });
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: Bookmark[]; relationships: Relationship[] }>(
      `workbench/partners?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
    )
      .then((result) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: result.items || [], relationships: result.relationships || [], error: "" });
      })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], relationships: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

  async function remove(targetEnterpriseId: string) {
    if (!selectedEnterpriseId) return;
    try {
      await apiFetch(`workbench/partners/${targetEnterpriseId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`, { method: "DELETE" });
      await load(selectedEnterpriseId);
      message.success("已取消伙伴收藏");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const relationships = current ? state.relationships : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const columns: ColumnsType<Bookmark> = [
    { title: "企业名称", dataIndex: "legal_name", key: "legal_name", render: (value: string) => <strong>{value}</strong> },
    { title: "地区", key: "location", render: (_, row) => [row.registered_city, row.country_code].filter(Boolean).join(" · ") || "未披露" },
    { title: "备注", dataIndex: "note", key: "note", render: (value?: string) => value || "—" },
    { title: "收藏时间", dataIndex: "created_at", key: "created_at", render: (value: string) => new Date(value).toLocaleDateString() },
    { title: "操作", key: "action", render: (_, row) => canWrite ? <Button type="link" danger onClick={() => void remove(row.enterprise_id)}>取消收藏</Button> : "—" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>客户与合作伙伴</Typography.Title>
          <Typography.Paragraph>管理企业收藏的合作对象，并查看已建立的合作关系。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>收藏企业</strong><span className="page-note">共 {items.length} 家</span></div>
        <Table rowKey="enterprise_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 760 }} />
      </div>
      <div className="content-panel">
        <div className="panel-toolbar"><strong>已建立合作关系</strong><span className="page-note">共 {relationships.length} 项</span></div>
        <Table
          rowKey="relationship_id"
          dataSource={relationships}
          loading={loading}
          pagination={{ pageSize: 10 }}
          columns={[
            { title: "合作企业", dataIndex: "legal_name", key: "legal_name" },
            { title: "关系类型", dataIndex: "relationship_type", key: "relationship_type" },
            { title: "方向", dataIndex: "direction", key: "direction", render: (value: string) => <Tag>{value === "initiated" ? "我方发起" : "对方发起"}</Tag> },
            { title: "建立时间", dataIndex: "accepted_at", key: "accepted_at", render: (value?: string) => value ? new Date(value).toLocaleDateString() : "—" },
          ]}
        />
      </div>
    </>
  );
}
