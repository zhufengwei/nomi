import type { Metadata } from "next";
import { AntdRegistry } from "@ant-design/nextjs-registry";
import { Providers } from "@/components/providers";
import "antd/dist/reset.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "NOMI 诺米 | 企业供应商工作台",
  description: "NOMI 企业供应商入库与采购合作工作台",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>
        <AntdRegistry>
          <Providers>{children}</Providers>
        </AntdRegistry>
      </body>
    </html>
  );
}
