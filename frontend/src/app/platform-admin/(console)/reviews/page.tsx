"use client";

import {
  Alert,
  App,
  Button,
  Drawer,
  Input,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformGet, usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import { platformFetch } from "@/lib/platform-admin-client";
import type { ReviewRow } from "@/lib/platform-admin-types";

type ReviewDetail = {
  id: string;
  application_kind: string;
  enterprise_id: string | null;
  status: string;
  current_revision_no: number;
  submitted_at: string | null;
  updated_at: string;
  revision_id: string | null;
  revision_no: number | null;
  payload: Record<string, unknown> | null;
  content_sha256: string | null;
  revision_submitted_at: string | null;
  review_events: Array<{
    id: string;
    action: string;
    comment: string | null;
    created_at: string;
  }>;
};

type ReviewAction = "start-review" | "approve" | "reject" | "request-supplement";

const ACTION_ENDPOINTS: Record<ReviewAction, string> = {
  "start-review": "start-review",
  approve: "approve",
  reject: "reject",
  "request-supplement": "request-supplement",
};

const ACTION_LABELS: Record<ReviewAction, string> = {
  "start-review": "开始审核",
  approve: "通过",
  reject: "拒绝",
  "request-supplement": "要求补材料",
};

export default function ReviewsPage() {
  const { message } = App.useApp();
  const [pendingOnly, setPendingOnly] = useState(true);
  const [status, setStatus] = useState<string | undefined>();
  const [action, setAction] = useState<ReviewAction | null>(null);
  const [target, setTarget] = useState<ReviewRow | null>(null);
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);

  const filters = useMemo(
    () => [
      { field: "pending", operator: "eq" as const, value: pendingOnly ? true : undefined },
      { field: "status", operator: "eq" as const, value: status },
    ],
    [pendingOnly, status],
  );

  const table = usePlatformTable<ReviewRow>("reviews", filters);
  const detail = usePlatformGet<ReviewDetail>(
    detailId ? `platform/supplier-applications/${detailId}` : null,
  );

  const requiresComment =
    action === "reject" || action === "request-supplement" || action === "approve";

  const submit = async () => {
    if (!action || !target) return;
    setSubmitting(true);
    try {
      await platformFetch(
        `platform/supplier-applications/${target.id}/${ACTION_ENDPOINTS[action]}`,
        {
          method: "POST",
          body: JSON.stringify({ comment: comment.trim() || null }),
        },
      );
      message.success(`${ACTION_LABELS[action]}成功，已写入审计记录`);
      setAction(null);
      setTarget(null);
      setComment("");
      void table.refetch();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "审核操作失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        title="审核中心"
        description="待办申请、审核记录与拒绝原因。审核动作调用既有平台审核 API；每次动作由 FastAPI 校验权限并写入平台审计。"
        status="real"
        apis={[
          "GET /api/v1/platform/admin/reviews",
          "GET /api/v1/platform/supplier-applications/{id}",
          "POST /api/v1/platform/supplier-applications/{id}/start-review",
          "POST /api/v1/platform/supplier-applications/{id}/approve",
          "POST /api/v1/platform/supplier-applications/{id}/reject",
          "POST /api/v1/platform/supplier-applications/{id}/request-supplement",
        ]}
      />

      <div className="pa-toolbar">
        <Space>
          <span>只看待办</span>
          <Switch checked={pendingOnly} onChange={setPendingOnly} />
        </Space>
        <Select
          allowClear
          placeholder="申请状态"
          style={{ width: 170 }}
          value={status}
          onChange={setStatus}
          options={[
            { value: "submitted", label: "已提交" },
            { value: "under_review", label: "审核中" },
            { value: "supplement_required", label: "待补材料" },
            { value: "approved", label: "已通过" },
            { value: "rejected", label: "已拒绝" },
          ]}
        />
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          刷新
        </Button>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="审核列表加载失败" description={table.error.message} />
      ) : null}

      <Table<ReviewRow>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1240 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 条申请`,
          onChange: table.setCurrent,
        }}
        columns={[
          {
            title: "申请编号",
            dataIndex: "id",
            width: 120,
            render: (value: string) => (
              <Typography.Text code>{value.slice(0, 8)}…</Typography.Text>
            ),
          },
          {
            title: "企业",
            dataIndex: "enterprise_name",
            width: 220,
            render: (value: string | null, row) => value || row.applicant_email || "—",
          },
          {
            title: "类型",
            dataIndex: "application_kind",
            width: 100,
            render: (value: string) => (value === "new_supplier" ? "新供应商" : "既有工厂"),
          },
          {
            title: "状态",
            dataIndex: "status",
            width: 130,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "提交时间",
            dataIndex: "submitted_at",
            width: 165,
            render: (value: string | null) => formatDateTime(value),
          },
          {
            title: "审核记录",
            dataIndex: "review_event_count",
            width: 90,
            align: "right",
          },
          {
            title: "最近审核",
            dataIndex: "latest_review",
            width: 195,
            render: (value: string | null) => value || "—",
          },
          {
            title: "操作",
            key: "actions",
            width: 240,
            fixed: "right",
            render: (_, row) => (
              <Space wrap size={4}>
                <Button size="small" onClick={() => setDetailId(row.id)}>
                  详情
                </Button>
                {row.status === "submitted" ? (
                  <Button
                    size="small"
                    type="primary"
                    onClick={() => {
                      setTarget(row);
                      setAction("start-review");
                      setComment("");
                    }}
                  >
                    开始审核
                  </Button>
                ) : null}
                {row.status === "under_review" ? (
                  <>
                    <Button
                      size="small"
                      type="primary"
                      onClick={() => {
                        setTarget(row);
                        setAction("approve");
                        setComment("");
                      }}
                    >
                      通过
                    </Button>
                    <Button
                      size="small"
                      danger
                      onClick={() => {
                        setTarget(row);
                        setAction("reject");
                        setComment("");
                      }}
                    >
                      拒绝
                    </Button>
                    <Button
                      size="small"
                      onClick={() => {
                        setTarget(row);
                        setAction("request-supplement");
                        setComment("");
                      }}
                    >
                      补材料
                    </Button>
                  </>
                ) : null}
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={action ? ACTION_LABELS[action] : ""}
        open={Boolean(action)}
        destroyOnHidden
        onCancel={() => setAction(null)}
        onOk={() => void submit()}
        okText="确认"
        cancelText="取消"
        confirmLoading={submitting}
        okButtonProps={{ disabled: requiresComment && comment.trim().length < 1 }}
      >
        <p>
          申请：{target?.id.slice(0, 8)}…（{target?.enterprise_name || target?.applicant_email}）
        </p>
        {action === "reject" || action === "request-supplement" ? (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message="拒绝或要求补材料必须填写原因，原因会展示给企业并写入审核记录。"
          />
        ) : null}
        <Input.TextArea
          rows={4}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          placeholder={requiresComment ? "审核意见 / 原因" : "可选审核意见"}
          maxLength={5000}
          showCount
        />
      </Modal>

      <Drawer
        title={detailId ? `申请详情 · ${detailId.slice(0, 8)}…` : "申请详情"}
        width={720}
        open={Boolean(detailId)}
        onClose={() => setDetailId(null)}
      >
        {detail.error ? (
          <Alert type="error" showIcon message="详情加载失败" description={detail.error.message} />
        ) : null}
        {detail.data ? (
          <>
            <Space wrap style={{ marginBottom: 12 }}>
              <Tag color={statusColor(detail.data.status)}>{statusText(detail.data.status)}</Tag>
              <Tag>版本 {detail.data.current_revision_no}</Tag>
              <Tag>提交 {formatDateTime(detail.data.submitted_at)}</Tag>
              <Tag>更新 {formatDateTime(detail.data.updated_at)}</Tag>
            </Space>
            <Typography.Title level={5}>审核记录</Typography.Title>
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={detail.data.review_events}
              locale={{ emptyText: "暂无审核记录" }}
              columns={[
                {
                  title: "动作",
                  dataIndex: "action",
                  width: 150,
                  render: (value: string) => statusText(value),
                },
                {
                  title: "意见",
                  dataIndex: "comment",
                  render: (value: string | null) => value || "—",
                },
                {
                  title: "时间",
                  dataIndex: "created_at",
                  width: 180,
                  render: (value: string) => formatDateTime(value),
                },
              ]}
            />
            <Typography.Title level={5} style={{ marginTop: 20 }}>
              不可变提交快照
            </Typography.Title>
            <Typography.Paragraph type="secondary">
              revision #{detail.data.revision_no} · sha256 {detail.data.content_sha256 || "—"}
            </Typography.Paragraph>
            <pre
              style={{
                background: "#eef2f5",
                padding: 12,
                maxHeight: 360,
                overflow: "auto",
                fontSize: 12,
              }}
            >
              {JSON.stringify(detail.data.payload ?? {}, null, 2)}
            </pre>
          </>
        ) : null}
      </Drawer>
    </>
  );
}
