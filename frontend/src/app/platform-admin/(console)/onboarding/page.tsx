"use client";

import { Alert, App, Button, Input, Modal, Select, Space, Table, Tabs, Tag } from "antd";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import { platformFetch } from "@/lib/platform-admin-client";
import type {
  EnterpriseRegistrationRow,
  OwnershipClaimRow,
} from "@/lib/platform-admin-types";

const REVIEW_LABELS: Record<string, string> = {
  pending_review: "待平台审核（非认证）",
  approved: "平台资料审核通过（非认证）",
  rejected: "平台资料审核未通过",
};

const CLAIM_STATUS_LABELS: Record<string, string> = {
  submitted: "已提交",
  under_review: "审核中",
  approved: "已通过",
  rejected: "已拒绝",
  withdrawn: "已撤回",
};

const ROLE_LABELS: Record<string, string> = {
  owner: "所有者",
  admin: "管理员",
  editor: "编辑",
  viewer: "只读",
};

type DecisionTarget =
  | { kind: "registration"; row: EnterpriseRegistrationRow }
  | { kind: "claim"; row: OwnershipClaimRow };

export default function OnboardingReviewPage() {
  const { message } = App.useApp();
  const [tab, setTab] = useState("registrations");

  const [regQ, setRegQ] = useState("");
  const [regSubmittedQ, setRegSubmittedQ] = useState("");
  const [regStatus, setRegStatus] = useState<string | undefined>("pending_review");
  const regFilters = useMemo(
    () => [
      { field: "q", operator: "contains" as const, value: regSubmittedQ },
      { field: "review_status", operator: "eq" as const, value: regStatus },
    ],
    [regSubmittedQ, regStatus],
  );
  const registrations = usePlatformTable<EnterpriseRegistrationRow>(
    "enterprise-registrations",
    regFilters,
  );

  const [claimQ, setClaimQ] = useState("");
  const [claimSubmittedQ, setClaimSubmittedQ] = useState("");
  const [claimStatus, setClaimStatus] = useState<string | undefined>("submitted");
  const claimFilters = useMemo(
    () => [
      { field: "q", operator: "contains" as const, value: claimSubmittedQ },
      { field: "status", operator: "eq" as const, value: claimStatus },
    ],
    [claimSubmittedQ, claimStatus],
  );
  const claims = usePlatformTable<OwnershipClaimRow>("enterprise-claims", claimFilters);

  const [decisionTarget, setDecisionTarget] = useState<DecisionTarget | null>(null);
  const [decision, setDecision] = useState<"approve" | "reject">("approve");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const openDecision = (
    kind: DecisionTarget["kind"],
    row: EnterpriseRegistrationRow | OwnershipClaimRow,
    next: "approve" | "reject",
  ) => {
    setDecisionTarget({ kind, row } as DecisionTarget);
    setDecision(next);
    setReason("");
  };

  const submitDecision = async () => {
    if (!decisionTarget) return;
    setSubmitting(true);
    try {
      const path =
        decisionTarget.kind === "registration"
          ? `platform/admin/enterprise-registrations/${decisionTarget.row.id}/decision`
          : `platform/admin/enterprise-claims/${decisionTarget.row.id}/decision`;
      await platformFetch(path, {
        method: "POST",
        body: JSON.stringify({ decision, reason }),
      });
      message.success(
        decisionTarget.kind === "registration"
          ? `入驻资料审核已${decision === "approve" ? "通过（非认证）" : "拒绝"}，并写入审计记录`
          : `企业权限申请已${decision === "approve" ? "通过" : "拒绝"}，并写入审计记录`,
      );
      setDecisionTarget(null);
      setReason("");
      void registrations.refetch();
      void claims.refetch();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "审核操作失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        title="入驻与权限审核"
        description="审核用户自助创建的企业资料（仅代表平台资料审核结果，不代表认证或质量担保）以及加入/认领已有企业的受控申请。审核决定由 FastAPI 校验 platform_admin.manage 并写入不可删除的审计记录；通过企业所有者权限申请还会记录所有权变更审计。"
        status="real"
        apis={[
          "GET /api/v1/platform/admin/enterprise-registrations",
          "POST /api/v1/platform/admin/enterprise-registrations/{id}/decision",
          "GET /api/v1/platform/admin/enterprise-claims",
          "POST /api/v1/platform/admin/enterprise-claims/{id}/decision",
        ]}
      />

      <Tabs
        activeKey={tab}
        onChange={setTab}
        items={[
          {
            key: "registrations",
            label: "企业自助入驻审核",
            children: (
              <>
                <div className="pa-toolbar">
                  <Input.Search
                    placeholder="搜索企业名称"
                    allowClear
                    value={regQ}
                    onChange={(event) => setRegQ(event.target.value)}
                    onSearch={(value) => setRegSubmittedQ(value.trim())}
                    style={{ maxWidth: 300 }}
                  />
                  <Select
                    allowClear
                    placeholder="审核状态"
                    style={{ width: 220 }}
                    value={regStatus}
                    onChange={setRegStatus}
                    options={[
                      { value: "pending_review", label: "待平台审核" },
                      { value: "approved", label: "审核通过（非认证）" },
                      { value: "rejected", label: "审核未通过" },
                    ]}
                  />
                  <Button onClick={() => void registrations.refetch()} loading={registrations.loading}>
                    刷新
                  </Button>
                </div>
                {registrations.error ? (
                  <Alert
                    type="error"
                    showIcon
                    message="入驻审核列表加载失败"
                    description={registrations.error.message}
                    style={{ marginBottom: 12 }}
                  />
                ) : null}
                <Table<EnterpriseRegistrationRow>
                  rowKey="id"
                  loading={registrations.loading}
                  dataSource={registrations.rows}
                  scroll={{ x: 1200 }}
                  pagination={{
                    current: registrations.current,
                    pageSize: registrations.pageSize,
                    total: registrations.total,
                    showSizeChanger: false,
                    showTotal: (total) => `共 ${total} 条`,
                    onChange: registrations.setCurrent,
                  }}
                  columns={[
                    {
                      title: "企业",
                      dataIndex: "legal_name",
                      render: (value: string, row) => (
                        <span>
                          {value}
                          <br />
                          <span style={{ color: "#718091", fontSize: 12 }}>
                            {row.country_code}
                            {row.registration_authority ? ` · ${row.registration_authority}` : ""}
                            {row.registration_number ? ` · ${row.registration_number}` : ""}
                          </span>
                        </span>
                      ),
                    },
                    {
                      title: "提交人",
                      width: 210,
                      render: (_: unknown, row) =>
                        row.created_by_email || row.created_by_name || row.created_by_account_id,
                    },
                    {
                      title: "入驻审核状态",
                      dataIndex: "review_status",
                      width: 210,
                      render: (value: string) => (
                        <Tag color={value === "approved" ? "green" : value === "rejected" ? "red" : "gold"}>
                          {REVIEW_LABELS[value] || value}
                        </Tag>
                      ),
                    },
                    {
                      title: "提交时间",
                      dataIndex: "submitted_at",
                      width: 170,
                      render: (value: string) => formatDateTime(value),
                    },
                    {
                      title: "审核信息",
                      width: 200,
                      render: (_: unknown, row) =>
                        row.reviewed_at ? (
                          <span>
                            {formatDateTime(row.reviewed_at)}
                            <br />
                            {row.reviewed_by_email || "平台运营"}
                            {row.review_reason ? ` · ${row.review_reason}` : ""}
                          </span>
                        ) : (
                          "—"
                        ),
                    },
                    {
                      title: "操作",
                      key: "actions",
                      width: 160,
                      fixed: "right",
                      render: (_, row) =>
                        row.review_status === "pending_review" ? (
                          <Space>
                            <Button
                              size="small"
                              type="primary"
                              onClick={() => openDecision("registration", row, "approve")}
                            >
                              通过
                            </Button>
                            <Button
                              size="small"
                              danger
                              onClick={() => openDecision("registration", row, "reject")}
                            >
                              拒绝
                            </Button>
                          </Space>
                        ) : (
                          "已处理"
                        ),
                    },
                  ]}
                />
              </>
            ),
          },
          {
            key: "claims",
            label: "企业权限申请",
            children: (
              <>
                <div className="pa-toolbar">
                  <Input.Search
                    placeholder="搜索企业名称"
                    allowClear
                    value={claimQ}
                    onChange={(event) => setClaimQ(event.target.value)}
                    onSearch={(value) => setClaimSubmittedQ(value.trim())}
                    style={{ maxWidth: 300 }}
                  />
                  <Select
                    allowClear
                    placeholder="申请状态"
                    style={{ width: 200 }}
                    value={claimStatus}
                    onChange={setClaimStatus}
                    options={[
                      { value: "submitted", label: "已提交" },
                      { value: "under_review", label: "审核中" },
                      { value: "approved", label: "已通过" },
                      { value: "rejected", label: "已拒绝" },
                    ]}
                  />
                  <Button onClick={() => void claims.refetch()} loading={claims.loading}>
                    刷新
                  </Button>
                </div>
                {claims.error ? (
                  <Alert
                    type="error"
                    showIcon
                    message="企业权限申请列表加载失败"
                    description={claims.error.message}
                    style={{ marginBottom: 12 }}
                  />
                ) : null}
                <Table<OwnershipClaimRow>
                  rowKey="id"
                  loading={claims.loading}
                  dataSource={claims.rows}
                  scroll={{ x: 1300 }}
                  pagination={{
                    current: claims.current,
                    pageSize: claims.pageSize,
                    total: claims.total,
                    showSizeChanger: false,
                    showTotal: (total) => `共 ${total} 条`,
                    onChange: claims.setCurrent,
                  }}
                  columns={[
                    {
                      title: "目标企业",
                      dataIndex: "enterprise_name",
                      width: 220,
                      render: (value: string | null, row) => (
                        <span>
                          {value || row.enterprise_id}
                          {row.enterprise_record_status === "archived" ? (
                            <Tag color="red" style={{ marginLeft: 6 }}>
                              已归档
                            </Tag>
                          ) : null}
                        </span>
                      ),
                    },
                    {
                      title: "申请人",
                      width: 210,
                      render: (_: unknown, row) =>
                        row.claimant_email || row.claimant_name || row.claimant_account_id,
                    },
                    {
                      title: "申请角色",
                      dataIndex: "requested_role",
                      width: 100,
                      render: (value: string) => ROLE_LABELS[value] || value,
                    },
                    {
                      title: "申请理由",
                      dataIndex: "justification",
                      width: 260,
                      render: (value: string) => (
                        <span style={{ whiteSpace: "pre-wrap" }}>{value}</span>
                      ),
                    },
                    {
                      title: "状态",
                      dataIndex: "status",
                      width: 110,
                      render: (value: string) => (
                        <Tag color={statusColor(value)}>{CLAIM_STATUS_LABELS[value] || statusText(value)}</Tag>
                      ),
                    },
                    {
                      title: "提交时间",
                      dataIndex: "created_at",
                      width: 170,
                      render: (value: string) => formatDateTime(value),
                    },
                    {
                      title: "操作",
                      key: "actions",
                      width: 160,
                      fixed: "right",
                      render: (_, row) =>
                        row.status === "submitted" || row.status === "under_review" ? (
                          <Space>
                            <Button
                              size="small"
                              type="primary"
                              onClick={() => openDecision("claim", row, "approve")}
                            >
                              通过
                            </Button>
                            <Button
                              size="small"
                              danger
                              onClick={() => openDecision("claim", row, "reject")}
                            >
                              拒绝
                            </Button>
                          </Space>
                        ) : (
                          "已处理"
                        ),
                    },
                  ]}
                />
              </>
            ),
          },
        ]}
      />

      <Modal
        title={
          decisionTarget?.kind === "registration"
            ? decision === "approve"
              ? "通过企业入驻资料审核（非认证）"
              : "拒绝企业入驻资料审核"
            : decision === "approve"
              ? "通过企业权限申请"
              : "拒绝企业权限申请"
        }
        open={Boolean(decisionTarget)}
        destroyOnHidden
        onCancel={() => setDecisionTarget(null)}
        onOk={() => void submitDecision()}
        okText="确认提交"
        cancelText="取消"
        confirmLoading={submitting}
        okButtonProps={{ disabled: reason.trim().length < 3, danger: decision === "reject" }}
      >
        {decisionTarget?.kind === "registration" ? (
          <p>
            企业：{decisionTarget.row.legal_name}
            <br />
            审核通过只表示企业提交的资料通过平台人工审核（非认证），不构成 NOMI 对企业的认证、担保或质量保证。
          </p>
        ) : decisionTarget?.kind === "claim" ? (
          <p>
            目标企业：{decisionTarget.row.enterprise_name || decisionTarget.row.enterprise_id}
            <br />
            申请人：{decisionTarget.row.claimant_email || decisionTarget.row.claimant_account_id}
            <br />
            申请角色：{ROLE_LABELS[decisionTarget.row.requested_role] || decisionTarget.row.requested_role}
            <br />
            通过后将创建对应企业成员关系；如授予所有者角色，会额外记录所有权变更审计。
          </p>
        ) : null}
        <Input.TextArea
          rows={3}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder="审核意见（至少 3 个字符，将写入审计记录）"
          maxLength={2000}
          showCount
        />
      </Modal>
    </>
  );
}
