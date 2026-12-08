"use client";

import { useCallback, useEffect, useState } from "react";

import type {
  CaseWorkflowState,
  EligibilityImpact,
} from "@/components/ui/status-badge";
import {
  ACTIVE_STUDY,
  AUDIT_LOGS,
  CRITERIA_ROWS,
  SCREENING_CASES,
  type AuditLogEntry,
  type CriterionRow,
  type ScreeningCaseSummary,
} from "@/lib/mock-clinical-data";

const STORE_KEY = "cra_ssistant_workspace_state_v1";
const SYNC_EVENT = "cra-workspace-state-updated";

export interface CriterionOverride {
  impact: EligibilityImpact;
  note: string;
  updatedAt: string;
  reviewer: string;
}

export interface DiscrepancyQuery {
  id: string;
  caseId: string;
  text: string;
  createdAt: string;
  status: "open" | "sent";
}

export interface ReturnRecord {
  items: string[];
  comment: string;
  returnedAt: string;
}

export interface WorkspaceState {
  overrides: Record<string, Record<string, CriterionOverride>>;
  queries: Record<string, DiscrepancyQuery[]>;
  returns: Record<string, ReturnRecord>;
  addedCases: ScreeningCaseSummary[];
  deletedCaseIds: string[];
  addedAuditLogs: AuditLogEntry[];
}

const EMPTY_STATE: WorkspaceState = {
  overrides: {},
  queries: {},
  returns: {},
  addedCases: [],
  deletedCaseIds: [],
  addedAuditLogs: [],
};

function nowStamp(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function readWorkspaceState(): WorkspaceState {
  if (typeof window === "undefined") return EMPTY_STATE;
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (!raw) return EMPTY_STATE;
    const parsed = JSON.parse(raw) as Partial<WorkspaceState>;
    return {
      overrides: parsed.overrides ?? {},
      queries: parsed.queries ?? {},
      returns: parsed.returns ?? {},
      addedCases: parsed.addedCases ?? [],
      deletedCaseIds: parsed.deletedCaseIds ?? [],
      addedAuditLogs: parsed.addedAuditLogs ?? [],
    };
  } catch {
    return EMPTY_STATE;
  }
}

export function writeWorkspaceState(next: WorkspaceState): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify(next));
    window.dispatchEvent(new Event(SYNC_EVENT));
  } catch {
    // Ignore storage write failures
  }
}

