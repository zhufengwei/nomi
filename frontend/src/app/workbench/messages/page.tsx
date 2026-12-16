"use client";

import {
  Alert, Badge, Button, Drawer, Empty, Input, List, Pagination, Segmented, Space, Spin, Tag, Typography,
} from "antd";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface Conversation {
  id: string;
  conversation_type: string;
  subject: string;
  status: string;
  box: "inbox" | "sent";
  counterparty_name: string;
  last_message_body?: string | null;
  last_message_at?: string | null;
  unread: boolean;
}
interface Message {
  id: string;
  sender_name: string;
  sender_kind: string;
  body: string;
  created_at: string;
}
interface ConversationDetail extends Conversation {
  messages: Message[];
}
interface InboxState {
  enterpriseId: string | null;
  items: Conversation[];
  error: string;
}

const typeLabels: Record<string, string> = {
  cooperation_request: "合作请求",
  purchase_inquiry: "采购询价",
  sourcing_request: "寻源需求",
  group_production_invitation: "拼单邀请",
};

const statusLabels: Record<string, string> = {
  open: "待处理",
  accepted: "已接受",
  declined: "已拒绝",
  closed: "已关闭",
};

export default function MessagesPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const [box, setBox] = useState<"inbox" | "sent">("inbox");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [state, setState] = useState<InboxState>({ enterpriseId: null, items: [], error: "" });
  const [selectedState, setSelectedState] = useState<{
    enterpriseId: string | null;
    box: "inbox" | "sent";
    detail: ConversationDetail | null;
  }>({ enterpriseId: null, box: "inbox", detail: null });
  const selected = selectedState.enterpriseId === selectedEnterpriseId && selectedState.box === box
    ? selectedState.detail
    : null;
  const [detailLoading, setDetailLoading] = useState(false);
  const [reply, setReply] = useState("");
  const [actionError, setActionError] = useState("");
  const [saving, setSaving] = useState(false);
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");
  const pageSize = 20;

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    const params = new URLSearchParams({
      enterprise_id: selectedEnterpriseId,
      box,
      limit: String(pageSize),
      offset: String((page - 1) * pageSize),
    });
    if (unreadOnly) params.set("unread_only", "true");
    apiFetch<{ items: Conversation[]; total: number }>(`workbench/messages?${params.toString()}`)
      .then((data) => {
        if (!active) return;
        setState({ enterpriseId: selectedEnterpriseId, items: data.items || [], error: "" });
        setTotal(data.total || 0);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setState({ enterpriseId: selectedEnterpriseId, items: [], error: apiErrorMessage(reason) });
        setTotal(0);
      });
    return () => { active = false; };
  }, [selectedEnterpriseId, box, page, unreadOnly, refreshKey]);

  async function openConversation(item: Conversation) {
    if (!selectedEnterpriseId) return;
    setSelectedState({ enterpriseId: selectedEnterpriseId, box, detail: null });
    setDetailLoading(true);
    setActionError("");
    try {
      const detail = await apiFetch<ConversationDetail>(
        `workbench/messages/${item.id}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      );
      await apiFetch<void>(
        `workbench/messages/${item.id}/read?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "POST" },
      );
      setSelectedState({ enterpriseId: selectedEnterpriseId, box, detail });
      setState((current) => ({
        ...current,
        items: current.items.map((row) => row.id === item.id ? { ...row, unread: false } : row),
      }));
    } catch (reason) {
      setActionError(apiErrorMessage(reason));
    } finally {
      setDetailLoading(false);
    }
  }

  async function sendReply() {
    if (!selected || !selectedEnterpriseId || !reply.trim()) return;
    setSaving(true);
    setActionError("");
    try {
      await apiFetch(`workbench/messages/${selected.id}/replies`, {
        method: "POST",
        body: JSON.stringify({ enterprise_id: selectedEnterpriseId, body: reply.trim() }),
      });
      const refreshed = await apiFetch<ConversationDetail>(
        `workbench/messages/${selected.id}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      );
      setSelectedState({ enterpriseId: selectedEnterpriseId, box, detail: refreshed });
      setReply("");
      setRefreshKey((current) => current + 1);
    } catch (reason) {
      setActionError(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  async function decide(decision: "accept" | "decline") {
    if (!selected || !selectedEnterpriseId) return;
    setSaving(true);
    setActionError("");
    try {
      await apiFetch(`workbench/messages/${selected.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ enterprise_id: selectedEnterpriseId, decision }),
      });
      const refreshed = await apiFetch<ConversationDetail>(
        `workbench/messages/${selected.id}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      );
      setSelectedState({ enterpriseId: selectedEnterpriseId, box, detail: refreshed });
      setState((current) => ({
        ...current,
        items: current.items.map((row) => row.id === selected.id ? { ...row, status: refreshed.status } : row),
      }));
      setRefreshKey((current) => current + 1);
    } catch (reason) {
      setActionError(apiErrorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>合作消息</Typography.Title>
          <Typography.Paragraph>管理采购询价、寻源需求、合作请求和拼单邀请。</Typography.Paragraph>
        </div>
        <Space wrap>
          <Button onClick={() => setRefreshKey((current) => current + 1)}>刷新</Button>
          <Segmented
            value={box}
            options={[{ label: "收件箱", value: "inbox" }, { label: "已发送", value: "sent" }]}
            onChange={(value) => { setBox(value as "inbox" | "sent"); setPage(1); }}
          />
        </Space>
      </div>
      {(error || actionError) && <Alert className="page-error" type="error" showIcon message={error || actionError} />}
      {!canWrite && (
        <Alert
          className="page-error"
          type="info"
          showIcon
          message="只读身份"
          description="当前企业身份为 Viewer，可以查看会话与消息历史，但不能发送回复或接受/拒绝合作请求。"
        />
      )}
      <div className="content-panel">
        <div className="panel-toolbar">
          <strong>{box === "inbox" ? "收到的消息" : "发出的消息"}</strong>
          <Space>
            <Button size="small" type={unreadOnly ? "primary" : "default"} onClick={() => { setUnreadOnly((current) => !current); setPage(1); }}>
              仅看未读
            </Button>
            <span className="page-note">共 {total} 条</span>
          </Space>
        </div>
        {loading ? <div className="panel-body"><Spin /></div> : items.length === 0 ? <div className="panel-body"><Empty description={unreadOnly ? "没有未读消息" : "暂无合作消息"} /></div> : (
          <List
            dataSource={items}
            renderItem={(item) => (
              <List.Item className="message-row" onClick={() => void openConversation(item)}>
                <List.Item.Meta
                  title={<Space><strong>{item.subject}</strong>{item.unread && <Badge status="processing" text="未读" />}<Tag>{typeLabels[item.conversation_type] || item.conversation_type}</Tag></Space>}
                  description={<><div>{item.counterparty_name}</div><div className="table-subtext">{item.last_message_body || "暂无消息内容"}</div></>}
                />
                <Space direction="vertical" align="end">
                  <Tag>{statusLabels[item.status] || item.status}</Tag>
                  <span className="table-subtext">{item.last_message_at ? new Date(item.last_message_at).toLocaleString() : "—"}</span>
                </Space>
              </List.Item>
            )}
          />
        )}
        {total > pageSize && (
          <div className="panel-body" style={{ display: "flex", justifyContent: "flex-end" }}>
            <Pagination current={page} pageSize={pageSize} total={total} showSizeChanger={false} onChange={setPage} />
          </div>
        )}
      </div>
      <Drawer
        title={selected?.subject || "合作消息"}
        open={Boolean(selected) || detailLoading}
        onClose={() => setSelectedState({ enterpriseId: selectedEnterpriseId, box, detail: null })}
        size={560}
      >
        {detailLoading ? <Spin /> : selected ? (
          <>
            <div className="page-note">{selected.counterparty_name} · {typeLabels[selected.conversation_type] || selected.conversation_type} · {statusLabels[selected.status] || selected.status}</div>
            <List
              className="message-thread"
              dataSource={selected.messages}
              renderItem={(message) => (
                <List.Item>
                  <List.Item.Meta
                    title={<Space><strong>{message.sender_name}</strong><span className="table-subtext">{new Date(message.created_at).toLocaleString()}</span></Space>}
                    description={<div className="message-bubble">{message.body}</div>}
                  />
                </List.Item>
              )}
            />
            {canWrite && box === "inbox" && selected.status === "open" && (
              <Space style={{ marginBottom: 16 }}>
                <Button type="primary" loading={saving} onClick={() => void decide("accept")}>接受请求</Button>
                <Button danger loading={saving} onClick={() => void decide("decline")}>拒绝请求</Button>
              </Space>
            )}
            {canWrite ? (
              <>
                <Input.TextArea value={reply} onChange={(event) => setReply(event.target.value)} rows={4} maxLength={10000} placeholder="输入回复内容…" />
                <Button type="primary" style={{ marginTop: 12 }} loading={saving} disabled={!reply.trim()} onClick={() => void sendReply()}>发送回复</Button>
              </>
            ) : (
              <Typography.Paragraph className="page-note">只读身份不能回复；如需参与协作，请联系企业 Owner/Admin 调整成员角色。</Typography.Paragraph>
            )}
          </>
        ) : <Empty description="无法读取消息详情" />}
      </Drawer>
    </>
  );
}
