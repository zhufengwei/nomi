"use client";

import { Alert, App, Button, Input, Modal, Select, Space, Table, Tag } from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import { platformFetch } from "@/lib/platform-admin-client";
import type { UserRow } from "@/lib/platform-admin-types";

export default function UsersPage() {
  const { message } = App.useApp();
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [accountStatus, setAccountStatus] = useState<string | undefined>();
  const [target, setTarget] = useState<UserRow | null>(null);
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const filters = useMemo(
    () => [
      { field: "q", operator: "contains" as const, value: submittedQ },
      { field: "account_status", operator: "eq" as const, value: accountStatus },
    ],
    [submittedQ, accountStatus],
  );

  const table = usePlatformTable<UserRow>("users", filters);

  const nextStatus = target?.account_status === "active" ? "disabled" : "active";

  const submit = async () => {
    if (!target) return;
    setSubmitting(true);
    try {
      await platformFetch(`platform/admin/users/${target.id}/status`, {
        method: "POST",
        body: JSON.stringify({ account_status: nextStatus, reason }),
      });
      message.success(`账号状态已更新为「${statusText(nextStatus)}」，并已写入审计记录`);
      setTarget(null);
      setReason("");
      void table.refetch();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "账号状态更新失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        title="用户管理"
        description="查看账号状态、身份映射、企业成员关系与平台角色，并执行停用 / 恢复。操作需要 platform_admin.manage，由 FastAPI 校验并写入审计。"
        status="real"
        apis={[
          "GET /api/v1/platform/admin/users",
          "GET /api/v1/platform/admin/users/{id}",
          "POST /api/v1/platform/admin/users/{id}/status",
        ]}
      />

      <div className="pa-toolbar">
        <Input.Search
          placeholder="搜索邮箱或显示名称"
          allowClear
          value={q}
          onChange={(event) => setQ(event.target.value)}
          onSearch={(value) => setSubmittedQ(value.trim())}
          style={{ maxWidth: 320 }}
        />
        <Select
          allowClear
          placeholder="账号状态"
          style={{ width: 160 }}
          value={accountStatus}
          onChange={setAccountStatus}
          options={[
            { value: "active", label: "启用" },
            { value: "disabled", label: "已停用" },
            { value: "locked", label: "已锁定" },
            { value: "pending", label: "待处理" },
            { value: "closed", label: "已关闭" },
          ]}
        />
        <Button
          onClick={() => {
            setQ("");
            setSubmittedQ("");
            setAccountStatus(undefined);
          }}
        >
          重置
        </Button>
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          刷新
        </Button>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="用户列表加载失败" description={table.error.message} />
      ) : null}

      <Table<UserRow>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1200 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 个账号`,
          onChange: table.setCurrent,
        }}
        columns={[
          {
            title: "账号",
            dataIndex: "email",
            render: (value: string | null, row) => value || row.display_name || row.id,
          },
          {
            title: "身份映射",
            dataIndex: "identity_provider",
            width: 150,
            render: (value: string) => <code className="pa-code">{value}</code>,
          },
          {
            title: "账号状态",
            dataIndex: "account_status",
            width: 110,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "企业成员关系",
            dataIndex: "enterprise_memberships",
            width: 260,
            render: (value: string | null) =>
              value ? value.split("；").map((item) => <Tag key={item}>{item}</Tag>) : "—",
          },
          {
            title: "平台角色",
            dataIndex: "platform_roles",
            width: 180,
            render: (value: string | null) =>
              value ? (
                value.split(", ").map((role) => (
                  <Tag color="blue" key={role}>
                    {role}
                  </Tag>
                ))
              ) : (
                "—"
              ),
          },
          {
            title: "创建时间",
            dataIndex: "created_at",
            width: 180,
            render: (value: string) => formatDateTime(value),
          },
          {
            title: "操作",
            key: "actions",
            width: 130,
            fixed: "right",
            render: (_, row) =>
              row.account_status === "active" || row.account_status === "disabled" ? (
                <Button
                  size="small"
                  danger={row.account_status === "active"}
                  onClick={() => {
                    setTarget(row);
                    setReason("");
                  }}
                >
                  {row.account_status === "active" ? "停用" : "恢复"}
                </Button>
              ) : (
                <Space>—</Space>
              ),
          },
        ]}
      />

      <Modal
        title={nextStatus === "disabled" ? "停用账号" : "恢复账号"}
        open={Boolean(target)}
        destroyOnHidden
        onCancel={() => setTarget(null)}
        onOk={() => void submit()}
        okText="确认"
        cancelText="取消"
        confirmLoading={submitting}
        okButtonProps={{ disabled: reason.trim().length < 3 }}
      >
        <p>
          目标账号：{target?.email || target?.display_name || target?.id}
          <br />
          服务端会拒绝停用当前操作人自己的账号。
        </p>
        <Input.TextArea
          rows={3}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder="变更原因（至少 3 个字符，将写入审计记录）"
          maxLength={2000}
          showCount
        />
      </Modal>
    </>
  );
}
