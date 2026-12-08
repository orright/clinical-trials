"use client";

import { useEffect, useRef } from "react";

import type { LiveRunProgress } from "@/components/review-workbench/run-progress-banner";
import { subscribeCaseEvents } from "@/lib/api-cases";
import { fetchAssessmentRunsApi } from "@/lib/api-runs";

interface UseCaseLiveSyncParams {
  caseId: string;
  parsingDocIds: string[];
  liveRunId: string | null;
  activeDocId: string;
  includeRaw: boolean;
  refreshCaseDetail: () => Promise<unknown>;
  loadPages: (docId: string, rawFlag: boolean) => Promise<void>;
  onUpdateRunJob: (updater: (prev: LiveRunProgress | null) => LiveRunProgress | null) => void;
  onFinishRun: (runId: string) => Promise<void>;
}

export function useCaseLiveSync({
  caseId,
  parsingDocIds,
  liveRunId,
  activeDocId,
  includeRaw,
  refreshCaseDetail,
  loadPages,
  onUpdateRunJob,
  onFinishRun,
}: UseCaseLiveSyncParams) {
  const parsingKey = parsingDocIds.join(",");
  const hasLiveWork = parsingDocIds.length > 0 || liveRunId !== null;
  const finishedRunsRef = useRef<Set<string>>(new Set());
  const callbacksRef = useRef({
    activeDocId,
    includeRaw,
    refreshCaseDetail,
    loadPages,
    onUpdateRunJob,
    onFinishRun,
  });
  callbacksRef.current = {
    activeDocId,
    includeRaw,
    refreshCaseDetail,
    loadPages,
    onUpdateRunJob,
    onFinishRun,
  };

  useEffect(() => {
    if (!hasLiveWork) return;
    const parsingSet = new Set(parsingKey ? parsingKey.split(",") : []);

    const triggerFinishOnce = (rid: string) => {
      if (!rid || finishedRunsRef.current.has(rid)) return;
      finishedRunsRef.current.add(rid);
      void callbacksRef.current.onFinishRun(rid);
    };

    const unsubscribe = subscribeCaseEvents(caseId, (ev) => {
      if (
        ev.event === "document_parsed" ||
        ev.event === "document_failed" ||
        ev.event === "document_cancelled"
      ) {
        const docId = String(ev.data.document_id ?? "");
        if (!docId || !parsingSet.has(docId)) return;
        parsingSet.delete(docId);
        void callbacksRef.current.refreshCaseDetail().then(() => {
          const { activeDocId: curDoc, includeRaw: curRaw, loadPages: reload } =
            callbacksRef.current;
          if (curDoc) void reload(curDoc, curRaw);
        });
        return;
      }

      // Strictly filter all run_* events to the currently tracked liveRunId
      // (SSE replays historical events from prior runs on connect).
      if (!liveRunId) return;
      const evRunId = String(ev.data.run_id ?? "");
      if (evRunId !== liveRunId) return;

      if (ev.event === "run_started") {
        callbacksRef.current.onUpdateRunJob((prev) =>
          prev && prev.runId === liveRunId
            ? {
                ...prev,
                progress: Math.max(prev.progress, 15),
                stageLabel: "Stage 1：正在抽取脱敏临床事实与指标…",
              }
            : prev,
        );
      } else if (ev.event === "run_stage1_done") {
        callbacksRef.current.onUpdateRunJob((prev) =>
          prev && prev.runId === liveRunId
            ? {
                ...prev,
                progress: Math.max(prev.progress, 45),
                stageLabel: "Stage 1 完成，正在 4 路并行评估入排标准…",
              }
            : prev,
        );
      } else if (ev.event === "run_stage2_progress") {
        const done = Number(ev.data.completed_batches ?? 0);
        const total = Number(ev.data.total_batches ?? 1);
        const pct = Number(ev.data.progress ?? 70);
        callbacksRef.current.onUpdateRunJob((prev) =>
          prev && prev.runId === liveRunId
            ? {
                ...prev,
                progress: Math.max(prev.progress, pct),
                stageLabel: `Stage 2 并行推理中（已完成 ${done}/${total} 批入排标准）…`,
              }
            : prev,
        );
      } else if (ev.event === "run_completed" || ev.event === "run_failed") {
        triggerFinishOnce(evRunId);
      }
    });

    const timer = window.setInterval(() => {
      if (parsingSet.size > 0) {
        void callbacksRef.current.refreshCaseDetail().then(() => {
          const { activeDocId: curDoc, includeRaw: curRaw, loadPages: reload } =
            callbacksRef.current;
          if (curDoc) void reload(curDoc, curRaw);
        });
      }
      if (liveRunId && !finishedRunsRef.current.has(liveRunId)) {
        void fetchAssessmentRunsApi(caseId).then((list) => {
          const hit = list.find((r) => r.id === liveRunId);
          if (hit && (hit.status === "completed" || hit.status === "failed")) {
            triggerFinishOnce(hit.id);
          }
        });
      }
    }, 4000);

    return () => {
      unsubscribe();
      window.clearInterval(timer);
    };
  }, [caseId, hasLiveWork, liveRunId, parsingKey]);
}
