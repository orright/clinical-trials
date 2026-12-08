"use client";

import { useEffect, useState } from "react";

import { subscribeCaseEvents } from "@/lib/api-cases";

export interface CaseParseProgress {
  progress: number;
  page?: number;
  totalPages?: number;
}

export function useQueueParseSync({
  parsingCaseIds,
  onRefreshSilent,
}: {
  parsingCaseIds: string[];
  onRefreshSilent: () => Promise<void>;
}): Record<string, CaseParseProgress> {
  const [progressByCase, setProgressByCase] = useState<Record<string, CaseParseProgress>>({});
  const key = parsingCaseIds.join(",");

  useEffect(() => {
    const activeIds = key ? key.split(",") : [];
    const activeSet = new Set(activeIds);

    setProgressByCase((prev) => {
      const next: Record<string, CaseParseProgress> = {};
      let changed = false;
      for (const [cid, info] of Object.entries(prev)) {
        if (activeSet.has(cid)) {
          next[cid] = info;
        } else {
          changed = true;
        }
      }
      return changed ? next : prev;
    });

    if (activeIds.length === 0) return;

    const cleanups = activeIds.map((cid) =>
      subscribeCaseEvents(cid, (ev) => {
        if (ev.event === "document_parsing") {
          const pct = Math.max(8, Math.min(95, Number(ev.data.progress ?? 10)));
          setProgressByCase((prev) => ({
            ...prev,
            [cid]: { ...prev[cid], progress: Math.max(prev[cid]?.progress ?? 0, pct) },
          }));
        } else if (ev.event === "document_progress") {
          const pct = Math.max(8, Math.min(99, Number(ev.data.progress ?? 20)));
          const page = Number(ev.data.page ?? 0) || undefined;
          const totalPages = Number(ev.data.total_pages ?? 0) || undefined;
          setProgressByCase((prev) => ({
            ...prev,
            [cid]: { progress: pct, page, totalPages },
          }));
        } else if (
          ev.event === "document_parsed" ||
          ev.event === "document_failed" ||
          ev.event === "document_cancelled"
        ) {
          void onRefreshSilent();
        }
      }),
    );

    const timer = window.setInterval(() => {
      void onRefreshSilent();
    }, 3500);

    return () => {
      for (const stop of cleanups) stop();
      window.clearInterval(timer);
    };
  }, [key, onRefreshSilent]);

  return progressByCase;
}
