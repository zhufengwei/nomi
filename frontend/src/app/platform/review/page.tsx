"use client";

import { Alert, App as AntApp, Button, Descriptions, Drawer, Input, List, Modal, Space, Spin, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { apiErrorMessage, apiFetch } from "@/lib/api";

interface QueueItem {
  id: string;
  application_kind: string;
  enterprise_id: string;
  target_factory_profile_id?: string | null;
  status: "submitted" | "under_review" | "supplement_required" | "approved" | "rejected";
  current_revision_no: number;
  submitted_at?: string | null;
  updated_at: string;
}
interface ReviewEvent {
  id: string;
  revision_id: string;
  action: string;
  comment?: string | null;
  created_at: string;
}
interface ApplicationDetail extends QueueItem {
  revision_id?: string | null;
  revision_no?: number | null;
  payload?: Record<string, unknown> | null;
  content_sha256?: string | null;
  revision_submitted_at?: string | null;
  review_events: ReviewEvent[];
}
interface Attachment {
  id: string;
  step_code: string;
  file_name: string;
  detected_mime_type: string;
  file_size_bytes: number;
  sha256: string;
  attachment_status: string;
  scan_status: string;
  created_at: string;
}
type ReviewAction = "start-review" | "request-supplement" | "approve" | "reject";

const statusLabels: Record<string, string> = {
  submitted: "待审核",
  under_review: "审核中",
  supplement_required: "待补充",
  approved: "已通过",
  rejected: "已拒绝",
};

export default function PlatformReviewPage() {
  const { account, loading: authLoading } = useAuth();
  const { message } = AntApp.useApp();
  const router = useRouter();
  const [items, setItems] = useState<QueueItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ApplicationDetail | null>(null);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [action, setAction] = useState<ReviewAction | null>(null);
  const [comment, setComment] = useState("");
  const [actionBusy, setActionBusy] = useState(false);

  useEffect(() => {
    if (!authLoading && !account) router.replace("/login");
  }, [account, authLoading, router]);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const result = await apiFetch<{ items: QueueItem[] }>("platform/supplier-applications?limit=100&offset=0");
      setItems(result.items || []);
    } catch (reason) {
      setError(apiErrorMessage(reason));
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (authLoading || !account) return;
    let active = true;
    apiFetch<{ items: QueueItem[] }>("platform/supplier-applications?limit=100&offset=0")
      .then((result) => { if (active) setItems(result.items || []); })
      .catch((reason: unknown) => { if (active) { setError(apiErrorMessage(reason)); setItems([]); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [authLoading, account]);

  async function openDetail(applicationId: string) {
    setSelectedId(applicationId);
    setDetail(null);
    setAttachments([]);
    setDetailLoading(true);
    setDetailError("");
    const [detailResult, attachmentResult] = await Promise.allSettled([
      apiFetch<ApplicationDetail>(`platform/supplier-applications/${applicationId}`),
      apiFetch<{ items: Attachment[] }>(`platform/supplier-applications/${applicationId}/attachments`),
    ]);
    if (detailResult.status === "fulfilled") setDetail(detailResult.value);
    else setDetailError(apiErrorMessage(detailResult.reason));
    if (attachmentResult.status === "fulfilled") setAttachments(attachmentResult.value.items || []);
    else if (detailResult.status === "fulfilled") message.warning(`附件列表读取失败：${apiErrorMessage(attachmentResult.reason)}`);
    setDetailLoading(false);
  }

  function beginAction(nextAction: ReviewAction) {
    setAction(nextAction);
    setComment("");
  }

  async function performAction() {
    if (!selectedId || !action) return;
    if (["request-supplement", "reject"].includes(action) && comment.trim().length < 3) {
      message.warning("请填写至少 3 个字符的原因");
      return;
    }
    setActionBusy(true);
    try {
      await apiFetch(`platform/supplier-applications/${selectedId}/${action}`, {
        method: "POST",
        body: JSON.stringify({ comment: comment.trim() || null }),
      });
      setAction(null);
      message.success("审核操作已提交");
      await loadQueue();
      await openDetail(selectedId);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setActionBusy(false);
    }
  }

  const columns: ColumnsType<QueueItem> = [
    { title: "申请编号", dataIndex: "id", key: "id", render: (value: string) => <span className="hash-text">{value.slice(0, 12)}</span> },
    { title: "申请类型", dataIndex: "application_kind", key: "application_kind" },
    { title: "企业 ID", dataIndex: "enterprise_id", key: "enterprise_id", render: (value: string) => <span className="hash-text">{value.slice(0, 12)}</span> },
    { title: "状态", dataIndex: "status", key: "status", render: (value: string) => <Tag color={value === "under_review" ? "processing" : "default"}>{statusLabels[value] || value}</Tag> },
    { title: "当前版本", dataIndex: "current_revision_no", key: "current_revision_no" },
    { title: "提交时间", dataIndex: "submitted_at", key: "submitted_at", render: (value?: string | null) => value ? new Date(value).toLocaleString() : "—" },
    { title: "操作", key: "action", render: (_, row) => <Button type="link" onClick={() => void openDetail(row.id)}>查看申请</Button> },
  ];

  if (authLoading || !account) return <div className="auth-screen"><Spin size="large" /></div>;

  return (
    <main className="platform-page">
      <header className="platform-header">
        <div>
          <div className="brand-name">NOMI · 平台运营</div>
          <Typography.Title level={2}>供应商入库审核</Typography.Title>
          <Typography.Paragraph>查看企业提交的不可变申请版本、附件与审核事件。审核操作由服务端平台权限控制。</Typography.Paragraph>
        </div>
        <Space>
          <Button onClick={() => router.push("/workbench")}>企业工作台</Button>
          <Button onClick={() => void loadQueue()}>刷新队列</Button>
        </Space>
      </header>
      {error && <Alert type="error" showIcon message={error} description="当前账号可能没有 supplier_application.read 平台权限；企业成员身份不会自动授予平台审核权限。" />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>待处理申请</strong><span className="page-note">共 {items.length} 项 · 仅显示待审核与审核中</span></div>
        <Table rowKey="id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 20 }} scroll={{ x: 1050 }} />
      </div>
      <Drawer title="入库申请详情" open={Boolean(selectedId)} onClose={() => setSelectedId(null)} width={860}>
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <Space direction="vertical" size={18} style={{ width: "100%" }}>
            <Descriptions bordered size="small" column={1} items={[
              { key: "id", label: "申请编号", children: detail.id },
              { key: "enterprise", label: "企业 ID", children: detail.enterprise_id },
              { key: "kind", label: "申请类型", children: detail.application_kind },
              { key: "status", label: "当前状态", children: statusLabels[detail.status] || detail.status },
              { key: "revision", label: "当前提交版本", children: detail.revision_no ?? detail.current_revision_no },
              { key: "hash", label: "版本 SHA-256", children: <span className="hash-text">{detail.content_sha256 || "—"}</span> },
              { key: "submitted", label: "提交时间", children: detail.revision_submitted_at ? new Date(detail.revision_submitted_at).toLocaleString() : "—" },
            ]} />
            <section>
              <Typography.Title level={5}>企业提交资料快照</Typography.Title>
              <pre className="json-preview">{JSON.stringify(detail.payload || {}, null, 2)}</pre>
            </section>
            <section>
              <Typography.Title level={5}>当前版本附件</Typography.Title>
              <List
                dataSource={attachments}
                locale={{ emptyText: "当前提交版本没有可展示的附件" }}
                renderItem={(item) => (
                  <List.Item>
                    <List.Item.Meta
                      title={item.file_name}
                      description={`${item.step_code} · ${item.detected_mime_type} · ${Math.ceil(item.file_size_bytes / 1024)} KB · 扫描：${item.scan_status}`}
                    />
                    {item.scan_status === "clean" && item.attachment_status === "available"
                      ? <a href={`/api/backend/platform/supplier-applications/${detail.id}/attachments/${item.id}/download`} target="_blank" rel="noreferrer">下载附件</a>
                      : <Tag color="warning">不可下载</Tag>}
                  </List.Item>
                )}
              />
            </section>
            <section>
              <Typography.Title level={5}>审核记录</Typography.Title>
              <List
                dataSource={detail.review_events || []}
                locale={{ emptyText: "暂无审核记录" }}
                renderItem={(event) => (
                  <List.Item>
                    <List.Item.Meta
                      title={`${event.action} · ${new Date(event.created_at).toLocaleString()}`}
                      description={event.comment || "无备注"}
                    />
                  </List.Item>
                )}
              />
            </section>
            <Space wrap>
              {detail.status === "submitted" && <Button type="primary" onClick={() => beginAction("start-review")}>开始审核</Button>}
              {detail.status === "under_review" && <>
                <Button onClick={() => beginAction("request-supplement")}>要求补充</Button>
                <Button type="primary" onClick={() => beginAction("approve")}>审核通过</Button>
                <Button danger onClick={() => beginAction("reject")}>拒绝申请</Button>
              </>}
            </Space>
            <Alert type="info" showIcon message="平台审核只判断申报材料与入库规则，不代表现场核验、第三方认证、检验或质量担保。" />
          </Space>
        ) : null}
      </Drawer>
      <Modal
        title={({ "start-review": "开始审核", "request-supplement": "要求补充资料", approve: "审核通过", reject: "拒绝申请" } as Record<string, string>)[action || ""] || "审核操作"}
        open={Boolean(action)}
        onCancel={() => setAction(null)}
        onOk={() => void performAction()}
        confirmLoading={actionBusy}
        okText="确认提交"
      >
        <div className="invite-field">
          <Typography.Text strong>{action === "request-supplement" || action === "reject" ? "原因（必填）" : "审核备注（可选）"}</Typography.Text>
          <Input.TextArea rows={4} maxLength={5000} value={comment} onChange={(event) => setComment(event.target.value)} />
        </div>
      </Modal>
    </main>
  );
}
