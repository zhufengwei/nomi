"use client";

import {
  ApartmentOutlined,
  ApiOutlined,
  AuditOutlined,
  DashboardOutlined,
  FileOutlined,
  GlobalOutlined,
  LogoutOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
  ShopOutlined,
  SolutionOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import { Button, Layout, Menu, Space, Spin, Tag, Typography } from "antd";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { getPlatformSession, signIn, signOut } from "@/lib/platform-admin-client";
import type { PlatformSession } from "@/lib/platform-admin-types";

const { Sider, Header, Content } = Layout;

const NAVIGATION = [
  { key: "/platform-admin/overview", label: "平台总览", icon: <DashboardOutlined /> },
  { key: "/platform-admin/enterprises", label: "企业审核", icon: <ShopOutlined /> },
  { key: "/platform-admin/onboarding", label: "入驻与权限审核", icon: <SolutionOutlined /> },
  { key: "/platform-admin/users", label: "用户管理", icon: <TeamOutlined /> },
  { key: "/platform-admin/reviews", label: "审核中心", icon: <AuditOutlined /> },
  { key: "/platform-admin/factories", label: "工厂", icon: <ApartmentOutlined /> },
  { key: "/platform-admin/products", label: "产品", icon: <ApiOutlined /> },
  { key: "/platform-admin/nomi-sites", label: "独立站名录", icon: <GlobalOutlined /> },
  { key: "/platform-admin/files", label: "文件", icon: <FileOutlined /> },
  { key: "/platform-admin/audit", label: "安全审计", icon: <SafetyCertificateOutlined /> },
  { key: "/platform-admin/system-config", label: "系统配置", icon: <SettingOutlined /> },
];

function selectedKey(pathname: string): string {
  const match = NAVIGATION.find(
    (item) => pathname === item.key || pathname.startsWith(`${item.key}/`),
  );
  return match?.key ?? "/platform-admin/overview";
}

function titleFor(pathname: string): string {
  return NAVIGATION.find((item) => item.key === selectedKey(pathname))?.label ?? "平台管理";
}

export function PlatformAdminShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [session, setSession] = useState<PlatformSession | null>(null);
  const [checked, setChecked] = useState(false);
  const [collapsed, setCollapsed] = useState(false);

  const load = useCallback(async () => {
    const result = await getPlatformSession();
    setSession(result);
    setChecked(true);
    if (!result.authenticated) {
      const returnTo = encodeURIComponent(pathname || "/platform-admin/overview");
      router.replace(`/platform-admin/login?returnTo=${returnTo}`);
    }
  }, [pathname, router]);

  useEffect(() => {
    let active = true;
    void getPlatformSession().then((result) => {
      if (!active) return;
      setSession(result);
      setChecked(true);
      if (!result.authenticated) {
        const returnTo = encodeURIComponent(pathname || "/platform-admin/overview");
        router.replace(`/platform-admin/login?returnTo=${returnTo}`);
      }
    });
    return () => {
      active = false;
    };
  }, [pathname, router]);

  const recheck = () => {
    setChecked(false);
    setSession(null);
    void load();
  };

  const menuItems = useMemo(
    () =>
      NAVIGATION.map((item) => ({
        key: item.key,
        icon: item.icon,
        label: <Link href={item.key}>{item.label}</Link>,
      })),
    [],
  );

  if (!checked) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
        <Spin size="large" tip="正在校验平台权限…">
          <div style={{ width: 240, height: 80 }} />
        </Spin>
      </div>
    );
  }

  if (!session?.authenticated) {
    return (
      <div className="pa-denied">
        <Typography.Title level={3}>需要登录</Typography.Title>
        <Typography.Paragraph>
          平台运营管理后台要求使用 NOMI 统一身份登录。
        </Typography.Paragraph>
        <Button type="primary" onClick={() => signIn(pathname || "/platform-admin/overview")}>
          登录
        </Button>
      </div>
    );
  }

  if (!session.is_platform_operator) {
    return (
      <div className="pa-denied">
        <Typography.Title level={3}>无权访问平台管理后台</Typography.Title>
        <Typography.Paragraph>
          当前账号
          {session.account?.email ? `（${session.account.email}）` : ""}
          只有企业工作台身份，没有平台运营权限。平台管理与企业 Owner / Admin 权限严格分离。
        </Typography.Paragraph>
        <Space wrap>
          <Tag color="red">缺少 platform_admin 权限</Tag>
          <Tag>角色：{session.roles.length ? session.roles.join(", ") : "无平台角色"}</Tag>
        </Space>
        <div style={{ marginTop: 20 }}>
          <Space>
            <Button onClick={recheck}>重新校验</Button>
            <Button danger icon={<LogoutOutlined />} onClick={() => signOut()}>
              退出登录
            </Button>
          </Space>
        </div>
      </div>
    );
  }

  return (
    <Layout className="pa-shell">
      <Sider
        className="pa-sider"
        width={224}
        collapsible
        collapsed={collapsed}
        collapsedWidth={0}
        breakpoint="lg"
        trigger={null}
        onBreakpoint={(broken) => setCollapsed(broken)}
        style={{ position: "sticky", top: 0, height: "100vh", overflow: "auto" }}
      >
        <div className="pa-brand">
          <span className="pa-brand-mark">N</span>
          <span>NOMI 平台运营</span>
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selectedKey(pathname)]}
          items={menuItems}
        />
      </Sider>
      <Layout>
        <Header className="pa-header">
          <Space size={8}>
            <Button
              type="text"
              aria-label={collapsed ? "展开导航" : "收起导航"}
              icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              onClick={() => setCollapsed((value) => !value)}
            />
            <h1 className="pa-header-title">{titleFor(pathname)}</h1>
          </Space>
          <div className="pa-header-meta">
            <Tag color="blue">{session.roles.join(", ") || "platform_admin"}</Tag>
            <span className="pa-user-email">
              {session.account?.display_name || session.account?.email || session.account?.id}
            </span>
            <Button
              type="text"
              icon={<LogoutOutlined />}
              onClick={() => signOut()}
              aria-label="退出登录"
            />
          </div>
        </Header>
        <Content className="pa-content">{children}</Content>
      </Layout>
    </Layout>
  );
}
