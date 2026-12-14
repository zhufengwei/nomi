"use client";

import { Alert, App as AntApp, Button, Input, Modal, Select, Table, Tag, Typography } from "antd";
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
  relationship_status?: "active" | "ended";
  accepted_at?: string | null;
  ended_at?: string | null;
  end_reason?: string | null;
  direction: "initiated" | "received";
}
interface PartnerState {
  enterpriseId: string | null;
  items: Bookmark[];
  relationships: Relationship[];
  error: string;
}

const conversationTypeLabels: Record<string, string> = {
  cooperation_request: "合作请求",
  purchase_inquiry: "采购询价",
  sourcing_request: "寻源需求",
  group_production_invitation: "拼单邀请",
};

export default function PartnersPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<PartnerState>({ enterpriseId: null, items: [], relationships: [], error: "" });
  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [includeEnded, setIncludeEnded] = useState(false);
  const [noteOpen, setNoteOpen] = useState(false);
  const [noteContextEnterpriseId, setNoteContextEnterpriseId] = useState<string | null>(null);
  const [noteTargetEnterpriseId, setNoteTargetEnterpriseId] = useState<string | null>(null);
  const [noteValue, setNoteValue] = useState("");
  const [noteSaving, setNoteSaving] = useState(false);
  const [partnerDetailId, setPartnerDetailId] = useState<string | null>(null);
  const [endTarget, setEndTarget] = useState<Relationship | null>(null);
  const [endReason, setEndReason] = useState("");
  const [ending, setEnding] = useState(false);
  const [messageTarget, setMessageTarget] = useState<{ enterpriseId: string; name: string } | null>(null);
  const [messageType, setMessageType] = useState("cooperation_request");
  const [messageSubject, setMessageSubject] = useState("");
  const [messageBody, setMessageBody] = useState("");
  const [sending, setSending] = useState(false);
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    const partnerId = new URLSearchParams(window.location.search).get("partner_id");
    if (partnerId) {
      const timer = window.setTimeout(() => setPartnerDetailId(partnerId), 0);
      return () => window.clearTimeout(timer);
    }
  }, [selectedEnterpriseId]);

  async function load(enterpriseId: string, search = appliedQuery, ended = includeEnded) {
    const params = new URLSearchParams({ enterprise_id: enterpriseId });
    if (search.trim()) params.set("q", search.trim());
    if (ended) params.set("include_ended", "true");
    const result = await apiFetch<{ items: Bookmark[]; relationships: Relationship[] }>(
      `workbench/partners?${params.toString()}`,
    );
    setState({ enterpriseId, items: result.items || [], relationships: result.relationships || [], error: "" });
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    const params = new URLSearchParams({ enterprise_id: selectedEnterpriseId });
    if (appliedQuery.trim()) params.set("q", appliedQuery.trim());
    if (includeEnded) params.set("include_ended", "true");
    apiFetch<{ items: Bookmark[]; relationships: Relationship[] }>(
      `workbench/partners?${params.toString()}`,
    )
      .then((result) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: result.items || [], relationships: result.relationships || [], error: "" });
      })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], relationships: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId, appliedQuery, includeEnded]);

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

  function openMessage(target: { enterpriseId: string; name: string }) {
    setMessageTarget(target);
    setMessageType("cooperation_request");
    setMessageSubject("");
    setMessageBody("");
  }

  async function sendMessage() {
    if (!selectedEnterpriseId || !messageTarget || !messageSubject.trim() || !messageBody.trim()) {
      message.warning("请填写消息主题和内容");
      return;
    }
    setSending(true);
    try {
      await apiFetch("workbench/messages", {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          recipient_enterprise_id: messageTarget.enterpriseId,
          conversation_type: messageType,
          subject: messageSubject.trim(),
          body: messageBody.trim(),
        }),
      });
      setMessageTarget(null);
      message.success("合作消息已发送，可在「合作消息」查看");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setSending(false);
    }
  }

  async function endRelationship() {
    if (!selectedEnterpriseId || !endTarget) return;
    setEnding(true);
    try {
      await apiFetch(`workbench/partners/relationships/${endTarget.relationship_id}/end`, {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          reason: endReason.trim() || null,
        }),
      });
      setEndTarget(null);
      setEndReason("");
      await load(selectedEnterpriseId, appliedQuery, true);
      message.success("合作关系已结束");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setEnding(false);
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
      <Button type="link" onClick={() => openMessage({ enterpriseId: row.enterprise_id, name: row.legal_name || "该企业" })}>发起消息</Button>
      <Button type="link" onClick={() => editNote(row)}>编辑备注</Button>
      <Button type="link" danger onClick={() => void remove(row.enterprise_id)}>取消收藏</Button>
    </> : <Button type="link" onClick={() => setPartnerDetailId(row.enterprise_id)}>企业资料</Button> },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>客户与合作伙伴</Typography.Title>
          <Typography.Paragraph>管理企业收藏的合作对象，查看合作历史，并从伙伴发起合作消息。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="search-toolbar">
          <Input.Search
            value={query}
            allowClear
            onChange={(event) => setQuery(event.target.value)}
            onSearch={(value) => setAppliedQuery(value.trim())}
            placeholder="按企业名称或内部备注筛选"
            enterButton="筛选"
            maxLength={160}
          />
          <Select
            value={includeEnded ? "all" : "active"}
            onChange={(value) => setIncludeEnded(value === "all")}
            options={[
              { value: "active", label: "仅进行中的合作" },
              { value: "all", label: "包含已结束合作" },
            ]}
          />
        </div>
        <div className="panel-toolbar"><strong>收藏企业</strong><span className="page-note">共 {items.length} 家</span></div>
        <Table rowKey="enterprise_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 820 }} locale={{ emptyText: "暂无符合筛选条件的收藏企业" }} />
      </div>
      <div className="content-panel">
        <div className="panel-toolbar"><strong>合作关系</strong><span className="page-note">共 {relationships.length} 项</span></div>
        <Table
          rowKey="relationship_id"
          dataSource={relationships}
          loading={loading}
          pagination={{ pageSize: 10 }}
          locale={{ emptyText: "暂无符合筛选条件的合作关系" }}
          columns={[
            { title: "合作企业", dataIndex: "legal_name", key: "legal_name", render: (value: string, row) => <Button type="link" onClick={() => setPartnerDetailId(row.enterprise_id)}>{value}</Button> },
            { title: "关系类型", dataIndex: "relationship_type", key: "relationship_type", render: (value: string) => conversationTypeLabels[value] || value },
            { title: "状态", dataIndex: "relationship_status", key: "relationship_status", render: (value?: string) => <Tag color={value === "ended" ? "default" : "green"}>{value === "ended" ? "已结束" : "进行中"}</Tag> },
            { title: "方向", dataIndex: "direction", key: "direction", render: (value: string) => <Tag>{value === "initiated" ? "我方发起" : "对方发起"}</Tag> },
            { title: "建立时间", dataIndex: "accepted_at", key: "accepted_at", render: (value?: string) => value ? new Date(value).toLocaleDateString() : "—" },
            { title: "结束时间", dataIndex: "ended_at", key: "ended_at", render: (value?: string) => value ? new Date(value).toLocaleDateString() : "—" },
            { title: "操作", key: "action", render: (_, row) => <>
              {canWrite && <Button type="link" onClick={() => openMessage({ enterpriseId: row.enterprise_id, name: row.legal_name })}>发起消息</Button>}
              {canWrite && row.relationship_status === "active" && <Button type="link" danger onClick={() => { setEndTarget(row); setEndReason(""); }}>结束合作</Button>}
            </> },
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
      <Modal
        title="发起合作消息"
        open={Boolean(messageTarget)}
        onCancel={() => setMessageTarget(null)}
        onOk={() => void sendMessage()}
        confirmLoading={sending}
        okText="发送"
        width={560}
      >
        <div className="invite-field">
          <Typography.Text strong>接收企业</Typography.Text>
          <Input value={messageTarget?.name || ""} disabled />
        </div>
        <div className="invite-field">
          <Typography.Text strong>消息类型</Typography.Text>
          <Select
            style={{ width: "100%" }}
            value={messageType}
            onChange={setMessageType}
            options={Object.entries(conversationTypeLabels).map(([value, label]) => ({ value, label }))}
          />
        </div>
        <div className="invite-field">
          <Typography.Text strong>主题</Typography.Text>
          <Input value={messageSubject} maxLength={240} onChange={(event) => setMessageSubject(event.target.value)} />
        </div>
        <div className="invite-field">
          <Typography.Text strong>内容</Typography.Text>
          <Input.TextArea rows={5} maxLength={10000} value={messageBody} onChange={(event) => setMessageBody(event.target.value)} />
        </div>
        <Typography.Paragraph className="page-note">
          消息会持久化到 NOMI 站内合作消息；不代表邮件、短信或其他外部渠道已送达。对方需在其企业工作台查看并决定是否接受请求。
        </Typography.Paragraph>
      </Modal>
      <Modal
        title="结束合作关系"
        open={Boolean(endTarget)}
        onCancel={() => { setEndTarget(null); setEndReason(""); }}
        onOk={() => void endRelationship()}
        confirmLoading={ending}
        okText="确认结束"
        okButtonProps={{ danger: true }}
      >
        <Typography.Paragraph>
          结束后该合作将标记为“已结束”，历史记录仍保留；双方仍可在消息中心继续已有会话。
        </Typography.Paragraph>
        <div className="invite-field">
          <Typography.Text strong>结束原因（可选，最多 500 字）</Typography.Text>
          <Input.TextArea rows={3} maxLength={500} value={endReason} onChange={(event) => setEndReason(event.target.value)} />
        </div>
      </Modal>
    </>
  );
}
