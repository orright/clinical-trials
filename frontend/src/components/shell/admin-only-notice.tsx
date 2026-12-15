"use client";

import Link from "next/link";

import { Button } from "@/components/ui/button";

interface AdminOnlyNoticeProps {
  moduleName: string;
}

export function AdminOnlyNotice({ moduleName }: AdminOnlyNoticeProps) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
      <div className="rounded-[var(--radius-sm)] bg-[var(--warn-bg)] px-2.5 py-1 text-[11.5px] font-semibold text-[var(--warn-ink)]">
        权限受限 · 仅租户管理员可访问
      </div>
      <h2 className="text-[16px] font-bold text-[var(--ink-primary)]">
        当前账号无权访问「{moduleName}」
      </h2>
      <p className="max-w-md text-[12.5px] leading-relaxed text-[var(--ink-secondary)]">
        非管理员账号仅拥有「入组审核」业务权限（数据审核与审核报表）。如需配置试验项目、查阅审计日志或管理租户账号，请联系租户管理员。
      </p>
      <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
        <Link href="/portal">
          <Button variant="primary" size="sm">
            ← 返回入组审核（项目 Portal）
          </Button>
        </Link>
        <Link href="/workspace">
          <Button variant="secondary" size="sm">
            返回我的工作台
          </Button>
        </Link>
      </div>
    </div>
  );
}
