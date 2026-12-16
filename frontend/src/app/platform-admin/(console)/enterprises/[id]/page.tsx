"use client";

import { Alert, App, Button, Descriptions, Input, Modal, Select, Space, Spin, Table, Tag } from "antd";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { auditColumns } from "@/components/audit-columns";
import { PageHeader } from "@/components/platform-page-header";
import { usePlatformGet } from "@/hooks/use-platform";
import {
  formatDate,
  formatDateTime,
  statusColor,
  statusText,
} from "@/lib/format";
import { platformFetch } from "@/lib/platform-admin-client";
import type { EnterpriseDetail } from "@/lib/platform-admin-types";

export default function EnterpriseDetailPage() {
  const params = useParams<{ id: string }>();
  const enterpriseId = params?.id;
  const { message } = App.useApp();
  const { data, loading, error, reload } = usePlatformGet<EnterpriseDetail>(
    enterpriseId ? `platform/admin/enterprises/${enterpriseId}` : null,
  );
  const [modalOpen, setModalOpen] = useState(false);
  const [nextStatus, setNextStatus] = useState<"active" | "archived">("archived");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const submitStatus = async () => {
    if (!enterpriseId) return;
    setSubmitting(true);
    try {
      await platformFetch(`platform/admin/enterprises/${enterpriseId}/status`, {
        method: "POST",
        body: JSON.stringify({ record_status: nextStatus, reason }),
      });
      message.success("企业记录状态已更新，并已写入审计记录");
      setModalOpen(false);
      setReason("");
      reload();
    } catch (caught) {
      message.error(caught instanceof Error ? caught.message : "状态更新失败");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && !data) {
    return (
      <Spin tip="加载企业详情…">
        <div style={{ height: 200 }} />
      </Spin>
    );
  }

  if (error) {
    return (
      <Alert
        type="error"
        showIcon
        message="企业详情加载失败"
        description={error.message}
        action={<Button onClick={reload}>重试</Button>}
      />
    );
  }

  if (!data) return null;

  return (
    <>
      <PageHeader
        title={`企业详情 · ${data.legal_name}`}
        description="企业记录状态变更由服务端校验 platform_admin.manage 权限并写入不可删除的平台审计记录。"
        status="partial"
        statusNote="企业资料字段只读；资料差异审核与字段级修订未提供平台 API。"
        apis={[
          `GET /api/v1/platform/admin/enterprises/${data.id}`,
          `POST /api/v1/platform/admin/enterprises/${data.id}/status`,
        ]}
      />

      <Space style={{ marginBottom: 16 }} wrap>
        <Button onClick={reload} loading={loading}>
          刷新
        </Button>
        <Button
          type="primary"
          onClick={() => {
            setNextStatus(data.record_status === "active" ? "archived" : "active");
            setModalOpen(true);
          }}
        >
          {data.record_status === "active" ? "归档企业" : "恢复企业"}
        </Button>
        <Link href="/platform-admin/enterprises">返回列表</Link>
      </Space>

      <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} style={{ marginBottom: 20 }}>
        <Descriptions.Item label="企业名称">{data.legal_name}</Descriptions.Item>
        <Descriptions.Item label="记录状态">
          <Tag color={statusColor(data.record_status)}>{statusText(data.record_status)}</Tag>
        </Descriptions.Item>
        <Descriptions.Item label="国家/地区">{data.country_code}</Descriptions.Item>
        <Descriptions.Item label="注册状态">{data.registration_status}</Descriptions.Item>
        <Descriptions.Item label="注册机构">{data.registration_authority || "—"}</Descriptions.Item>
        <Descriptions.Item label="注册号">{data.registration_number || "—"}</Descriptions.Item>
        <Descriptions.Item label="法律形式">{data.legal_form || "—"}</Descriptions.Item>
        <Descriptions.Item label="成立日期">{formatDate(data.established_on)}</Descriptions.Item>
        <Descriptions.Item label="创建时间">{formatDateTime(data.created_at)}</Descriptions.Item>
        <Descriptions.Item label="更新时间">{formatDateTime(data.updated_at)}</Descriptions.Item>
        <Descriptions.Item label="企业简介" span={2}>
          {data.profile_description || "—"}
        </Descriptions.Item>
      </Descriptions>

      <h3 className="pa-section-title">成员（{data.memberships.length}）</h3>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={data.memberships}
        scroll={{ x: 800 }}
        locale={{ emptyText: "暂无企业成员" }}
        columns={[
          {
            title: "账号",
            dataIndex: "email",
            render: (value: string | null, row) => value || row.display_name || row.user_account_id,
          },
          {
            title: "企业角色",
            dataIndex: "membership_role",
            width: 120,
          },
          {
            title: "成员状态",
            dataIndex: "membership_status",
            width: 120,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "账号状态",
            dataIndex: "account_status",
            width: 120,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          {
            title: "加入时间",
            dataIndex: "joined_at",
            width: 180,
            render: (value: string | null) => formatDateTime(value),
          },
        ]}
      />

      <h3 className="pa-section-title" style={{ marginTop: 24 }}>
        入库申请（{data.applications.length}）
      </h3>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={data.applications}
        scroll={{ x: 800 }}
        locale={{ emptyText: "暂无申请" }}
        columns={[
          {
            title: "申请",
            dataIndex: "id",
            render: (value: string) => (
              <Link href="/platform-admin/reviews">{value.slice(0, 8)}…</Link>
            ),
          },
          {
            title: "类型",
            dataIndex: "application_kind",
            width: 120,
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
          { title: "版本", dataIndex: "current_revision_no", width: 80, align: "right" },
          {
            title: "提交时间",
            dataIndex: "submitted_at",
            width: 180,
            render: (value: string | null) => formatDateTime(value),
          },
          {
            title: "最近审核动作",
            dataIndex: "latest_review_action",
            width: 150,
            render: (value: string | null) => (value ? statusText(value) : "—"),
          },
        ]}
      />

      <h3 className="pa-section-title" style={{ marginTop: 24 }}>
        供应商准入（{data.admissions.length}）
      </h3>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={data.admissions}
        scroll={{ x: 800 }}
        locale={{ emptyText: "暂无准入记录" }}
        columns={[
          {
            title: "状态",
            dataIndex: "admission_status",
            width: 120,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          { title: "生效日期", dataIndex: "valid_from", width: 130 },
          {
            title: "失效日期",
            dataIndex: "valid_until",
            width: 130,
            render: (value: string | null) => value || "—",
          },
          {
            title: "批准时间",
            dataIndex: "approved_at",
            width: 180,
            render: (value: string) => formatDateTime(value),
          },
          {
            title: "关联工厂",
            dataIndex: "factory_profile_id",
            render: (value: string | null) => value || "平台级准入",
          },
        ]}
      />

      <h3 className="pa-section-title" style={{ marginTop: 24 }}>
        关联工厂（{data.factories.length}）
      </h3>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={data.factories}
        scroll={{ x: 700 }}
        locale={{ emptyText: "暂无关联工厂" }}
        columns={[
          { title: "工厂", dataIndex: "profile_name" },
          {
            title: "工厂状态",
            dataIndex: "profile_status",
            width: 120,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
          { title: "关系", dataIndex: "relation_type", width: 150 },
          {
            title: "关系状态",
            dataIndex: "relation_status",
            width: 120,
            render: (value: string) => (
              <Tag color={statusColor(value)}>{statusText(value)}</Tag>
            ),
          },
        ]}
      />

      <h3 className="pa-section-title" style={{ marginTop: 24 }}>
        最近审计事件
      </h3>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={data.recent_audit_events}
        scroll={{ x: 900 }}
        locale={{ emptyText: "暂无审计事件" }}
        columns={auditColumns(true)}
      />

      <Modal
        title={nextStatus === "archived" ? "归档企业" : "恢复企业"}
        open={modalOpen}
        destroyOnHidden
        onCancel={() => setModalOpen(false)}
        onOk={() => void submitStatus()}
        okText="确认变更"
        cancelText="取消"
        confirmLoading={submitting}
        okButtonProps={{ disabled: reason.trim().length < 3 }}
      >
        <p>状态将变更为「{statusText(nextStatus)}」，操作会记录平台审计事件。</p>
        <Select
          style={{ width: "100%", marginBottom: 12 }}
          value={nextStatus}
          onChange={setNextStatus}
          options={[
            { value: "active", label: "启用" },
            { value: "archived", label: "归档" },
          ]}
        />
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
