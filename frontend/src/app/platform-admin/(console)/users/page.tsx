"use client";

import { Alert, App, Button, Input, Modal, Select, Space, Table, Tag } from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import { platformFetch } from "@/lib/platform-admin-client";
import type { UserDetail, UserRow } from "@/lib/platform-admin-types";

export default function UsersPage() {
  const { message } = App.useApp();
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [accountStatus, setAccountStatus] = useState<string | undefined>();
  const [target, setTarget] = useState<UserRow | null>(null);
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [roleUser, setRoleUser] = useState<UserRow | null>(null);
  const [userDetail, setUserDetail] = useState<UserDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [revokeTarget, setRevokeTarget] = useState<
    UserDetail["platform_roles"][number] | null
  >(null);
  const [revokeReason, setRevokeReason] = useState("");
  const [revoking, setRevoking] = useState(false);

  const loadUserDetail = async (userId: string) => {
    setDetailLoading(true);
    try {
      const detail = await platformFetch<UserDetail>(`platform/admin/users/${userId}`);
      setUserDetail(detail);
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "用户详情加载失败");
    } finally {
      setDetailLoading(false);
    }
  };

  const openRoles = (row: UserRow) => {
    setRoleUser(row);
    setUserDetail(null);
    setRevokeTarget(null);
    void loadUserDetail(row.id);
  };

  const submitRevoke = async () => {
    if (!roleUser || !revokeTarget) return;
    setRevoking(true);
    try {
      await platformFetch(
        `platform/admin/users/${roleUser.id}/platform-roles/${revokeTarget.id}/revoke`,
        {
          method: "POST",
          body: JSON.stringify({ reason: revokeReason }),
        },
      );
      message.success("平台角色已撤销并写入审计记录；如账号不再需要平台权限，可继续停用账号");
      setRevokeTarget(null);
      setRevokeReason("");
      await loadUserDetail(roleUser.id);
      void table.refetch();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "撤销平台角色失败");
    } finally {
      setRevoking(false);
    }
  };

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
        description="查看账号状态、身份映射、企业成员关系与平台角色，并执行平台角色撤销（离岗）与停用 / 恢复。停用需要 platform_admin.manage；撤销平台角色需要窄权限 platform_access.offboard（不会授予 platform_access.manage），由 FastAPI 逐接口校验并写入审计。离岗应先撤销平台角色，再停用账号。"
        status="real"
        apis={[
          "GET /api/v1/platform/admin/users",
          "GET /api/v1/platform/admin/users/{id}",
          "POST /api/v1/platform/admin/users/{id}/status",
          "POST /api/v1/platform/admin/users/{id}/platform-roles/{assignment_id}/revoke",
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
            width: 190,
            fixed: "right",
            render: (_, row) => (
              <Space wrap>
                <Button size="small" onClick={() => openRoles(row)}>
                  角色 / 离岗
                </Button>
                {row.account_status === "active" || row.account_status === "disabled" ? (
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
                ) : null}
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={`平台角色与离岗 · ${roleUser?.email || roleUser?.display_name || roleUser?.id || ""}`}
        open={Boolean(roleUser)}
        destroyOnHidden
        width={760}
        footer={
          <Button
            onClick={() => {
              setRoleUser(null);
              setUserDetail(null);
              setRevokeTarget(null);
            }}
          >
            关闭
          </Button>
        }
        onCancel={() => {
          setRoleUser(null);
          setUserDetail(null);
          setRevokeTarget(null);
        }}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="受保护的离岗流程"
          description="离岗时先撤销目标账号的全部平台角色，再停用账号（仍有平台角色时停用会被拒绝）。系统拒绝撤销自己的平台角色、拒绝撤销最后一名有效 platform_admin，platform_access_manager 只能线下变更。每次撤销都会写入不可删除的审计记录。"
        />
        {detailLoading ? (
          <p>正在加载平台角色…</p>
        ) : userDetail ? (
          <>
            <p>
              账号状态：<Tag color={statusColor(userDetail.account_status)}>{statusText(userDetail.account_status)}</Tag>
            </p>
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={userDetail.platform_roles}
              locale={{ emptyText: "该账号没有平台角色" }}
              columns={[
                {
                  title: "平台角色",
                  dataIndex: "role_code",
                  render: (value: string) => <code className="pa-code">{value}</code>,
                },
                {
                  title: "范围",
                  dataIndex: "scope_type",
                  width: 100,
                },
                {
                  title: "状态",
                  dataIndex: "assignment_status",
                  width: 110,
                  render: (value: string) => (
                    <Tag color={statusColor(value)}>{statusText(value)}</Tag>
                  ),
                },
                {
                  title: "撤销信息",
                  render: (_: unknown, assignment) =>
                    assignment.revoked_at
                      ? `${formatDateTime(assignment.revoked_at)}${assignment.revoke_reason ? ` · ${assignment.revoke_reason}` : ""}`
                      : "—",
                },
                {
                  title: "操作",
                  key: "revoke",
                  width: 110,
                  render: (_: unknown, assignment) =>
                    assignment.assignment_status === "active" ? (
                      <Button
                        size="small"
                        danger
                        onClick={() => {
                          setRevokeTarget(assignment);
                          setRevokeReason("");
                        }}
                      >
                        撤销角色
                      </Button>
                    ) : (
                      "已撤销"
                    ),
                },
              ]}
            />
            {userDetail.platform_roles.some((role) => role.assignment_status === "active") ? (
              <p style={{ marginTop: 12, color: "#5f6f7e" }}>
                撤销全部平台角色后，可在列表中对账号执行「停用」。
              </p>
            ) : null}
          </>
        ) : (
          <p>暂无详情</p>
        )}
      </Modal>

      <Modal
        title="撤销平台角色"
        open={Boolean(revokeTarget)}
        destroyOnHidden
        onCancel={() => setRevokeTarget(null)}
        onOk={() => void submitRevoke()}
        okText="确认撤销"
        cancelText="取消"
        okButtonProps={{ danger: true, disabled: revokeReason.trim().length < 3 }}
        confirmLoading={revoking}
      >
        <p>
          目标账号：{roleUser?.email || roleUser?.display_name || roleUser?.id}
          <br />
          平台角色：<code className="pa-code">{revokeTarget?.role_code}</code>
          <br />
          撤销后立即生效，并写入平台审计记录。
        </p>
        <Input.TextArea
          rows={3}
          value={revokeReason}
          onChange={(event) => setRevokeReason(event.target.value)}
          placeholder="离岗 / 撤销原因（至少 3 个字符，将写入审计记录）"
          maxLength={2000}
          showCount
        />
      </Modal>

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
