import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CRA-ssistant | 临床试验入组审核工作台",
  description: "临床试验受试者入组审核、溯源复核与评估报告系统",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
