"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Alert, Button, Card, Form, Input, Modal, Space, Table, Tag, Typography, message,
} from "antd";

import { PageHeader } from "@/components/platform-page-header";
import { platformFetch } from "@/lib/platform-admin-client";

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
};

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿", pending_review: "待审核", published: "已发布",
  rejected: "已拒绝", withdrawn: "已撤回", archived: "已归档",
};

export default function NomiSitesPage() {
  const [rows, setRows] = useState<SiteRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [form] = Form.useForm<{ site_url: string; note?: string }>();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await platformFetch<{ items: SiteRow[] }>(
        "platform/admin/nomi-sites?limit=100&offset=0",
      );
      setRows(result.items);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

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
      await load();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "登记失败");
    } finally {
      setBusyId(null);
    }
  };

  const action = async (row: SiteRow, path: string, body?: unknown) => {
    setBusyId(row.id);
    try {
      await platformFetch(path, {
        method: "POST",
        ...(body ? { body: JSON.stringify(body) } : {}),
      });
      message.success("操作已完成");
      await load();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "操作失败");
    } finally {
      setBusyId(null);
    }
  };

  const review = (row: SiteRow, decision: "approve" | "reject" | "withdraw") => {
    Modal.confirm({
      title: decision === "approve" ? "确认发布该站点？" :
        decision === "reject" ? "拒绝当前快照？" : "确认撤回公开名录？",
      content: "请填写审核原因；发布仅代表允许公开展示，不代表工厂核验或认证。",
      okText: "确认",
      cancelText: "取消",
      onOk: async () => {
        await action(row, `platform/admin/nomi-sites/${row.id}/review`, {
          decision, reason: decision === "approve" ? "运营审核通过" :
            decision === "reject" ? "运营审核拒绝" : "运营人工撤回",
        });
      },
    });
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
        <Button onClick={() => void load()} loading={loading}>刷新列表</Button>
      </Space>
      {error ? <Alert type="error" showIcon message="名录加载失败" description={error} /> : null}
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
          { title: "最近拉取", dataIndex: "last_fetch_status", render: (value: string | null) => value || "未拉取" },
          { title: "来源点击", dataIndex: "click_total", width: 100 },
          {
            title: "操作", key: "actions", fixed: "right", width: 300,
            render: (_: unknown, row) => (
              <Space wrap>
                <Button size="small" loading={busyId === row.id}
                  onClick={() => void action(row, `platform/admin/nomi-sites/${row.id}/refresh`)}>刷新 Feed</Button>
                <Button size="small" type="primary" disabled={!row.last_fetch_status || row.last_fetch_status !== "success"}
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
      <Card size="small" style={{ marginTop: 16 }}>
        <Typography.Text type="secondary">
          仅展示已审核字段；不收录联系方式，不把网站自报内容标记为工厂核验事实。首次拉取失败不会自动发布。
        </Typography.Text>
      </Card>
    </>
  );
}