export function useWorkspaceState() {
  const [state, setState] = useState<WorkspaceState>(EMPTY_STATE);

  useEffect(() => {
    setState(readWorkspaceState());
    const onSync = () => setState(readWorkspaceState());
    window.addEventListener(SYNC_EVENT, onSync);
    window.addEventListener("storage", onSync);
    return () => {
      window.removeEventListener(SYNC_EVENT, onSync);
      window.removeEventListener("storage", onSync);
    };
  }, []);

  const updateState = useCallback(
    (updater: (prev: WorkspaceState) => WorkspaceState) => {
      const current = readWorkspaceState();
      const next = updater(current);
      writeWorkspaceState(next);
      setState(next);
    },
    [],
  );

  const saveCriterionOverride = useCallback(
    (caseId: string, code: string, impact: EligibilityImpact, note: string) => {
      const ts = nowStamp();
      const labelMap: Record<EligibilityImpact, string> = {
        eligible_pass: "符合入选",
        ineligible_fail: "不符合入选",
        exclusion_cleared: "未触发排除",
        excluded_fail: "触发排除",
        uncertain: "待人工确认",
        pending_pi_confirmation: "待PI问诊确认",
        insufficient: "信息不足",
        not_applicable: "不适用",
      };
      updateState((prev) => {
        const nextCaseOverrides = {
          ...(prev.overrides[caseId] ?? {}),
          [code]: { impact, note, updatedAt: ts, reviewer: "林清 (CRA)" },
        };
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: "Site 02",
          actionLabel: "人工复核改判",
          actionCode: "CRITERION_OVERRIDDEN",
          target: `${caseId} · ${code}`,
          detail: `人工复核为「${labelMap[impact]}」，依据：${note}`,
        };
        return {
          ...prev,
          overrides: { ...prev.overrides, [caseId]: nextCaseOverrides },
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  const addDiscrepancyQuery = useCallback(
    (caseId: string, text: string) => {
      const ts = nowStamp();
      updateState((prev) => {
        const existing = prev.queries[caseId] ?? [];
        if (existing.some((q) => q.text === text)) return prev;
        const priorCreated = prev.addedAuditLogs.filter(
          (l) => l.actionCode === "QUERY_CREATED",
        ).length;
        const nextQuery: DiscrepancyQuery = {
          id: `QRY-${101 + priorCreated}`,
          caseId,
          text,
          createdAt: ts,
          status: "open",
        };
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: "Site 02",
          actionLabel: "创建源文档质疑",
          actionCode: "QUERY_CREATED",
          target: `${caseId} · ${nextQuery.id}`,
          detail: text,
        };
        return {
          ...prev,
          queries: { ...prev.queries, [caseId]: [nextQuery, ...existing] },
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  const removeDiscrepancyQuery = useCallback(
    (caseId: string, queryId: string) => {
      const ts = nowStamp();
      updateState((prev) => {
        const target = (prev.queries[caseId] ?? []).find((q) => q.id === queryId);
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: "Site 02",
          actionLabel: "撤销源文档质疑",
          actionCode: "QUERY_REVOKED",
          target: `${caseId} · ${queryId}`,
          detail: target ? `撤销质疑记录：${target.text}` : `撤销质疑 ${queryId}`,
        };
        return {
          ...prev,
          queries: {
            ...prev.queries,
            [caseId]: (prev.queries[caseId] ?? []).filter((q) => q.id !== queryId),
          },
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  const recordReturnForInfo = useCallback(
    (caseId: string, items: string[], comment: string) => {
      const ts = nowStamp();
      updateState((prev) => {
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: "Site 02",
          actionLabel: "退回中心补材",
          actionCode: "CASE_RETURNED",
          target: `${caseId} · 补材待办`,
          detail: `退回 ${items.length} 项待补充/澄清事项：${comment || "详见清单"}`,
        };
        return {
          ...prev,
          returns: {
            ...prev.returns,
            [caseId]: { items, comment, returnedAt: ts },
          },
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  const addScreeningCase = useCallback(
    (created: ScreeningCaseSummary) => {
      const ts = nowStamp();
      updateState((prev) => {
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: created.siteCode,
          actionLabel: "新建受试者筛查档案",
          actionCode: "CASE_CREATED",
          target: `${created.caseId} · ${created.runLabel}`,
          detail: `按筛选号建档（ICF ${created.icfDate}，筛选日 ${created.screeningDate}）`,
        };
        return {
          ...prev,
          addedCases: [created, ...prev.addedCases],
          deletedCaseIds: prev.deletedCaseIds.filter((id) => id !== created.caseId),
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  const deleteScreeningCase = useCallback(
    (caseId: string, reason?: string) => {
      const ts = nowStamp();
      const note = reason?.trim() || "从本中心受试者复核队列移除";
      updateState((prev) => {
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: "Site 02",
          actionLabel: "删除筛查档案",
          actionCode: "CASE_DELETED",
          target: caseId,
          detail: `${note}（队列软删除并保留审计记录）`,
        };
        const nextDeleted = prev.deletedCaseIds.includes(caseId)
          ? prev.deletedCaseIds
          : [caseId, ...prev.deletedCaseIds];
        return {
          ...prev,
          addedCases: prev.addedCases.filter((c) => c.caseId !== caseId),
          deletedCaseIds: nextDeleted,
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  const appendReportExportLog = useCallback(
    (caseId: string, format: string) => {
      const ts = nowStamp();
      updateState((prev) => {
        const log: AuditLogEntry = {
          id: `AUD-${9410 + prev.addedAuditLogs.length}`,
          timestamp: ts,
          actor: "林清",
          role: "CRA",
          site: "Site 02",
          actionLabel: `导出评估报告 (${format})`,
          actionCode: "REPORT_EXPORTED",
          target: `${caseId} · Run v2`,
          detail: `导出 ${format} 评估报告（仅保留受试者筛选号，含最新复核结论与 GCP 声明）`,
        };
        return {
          ...prev,
          addedAuditLogs: [log, ...prev.addedAuditLogs],
        };
      });
    },
    [updateState],
  );

  return {
    state,
    saveCriterionOverride,
    addDiscrepancyQuery,
    removeDiscrepancyQuery,
    recordReturnForInfo,
    addScreeningCase,
    deleteScreeningCase,
    appendReportExportLog,
  };
}

export function getResolvedCriteria(
  state: WorkspaceState,
  caseId: string,
): CriterionRow[] {
  const caseOverrides = state.overrides[caseId] ?? {};
  return CRITERIA_ROWS.map((row) => {
    const ov = caseOverrides[row.code];
    if (!ov) return row;
    return {
      ...row,
      impact: ov.impact,
      defaultOverrideNote: ov.note,
    };
  });
}

export function getResolvedCases(state: WorkspaceState): ScreeningCaseSummary[] {
  const deletedSet = new Set(state.deletedCaseIds);
  const combined = [...state.addedCases, ...SCREENING_CASES].filter(
    (item) => !deletedSet.has(item.caseId),
  );
  return combined.map((item) => {
    const caseOverrides = state.overrides[item.caseId];
    const ret = state.returns[item.caseId];
    if (!caseOverrides && !ret) return item;

    const resolvedRows = getResolvedCriteria(state, item.caseId);
    const pendingReview = resolvedRows.filter((r) => r.impact === "uncertain").length;
    const hasExcluded = resolvedRows.some(
      (r) => r.impact === "excluded_fail" || r.impact === "ineligible_fail",
    );
    const exc05Cleared =
      item.caseId === "S02-0148" && caseOverrides?.["EXC-05"]?.impact === "exclusion_cleared";
    const exclusionCleared = item.exclusionCleared + (exc05Cleared ? 1 : 0);

    let workflowState: CaseWorkflowState = item.workflowState;
    if (ret) {
      workflowState = "need_more_info";
    } else if (hasExcluded) {
      workflowState = "excluded_alert";
    } else if (pendingReview === 0 && item.workflowState === "in_review") {
      workflowState = "screened_pass";
    }

    return {
      ...item,
      exclusionCleared,
      pendingReview,
      workflowState,
      updatedAt: ret ? "刚刚退回补材" : "刚刚复核更新",
    };
  });
}

export function getAllAuditLogs(state: WorkspaceState): AuditLogEntry[] {
  return [...state.addedAuditLogs, ...AUDIT_LOGS];
}

export function buildReportMarkdown(
  caseSummary: ScreeningCaseSummary,
  rows: CriterionRow[],
  queries: DiscrepancyQuery[],
): string {
  const impactZh: Record<EligibilityImpact, string> = {
    eligible_pass: "符合入选",
    ineligible_fail: "不符合入选",
    exclusion_cleared: "未触发排除",
    excluded_fail: "触发排除",
    uncertain: "待人工确认",
    pending_pi_confirmation: "待PI问诊确认",
    insufficient: "信息不足",
    not_applicable: "不适用",
  };
  const pending = rows.filter((r) => r.impact === "uncertain").length;
  const excluded = rows.some(
    (r) => r.impact === "excluded_fail" || r.impact === "ineligible_fail",
  );
  const conclusion = excluded
    ? "存在疑似排除项（请研究者复核）"
    : pending > 0
      ? `初筛待确认（仍有 ${pending} 项需 CRA 复核）`
      : "初筛符合方案标准（待主要研究者 PI 最终签批）";

  const lines: string[] = [
    `# 临床试验受试者入组审核评估报告`,
    ``,
    `- **试验方案**：${ACTIVE_STUDY.code}（${ACTIVE_STUDY.version}）`,
    `- **研究中心**：${caseSummary.siteName}`,
    `- **受试者筛选号**：${caseSummary.caseId}（严格脱敏，不含真实姓名）`,
    `- **人口学与锚点**：${caseSummary.sex} · ${caseSummary.ageLabel} · ICF ${caseSummary.icfDate} · 筛选日 ${caseSummary.screeningDate}`,
    `- **审核轮次快照**：${caseSummary.runLabel}（共 ${caseSummary.totalPages} 页，有效 ${caseSummary.validPages} 页，过滤 ${caseSummary.filteredNoisePages} 页误拍/重复页）`,
    `- **总体初筛结论**：**${conclusion}**`,
    ``,
    `## 一、源文档矛盾与质疑清单`,
    `- 住院病程记录 P14 模板笔误记为“2岁女童”，与 P13 ICF 及 6 份院内化验单（男）不一致；第三方 G-6-PD 报告年龄四舍五入记“3岁”。`,
    ...queries.map((q) => `- [${q.id}] ${q.text}（${q.createdAt}）`),
    ``,
    `## 二、入排标准逐条核对明细`,
    `| 编号 | 标准与核查依据 | 页码索引 | 审核结论 |`,
    `| --- | --- | --- | --- |`,
    ...rows.map((r) => {
      const note = r.defaultOverrideNote ? `；人工复核：${r.defaultOverrideNote}` : "";
      const evidence = `${r.calcHighlight ? `${r.calcHighlight} · ` : ""}${r.calcDetail || r.warnDetail || ""}${note}`;
      return `| ${r.code} | ${r.title}（${evidence}） | ${r.sourceLabel} | ${impactZh[r.impact]} |`;
    }),
    ``,
    `---`,
    `> GCP 合规声明：本报告仅供 CRA / CRC 资料核查辅助，最终入组资格须由主要研究者（PI）确认并签批。`,
  ];
  return lines.join("\n");
}

export function triggerTextDownload(filename: string, content: string, mime: string): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
