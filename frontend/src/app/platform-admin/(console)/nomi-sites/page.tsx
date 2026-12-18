"use client";

import { useState } from "react";
import {
  Alert, Button, Card, Form, Input, Modal, Space, Table, Tag, Typography, message,
} from "antd";

import { PageHeader } from "@/components/platform-page-header";
import { platformFetch } from "@/lib/platform-admin-client";
import { usePlatformGet } from "@/hooks/use-platform";

type SiteRow = {
  id: string;
  slug: string;
  site_url: string;
  feed_url: string;
  status: string;
  name_zh: string | null;
  name_en: string | null;
  last_fetch_at: string | null;
  last_fetch_status: string | null;
  last_fetch_error: string | null;
  reviewed_at: string | null;
  click_total: number;
  latest_snapshot_review_status: string | null;
};

type SiteDetail = SiteRow & {
  consent_version: string | null;
  consent_accepted_at: string | null;
  review_note: string | null;
  last_fetch_error: string | null;
  latest_snapshot: { payload: Record<string, unknown>; review_status: string } | null;
  click_stats: { total: number; last_7_days: number; last_30_days: number; last_click_at: string | null };
  review_history: Array<{ action: string; outcome: string; metadata: Record<string, unknown>; occurred_at: string; actor_account_id: string | null }>;
};

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿", pending_review: "待审核", published: "已发布",
  rejected: "已拒绝", withdrawn: "已撤回", archived: "已归档",
};

