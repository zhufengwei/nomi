"use client";

import {
  App as AntApp,
  Avatar,
  Button,
  Dropdown,
  Empty,
  Layout,
  Menu,
  Select,
  Space,
  Spin,
  Typography,
} from "antd";
import {
  AppstoreOutlined,
  FileOutlined,
  LogoutOutlined,
  MessageOutlined,
  TeamOutlined,
  UnorderedListOutlined,
  ShopOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuth } from "@/components/auth-provider";

const navigation = [
  { key: "/workbench", icon: <AppstoreOutlined />, label: "工作台概览" },
  { key: "/workbench/products", icon: <UnorderedListOutlined />, label: "产品中心" },
  { key: "/workbench/factories", icon: <ShopOutlined />, label: "工厂档案" },
  { key: "/workbench/messages", icon: <MessageOutlined />, label: "合作消息" },
  { key: "/workbench/group-productions", icon: <TeamOutlined />, label: "生产拼单" },
  { key: "/workbench/members", icon: <UserOutlined />, label: "组织成员" },
  { key: "/workbench/files", icon: <FileOutlined />, label: "企业文件" },
];

export function WorkbenchShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { message } = AntApp.useApp();
  const {
    account,
    organizations,
    selectedEnterpriseId,
    setSelectedEnterpriseId,
    loading,
    logout,
  } = useAuth();

  useEffect(() => {
    if (!loading && !account) router.replace("/login");
  }, [account, loading, router]);

  async function handleLogout() {
    try {
      await logout();
      router.replace("/login");
    } catch {
      message.error("退出登录失败，请重试。");
    }
  }

  if (loading || !account) {
    return <div className="auth-screen"><Spin size="large" /></div>;
  }

  if (!organizations.length) {
    return (
      <div className="auth-screen">
        <div className="auth-panel">
          <div className="auth-logo">NOMI</div>
          <Typography.Title level={3}>尚未加入企业</Typography.Title>
          <Typography.Paragraph type="secondary">
            当前账号尚未加入任何企业。请先完成企业入库申请，或联系企业管理员邀请你加入。
          </Typography.Paragraph>
          <Button onClick={handleLogout}>退出登录</Button>
        </div>
      </div>
    );
  }

  const accountLabel = account.display_name || account.email || "企业用户";
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);

  return (
    <Layout className="app-shell">
      <Layout.Sider width={228} breakpoint="lg" collapsedWidth={0} className="app-sider">
        <div className="brand">
          <div className="brand-mark">N</div>
          <div>
            <div className="brand-name">NOMI</div>
            <div className="brand-sub">SUPPLIER NETWORK</div>
          </div>
        </div>
        <div className="sider-caption">企业工作台</div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[pathname]}
          items={navigation}
          onClick={({ key }) => router.push(key)}
          className="workbench-menu"
        />
        <div className="sider-footer">企业资料由企业自主维护</div>
      </Layout.Sider>
      <Layout>
        <header className="app-topbar">
          <div className="topbar-left">
            <span className="topbar-label">当前企业</span>
            <Select
              className="enterprise-select"
              value={selectedEnterpriseId || undefined}
              options={organizations.map((item) => ({
                value: item.enterprise_id,
                label: item.legal_name,
              }))}
              onChange={setSelectedEnterpriseId}
              aria-label="切换当前企业"
            />
          </div>
          <Dropdown
            menu={{ items: [{ key: "logout", icon: <LogoutOutlined />, label: "退出登录" }], onClick: handleLogout }}
            trigger={["click"]}
          >
            <Button type="text" className="account-button">
              <Space>
                <Avatar size="small" icon={<UserOutlined />} />
                <span>{accountLabel}</span>
              </Space>
            </Button>
          </Dropdown>
        </header>
        <Layout.Content className="app-content">
          {organization ? children : <Empty description="请选择一个企业" />}
        </Layout.Content>
      </Layout>
    </Layout>
  );
}
