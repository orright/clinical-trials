"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { LiveCaseWorkbench } from "@/components/review-workbench/live-workbench";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { TopProgressBar } from "@/components/ui/skeleton";
import {
  CaseWorkbenchBodySkeleton,
  CaseWorkbenchTopBarSkeleton,
} from "@/components/ui/workbench-loading";
import type { ApiCaseDetail } from "@/lib/api-cases";
import { ApiError, getAuthSession } from "@/lib/api-client";
import { fetchCaseByScreeningIdApi } from "@/lib/api-runs";

export default function CaseReviewWorkbenchPage() {
  const params = useParams<{ caseId: string }>();
  const caseId = params?.caseId ?? "";

  const [liveCase, setLiveCase] = useState<ApiCaseDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      const session = getAuthSession();
      if (!session || !caseId) {
        if (active) setLoading(false);
        return;
      }
      setLoading(true);
      setErrorMsg(null);
      void fetchCaseByScreeningIdApi(caseId)
        .then((res) => {
          if (active) setLiveCase(res);
        })
        .catch((err) => {
          if (!active) return;
          setLiveCase(null);
          setErrorMsg(
            err instanceof ApiError ? err.message : "未找到该受试者案例或当前账号无权限访问",
          );
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    };

    load();
    window.addEventListener("cra-auth-changed", load);
    return () => {
      active = false;
      window.removeEventListener("cra-auth-changed", load);
    };
  }, [caseId]);

  if (loading) {
    return (
      <AppShell fullHeight topBar={<CaseWorkbenchTopBarSkeleton caseId={caseId} />}>
        <TopProgressBar fixed />
        <CaseWorkbenchBodySkeleton
          label={`正在读取受试者 ${caseId} 的解析文档与审核轮次…`}
        />
      </AppShell>
    );
  }

  if (liveCase) {
    return <LiveCaseWorkbench initialCase={liveCase} />;
  }

  return (
    <AppShell
      fullHeight
      topBar={
        <div className="flex items-center gap-3">
          <Link href="/cases" className="text-[13px] font-semibold text-[var(--brand)] hover:underline">
            ← 返回受试者列表
          </Link>
          <span className="text-[14px] font-bold text-[var(--ink-primary)]">{caseId}</span>
        </div>
      }
    >
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <div className="text-[15px] font-bold text-[var(--ink-primary)]">
          无法打开受试者工作台（{caseId}）
        </div>
        <p className="text-[13px] text-[var(--ink-secondary)]">
          {errorMsg || "该受试者不存在或不在当前账号的授权研究中心范围内"}
        </p>
        <Link href="/cases">
          <Button variant="primary" size="sm">
            返回受试者列表
          </Button>
        </Link>
      </div>
    </AppShell>
  );
}
