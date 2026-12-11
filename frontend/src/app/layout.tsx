/**
 * 应用根布局：设置页面元数据、全局样式和基础 HTML 结构。
 * 具体业务状态由客户端工作台组件管理，布局本身保持无状态。
 */
import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "智能采购助手 - ERP Agent",
  description: "基于 Harness Engineering 架构的智能采购助手",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
