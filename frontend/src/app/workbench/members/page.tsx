"use client";

import { App as AntApp, Alert, Button, Input, Modal, Select, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { DirectoryDisclosureCard } from "@/components/directory-disclosure-card";

interface MemberRow {
  membership_id: string;
  user_account_id: string;
  email?: string | null;
  display_name?: string | null;
  membership_role: string;
  membership_status: string;
  joined_at?: string | null;
}

interface MemberState {
  enterpriseId: string | null;
  items: MemberRow[];
  error: string;
}

type InviteRole = "admin" | "editor" | "viewer";

const roleLabels: Record<string, string> = { owner: "所有者", admin: "管理员", editor: "编辑者", viewer: "查看者" };
const statusLabels: Record<string, string> = { active: "已加入", invited: "待接受", suspended: "已暂停", revoked: "已撤销" };

export default function MembersPage() {
  const { account, selectedEnterpriseId, organizations, refreshOrganizations } = useAuth();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<MemberState>({ enterpriseId: null, items: [], error: "" });
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<InviteRole>("editor");
  const [inviteLoading, setInviteLoading] = useState(false);
  const [busyMembershipId, setBusyMembershipId] = useState<string | null>(null);

  const currentOrganization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const actorRole = currentOrganization?.membership_role || "viewer";
  const canInvite = actorRole === "owner" || actorRole === "admin";

  async function loadMembers(enterpriseId: string) {
    const data = await apiFetch<{ items: MemberRow[] }>(
      `workbench/members?enterprise_id=${encodeURIComponent(enterpriseId)}`,
    );
    setState({ enterpriseId, items: data.items || [], error: "" });
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: MemberRow[] }>(`workbench/members?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
      .then((data) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: data.items || [], error: "" });
      })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

  async function submitInvitation() {
    if (!selectedEnterpriseId || !inviteEmail.trim()) return;
    setInviteLoading(true);
    try {
      await apiFetch("workbench/members/invitations", {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          email: inviteEmail.trim(),
          membership_role: inviteRole,
        }),
      });
      await loadMembers(selectedEnterpriseId);
      setInviteOpen(false);
      setInviteEmail("");
      setInviteRole("editor");
      message.success("企业邀请已创建");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setInviteLoading(false);
    }
  }

  function canManageMember(row: MemberRow) {
    if (!canInvite || row.membership_status === "invited" || row.membership_status === "revoked") return false;
    if (actorRole === "admin" && ["owner", "admin"].includes(row.membership_role)) return false;
    if (row.user_account_id === account?.id && actorRole !== "owner") return false;
    return true;
  }

  async function updateMember(row: MemberRow, patch: { membership_role?: string; membership_status?: string }) {
    if (!selectedEnterpriseId) return;
    setBusyMembershipId(row.membership_id);
    try {
      await apiFetch(
        `workbench/members/${row.membership_id}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "PATCH", body: JSON.stringify(patch) },
      );
      await refreshOrganizations();
      await loadMembers(selectedEnterpriseId);
      message.success("成员权限已更新");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusyMembershipId(null);
    }
  }

  async function revokeInvitation(row: MemberRow) {
    if (!selectedEnterpriseId) return;
    setBusyMembershipId(row.membership_id);
    try {
      await apiFetch(
        `workbench/members/invitations/${row.membership_id}/revoke?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "POST" },
      );
      await loadMembers(selectedEnterpriseId);
      message.success("邀请已撤销");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusyMembershipId(null);
    }
  }

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const columns: ColumnsType<MemberRow> = [
    { title: "成员", key: "member", render: (_, row) => <><strong>{row.display_name || "未设置姓名"}</strong><div className="table-subtext">{row.email || "未公开邮箱"}</div></> },
    {
      title: "角色",
      dataIndex: "membership_role",
      key: "membership_role",
      render: (value: string, row) => canManageMember(row) ? (
        <Select
          size="small"
          style={{ width: 112 }}
          value={value}
          loading={busyMembershipId === row.membership_id}
          onChange={(next) => void updateMember(row, { membership_role: next })}
          options={[
            ...(actorRole === "owner" ? [{ value: "owner", label: "所有者" }, { value: "admin", label: "管理员" }] : []),
            { value: "editor", label: "编辑者" },
            { value: "viewer", label: "查看者" },
          ]}
        />
      ) : roleLabels[value] || value,
    },
    {
      title: "状态",
      dataIndex: "membership_status",
      key: "membership_status",
      render: (value: string, row) => canManageMember(row) ? (
        <Select
          size="small"
          style={{ width: 112 }}
          value={value}
          loading={busyMembershipId === row.membership_id}
          onChange={(next) => void updateMember(row, { membership_status: next })}
          options={[
            { value: "active", label: "已加入" },
            { value: "suspended", label: "已暂停" },
            { value: "revoked", label: "已撤销" },
          ]}
        />
      ) : <Tag>{statusLabels[value] || value}</Tag>,
    },
    { title: "加入时间", dataIndex: "joined_at", key: "joined_at", render: (value?: string) => value ? new Date(value).toLocaleDateString() : "—" },
    {
      title: "操作",
      key: "actions",
      render: (_, row) => row.membership_status === "invited" && canInvite &&
        !(actorRole === "admin" && row.membership_role === "admin")
        ? <Button type="link" danger loading={busyMembershipId === row.membership_id} onClick={() => void revokeInvitation(row)}>撤销邀请</Button>
        : "—",
    },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>组织成员</Typography.Title>
          <Typography.Paragraph>管理企业成员邀请与加入状态，并维护企业在平台搜索中的披露范围。</Typography.Paragraph>
        </div>
        {canInvite && <Button type="primary" onClick={() => setInviteOpen(true)}>邀请成员</Button>}
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>成员列表</strong><span className="page-note">共 {items.length} 人</span></div>
        <Table rowKey="membership_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 760 }} />
      </div>
      <DirectoryDisclosureCard
        key={`${selectedEnterpriseId ?? ""}:${actorRole}`}
        enterpriseId={selectedEnterpriseId}
        legalName={currentOrganization?.legal_name}
        businessTypes={currentOrganization?.business_types}
        role={actorRole}
      />
      <Modal
        title="邀请企业成员"
        open={inviteOpen}
        onCancel={() => setInviteOpen(false)}
        onOk={() => void submitInvitation()}
        confirmLoading={inviteLoading}
        okText="发送邀请"
        cancelText="取消"
      >
        <div className="invite-field">
          <Typography.Text strong>成员邮箱</Typography.Text>
          <Input
            value={inviteEmail}
            onChange={(event) => setInviteEmail(event.target.value)}
            type="email"
            placeholder="请输入已注册 NOMI 账号的验证邮箱"
            maxLength={320}
          />
        </div>
        <div className="invite-field">
          <Typography.Text strong>成员角色</Typography.Text>
          <Select
            style={{ width: "100%" }}
            value={inviteRole}
            onChange={(value) => setInviteRole(value as InviteRole)}
            options={[
              ...(actorRole === "owner" ? [{ value: "admin", label: "管理员" }] : []),
              { value: "editor", label: "编辑者" },
              { value: "viewer", label: "查看者" },
            ]}
          />
        </div>
        <Typography.Paragraph className="page-note">
          被邀请人必须先注册 NOMI 并完成邮箱验证。邀请会出现在对方的企业邀请页面；平台不会代替企业发送外部邮件。
        </Typography.Paragraph>
      </Modal>
    </>
  );
}
