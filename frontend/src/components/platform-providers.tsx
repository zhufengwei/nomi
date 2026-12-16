"use client";

import { Refine } from "@refinedev/core";
import routerProvider from "@refinedev/nextjs-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

import { PlatformTheme } from "@/components/platform-theme";
import { platformAuthProvider } from "@/lib/platform-admin-auth-provider";
import { platformDataProvider } from "@/lib/platform-admin-data-provider";

export const PLATFORM_RESOURCES = [
  { name: "overview", list: "/platform-admin/overview", meta: { label: "平台总览" } },
  { name: "enterprises", list: "/platform-admin/enterprises", meta: { label: "企业审核" } },
  {
    name: "onboarding",
    list: "/platform-admin/onboarding",
    meta: { label: "入驻与权限审核" },
  },
  { name: "users", list: "/platform-admin/users", meta: { label: "用户管理" } },
  { name: "reviews", list: "/platform-admin/reviews", meta: { label: "审核中心" } },
  { name: "enterprise-registrations", list: "/platform-admin/onboarding", meta: { label: "入驻资料审核" } },
  { name: "enterprise-claims", list: "/platform-admin/onboarding", meta: { label: "企业权限申请" } },
  { name: "factories", list: "/platform-admin/factories", meta: { label: "工厂" } },
  { name: "products", list: "/platform-admin/products", meta: { label: "产品" } },
  { name: "files", list: "/platform-admin/files", meta: { label: "文件" } },
  {
    name: "audit-events",
    list: "/platform-admin/audit",
    meta: { label: "安全审计" },
  },
  {
    name: "system-config",
    list: "/platform-admin/system-config",
    meta: { label: "系统配置" },
  },
];

export function PlatformProviders({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: false, refetchOnWindowFocus: false },
        },
      }),
  );

  return (
    <PlatformTheme>
      <QueryClientProvider client={queryClient}>
        <Refine
          dataProvider={platformDataProvider}
          authProvider={platformAuthProvider}
          routerProvider={routerProvider}
          resources={PLATFORM_RESOURCES}
          options={{
            syncWithLocation: true,
            disableTelemetry: true,
          }}
        >
          {children}
        </Refine>
      </QueryClientProvider>
    </PlatformTheme>
  );
}
