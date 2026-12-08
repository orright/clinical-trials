"use client";

import { useEffect, useState } from "react";

type HealthState = "checking" | "online" | "offline";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export function SystemStatusBadge() {
  const [state, setState] = useState<HealthState>("checking");

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE}/health`, { signal: controller.signal })
      .then((res) => setState(res.ok ? "online" : "offline"))
      .catch(() => setState("offline"));
    return () => controller.abort();
  }, []);

  const styles: Record<HealthState, string> = {
    checking: "bg-amber-50 text-amber-800 border-amber-200",
    online: "bg-emerald-50 text-emerald-800 border-emerald-200",
    offline: "bg-slate-100 text-slate-700 border-slate-200",
  };

  const labels: Record<HealthState, string> = {
    checking: "后端状态检测中…",
    online: "后端 API 已连接",
    offline: "后端 API 未启动",
  };

  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${styles[state]}`}
    >
      <span className="h-2 w-2 rounded-full bg-current" />
      {labels[state]}
    </span>
  );
}
