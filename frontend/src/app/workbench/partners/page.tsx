"use client";

import { Alert, App as AntApp, Button, Input, Modal, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { PartnerDetailDrawer } from "@/components/partner-detail-drawer";

interface Bookmark {
  enterprise_id: string;
  legal_name: string | null;
  country_code: string | null;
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
  const [noteOpen, setNoteOpen] = useState(false);
  const [noteContextEnterpriseId, setNoteContextEnterpriseId] = useState<string | null>(null);
  const [noteTargetEnterpriseId, setNoteTargetEnterpriseId] = useState<string | null>(null);
  const [noteValue, setNoteValue] = useState("");
  const [noteSaving, setNoteSaving] = useState(false);
  const [partnerDetailId, setPartnerDetailId] = useState<string | null>(null);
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

  function editNote(row: Bookmark) {
    setNoteContextEnterpriseId(selectedEnterpriseId);
    setNoteTargetEnterpriseId(row.enterprise_id);
    setNoteValue(row.note || "");
    setNoteOpen(true);
  }

  async function saveNote() {
    if (!selectedEnterpriseId || noteContextEnterpriseId !== selectedEnterpriseId || !noteTargetEnterpriseId) return;
    setNoteSaving(true);
    try {
      await apiFetch("workbench/partners", {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          target_enterprise_id: noteTargetEnterpriseId,
          note: noteValue.trim() || null,
        }),
      });
      setNoteOpen(false);
      setNoteContextEnterpriseId(null);
      setNoteTargetEnterpriseId(null);
      await load(selectedEnterpriseId);
      message.success("伙伴备注已保存");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setNoteSaving(false);
    }
  }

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
    { title: "企业名称", dataIndex: "legal_name", key: "legal_name", render: (value: string | null) => <strong>{value || "企业已调整公开范围"}</strong> },
    { title: "地区", key: "location", render: (_, row) => [row.registered_city, row.country_code].filter(Boolean).join(" · ") || "未披露" },
    { title: "备注", dataIndex: "note", key: "note", render: (value?: string) => value || "—" },
    { title: "收藏时间", dataIndex: "created_at", key: "created_at", render: (value: string) => new Date(value).toLocaleDateString() },
    { title: "操作", key: "action", render: (_, row) => canWrite ? <>
      <Button type="link" onClick={() => setPartnerDetailId(row.enterprise_id)}>企业资料</Button>
      <Button type="link" onClick={() => editNote(row)}>编辑备注</Button>
      <Button type="link" danger onClick={() => void remove(row.enterprise_id)}>取消收藏</Button>
    </> : "—" },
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
            { title: "合作企业", dataIndex: "legal_name", key: "legal_name", render: (value: string) => <Button type="link" onClick={() => setPartnerDetailId(relationships.find((item) => item.legal_name === value)?.enterprise_id || null)}>{value}</Button> },
            { title: "关系类型", dataIndex: "relationship_type", key: "relationship_type" },
            { title: "方向", dataIndex: "direction", key: "direction", render: (value: string) => <Tag>{value === "initiated" ? "我方发起" : "对方发起"}</Tag> },
            { title: "建立时间", dataIndex: "accepted_at", key: "accepted_at", render: (value?: string) => value ? new Date(value).toLocaleDateString() : "—" },
          ]}
        />
      </div>
      <PartnerDetailDrawer open={Boolean(partnerDetailId)} enterpriseId={partnerDetailId} onClose={() => setPartnerDetailId(null)} />
      <Modal
        title="编辑伙伴备注"
        open={noteOpen && noteContextEnterpriseId === selectedEnterpriseId}
        onCancel={() => { setNoteOpen(false); setNoteContextEnterpriseId(null); setNoteTargetEnterpriseId(null); }}
        onOk={() => void saveNote()}
        confirmLoading={noteSaving}
        okText="保存备注"
      >
        <div className="invite-field">
          <Typography.Text strong>仅当前企业成员可见，最多 500 字</Typography.Text>
          <Input.TextArea rows={4} maxLength={500} value={noteValue} onChange={(event) => setNoteValue(event.target.value)} />
        </div>
      </Modal>
    </>
  );
}