export default function NomiSitesPage() {
  const [open, setOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [detail, setDetail] = useState<SiteDetail | null>(null);
  const [reviewTarget, setReviewTarget] = useState<{ row: SiteRow; decision: "approve" | "reject" | "withdraw" } | null>(null);
  const [reviewReason, setReviewReason] = useState("");
  const [form] = Form.useForm<{ site_url: string; note?: string }>();
  const { data, loading, error, reload } = usePlatformGet<{ items: SiteRow[] }>(
    "platform/admin/nomi-sites?limit=100&offset=0",
  );
  const rows = data?.items ?? [];

  const createSite = async () => {
    const values = await form.validateFields();
    setBusyId("create");
    try {
      const result = await platformFetch<{ fetch_status: string }>(
        "platform/admin/nomi-sites",
        { method: "POST", body: JSON.stringify(values) },
      );
      message.success(result.fetch_status === "success"
        ? "站点已登记，Feed 快照等待审核"
        : `站点已登记，首次拉取状态：${result.fetch_status}`);
      setOpen(false);
      form.resetFields();
      reload();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "登记失败");
    } finally {
      setBusyId(null);
    }
  };

  const action = async (row: SiteRow, path: string, body?: unknown): Promise<boolean> => {
    setBusyId(row.id);
    try {
      await platformFetch(path, {
        method: "POST",
        ...(body ? { body: JSON.stringify(body) } : {}),
      });
      message.success("操作已完成");
      reload();
      return true;
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "操作失败");
      return false;
    } finally {
      setBusyId(null);
    }
  };

  const viewDetail = async (row: SiteRow) => {
    setBusyId(row.id);
    try {
      const result = await platformFetch<SiteDetail>(`platform/admin/nomi-sites/${row.id}`);
      setDetail(result);
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "详情加载失败");
    } finally {
      setBusyId(null);
    }
  };

  const review = (row: SiteRow, decision: "approve" | "reject" | "withdraw") => {
    setReviewReason("");
    setReviewTarget({ row, decision });
  };

  return (
    <>
      <PageHeader
        title="独立站名录"
        description="登记独立站公开 Feed，人工审核后发布；名录数据与 NOMI 企业/工厂核心档案隔离。"
        status="partial"
        statusNote="V1 后端接口已接入；前端管理功能处于首版，待 CI 与联调验证。"
        apis={[
          "GET /api/v1/platform/admin/nomi-sites",
          "POST /api/v1/platform/admin/nomi-sites",
          "POST /api/v1/platform/admin/nomi-sites/{id}/refresh",
          "POST /api/v1/platform/admin/nomi-sites/{id}/review",
        ]}
      />
      <Space style={{ marginBottom: 16 }} wrap>
        <Button type="primary" onClick={() => setOpen(true)}>登记独立站</Button>
        <Button onClick={reload} loading={loading}>刷新列表</Button>
      </Space>
      {error ? <Alert type="error" showIcon message="名录加载失败" description={error.message} /> : null}
      <Table<SiteRow>
        rowKey="id"
        loading={loading}
        dataSource={rows}
        scroll={{ x: 1050 }}
        pagination={{ pageSize: 20 }}
        columns={[
          {
            title: "站点", dataIndex: "site_url",
            render: (value: string, row) => (
              <Space direction="vertical" size={0}>
                <Typography.Text strong>{row.name_zh || row.name_en || value}</Typography.Text>
                <Typography.Link href={value} target="_blank" rel="noreferrer">{value}</Typography.Link>
              </Space>
            ),
          },
          {
            title: "状态", dataIndex: "status",
            render: (value: string) => <Tag color={value === "published" ? "green" : value === "pending_review" ? "gold" : "default"}>{STATUS_LABEL[value] || value}</Tag>,
          },
          {
            title: "最近拉取", dataIndex: "last_fetch_status",
            render: (value: string | null, row) => (
              <Space direction="vertical" size={0}>
                <span>{value || "未拉取"}</span>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {row.last_fetch_at ? new Date(row.last_fetch_at).toLocaleString() : "—"}
                </Typography.Text>
              </Space>
            ),
          },
          {
            title: "最近审核", dataIndex: "reviewed_at",
            render: (value: string | null) => value ? new Date(value).toLocaleString() : "—",
          },
          { title: "来源点击", dataIndex: "click_total", width: 100 },
          {
            title: "操作", key: "actions", fixed: "right", width: 300,
            render: (_: unknown, row) => (
              <Space wrap>
                <Button size="small" loading={busyId === row.id} onClick={() => void viewDetail(row)}>查看快照</Button>
                <Button size="small" loading={busyId === row.id}
                  onClick={() => void action(row, `platform/admin/nomi-sites/${row.id}/refresh`)}>刷新 Feed</Button>
                <Button size="small" type="primary" disabled={row.latest_snapshot_review_status !== "pending_review" || row.last_fetch_status !== "success"}
                  onClick={() => review(row, "approve")}>通过发布</Button>
                <Button size="small" danger onClick={() => review(row, row.status === "published" ? "withdraw" : "reject")}>
                  {row.status === "published" ? "下架" : "拒绝"}
                </Button>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        title="登记独立站"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => void createSite()}
        confirmLoading={busyId === "create"}
        okText="登记并拉取"
        cancelText="取消"
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item name="site_url" label="官网公开网址" rules={[
            { required: true, message: "请输入官网网址" },
            { type: "url", message: "请输入有效的网址" },
          ]}>
            <Input placeholder="https://www.example.com" />
          </Form.Item>
          <Form.Item name="note" label="运营备注">
            <Input.TextArea rows={3} maxLength={2000} />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        title={reviewTarget?.decision === "approve" ? "审核并发布站点" :
          reviewTarget?.decision === "reject" ? "拒绝当前快照" : "撤回公开名录"}
        open={reviewTarget !== null}
        onCancel={() => setReviewTarget(null)}
        onOk={async () => {
          if (!reviewTarget || reviewReason.trim().length < 3) {
            message.error("请填写至少 3 个字符的审核原因");
            return;
          }
          const succeeded = await action(
            reviewTarget.row,
            `platform/admin/nomi-sites/${reviewTarget.row.id}/review`,
            { decision: reviewTarget.decision, reason: reviewReason.trim() },
          );
          if (succeeded) setReviewTarget(null);
        }}
        confirmLoading={busyId === reviewTarget?.row.id}
        okText="确认提交"
        cancelText="取消"
        destroyOnClose
      >
        <Space direction="vertical" style={{ width: "100%" }}>
          <Typography.Text>
            {reviewTarget?.decision === "approve"
              ? "发布仅代表允许公开展示，不代表 NOMI 对工厂进行核验或认证。"
              : reviewTarget?.decision === "reject"
                ? "拒绝本次待审核快照；已有的已批准公开版本不会因此被覆盖。"
                : "撤回后该站点将从公开名录隐藏。"}
          </Typography.Text>
          <Input.TextArea
            value={reviewReason}
            onChange={(event) => setReviewReason(event.target.value)}
            rows={4}
            maxLength={2000}
            showCount
            placeholder="填写审核原因（至少 3 个字符）"
          />
        </Space>
      </Modal>
      <Modal title="独立站收录详情 / Feed 快照" open={detail !== null} onCancel={() => setDetail(null)} footer={null} width={820} destroyOnClose>
        {detail ? (
          <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Typography.Text strong>{detail.name_zh || detail.name_en || detail.site_url}</Typography.Text>
            <Typography.Text type="secondary">Feed：{detail.feed_url}</Typography.Text>
            <Typography.Text>授权版本：{detail.consent_version || "—"}；授权时间：{detail.consent_accepted_at || "—"}</Typography.Text>
            <Typography.Text>最近审核备注：{detail.review_note || "—"}</Typography.Text>
            <Typography.Text>来源点击：总计 {detail.click_stats.total} 次 / 近 7 天 {detail.click_stats.last_7_days} 次 / 近 30 天 {detail.click_stats.last_30_days} 次</Typography.Text>
            <Typography.Text type="secondary">最近点击：{detail.click_stats.last_click_at || "—"}</Typography.Text>
            <Typography.Text strong>最近运营审计记录</Typography.Text>
            {detail.review_history.map((event, index) => (
              <Typography.Text key={`${event.action}-${event.occurred_at}-${index}`}>
                {event.action} · {event.outcome} · {new Date(event.occurred_at).toLocaleString()}
              </Typography.Text>
            ))}
            {detail.last_fetch_error ? <Alert type="warning" message={detail.last_fetch_error} /> : null}
            <Typography.Text strong>最新原始快照（仅平台运营可见）</Typography.Text>
            <pre style={{ maxHeight: 420, overflow: "auto", padding: 16, background: "#f8fafc", borderRadius: 8, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {detail.latest_snapshot ? JSON.stringify(detail.latest_snapshot.payload, null, 2) : "尚无有效快照"}
            </pre>
          </Space>
        ) : null}
      </Modal>
      <Card size="small" style={{ marginTop: 16 }}>
        <Typography.Text type="secondary">
          仅展示已审核字段；不收录联系方式，不把网站自报内容标记为工厂核验事实。首次拉取失败不会自动发布。
        </Typography.Text>
      </Card>
    </>
  );
}
