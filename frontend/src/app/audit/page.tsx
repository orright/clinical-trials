"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { DownloadIcon } from "@/components/ui/icons";
import {
  downloadAuditCsvApi,
  fetchAuditLogsApi,
  getAuthSession,
  type ApiAuditLog,
} from "@/lib/api-client";
import {
  getAllAuditLogs,
  triggerTextDownload,
  useWorkspaceState,
} from "@/lib/clinical-store";

interface DisplayAuditRow {
  id: string;
  timestamp: string;
  actor: string;
  role: string;
  actionLabel: string;
  target: string;
  detail: string;
}

function formatIsoStamp(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export default function AuditPage() {
  const { state } = useWorkspaceState();
  const localLogs = getAllAuditLogs(state);

  const [keyword, setKeyword] = useState("");
  const [roleFilter, setRoleFilter] = useState("all");
  const [remoteLogs, setRemoteLogs] = useState<ApiAuditLog[] | null>(null);
  const [connected, setConnected] = useState(false);

  const loadRemote = useCallback(async (kw: string, role: string) => {
    const session = getAuthSession();
    if (!session) {
      setConnected(false);
      setRemoteLogs(null);
      return;
    }
    try {
      const rows = await fetchAuditLogsApi({ keyword: kw, role });
      setRemoteLogs(rows);
      setConnected(true);
    } catch {
      setConnected(false);
      setRemoteLogs(null);
    }
  }, []);

  useEffect(() => {
    void loadRemote(keyword, roleFilter);
  }, [keyword, roleFilter, loadRemote]);

  const displayRows: DisplayAuditRow[] =
    connected && remoteLogs !== null
      ? remoteLogs.map((row) => ({
          id: row.event_code,
          timestamp: formatIsoStamp(row.created_at),
          actor: row.actor_name,
          role: row.actor_role,
          actionLabel: row.action_label,
          target: row.target_label,
          detail: row.detail,
        }))
      : localLogs
          .filter((log) => {
            const matchesRole = roleFilter === "all" || log.role === roleFilter;
            const q = keyword.trim().toLowerCase();
            const matchesQuery =
              !q ||
              log.id.toLowerCase().includes(q) ||
              log.target.toLowerCase().includes(q) ||
              log.actionLabel.toLowerCase().includes(q) ||
              log.detail.toLowerCase().includes(q) ||
              log.actor.toLowerCase().includes(q);
            return matchesRole && matchesQuery;
          })
          .map((log) => ({
            id: log.id,
            timestamp: log.timestamp,
            actor: log.actor,
            role: log.role,
            actionLabel: log.actionLabel,
            target: log.target,
            detail: log.detail,
          }));

  const handleExportCsv = async () => {
    if (connected) {
      try {
        const csvText = await downloadAuditCsvApi({ keyword, role: roleFilter });
        triggerTextDownload("CRA-ssistant-审计日志.csv", csvText, "text/csv;charset=utf-8");
        return;
      } catch {
        // Fallback to local export below
      }
    }
    const header = "事件编号,时间戳,操作人,角色,业务事件,目标对象,合规摘要";
    const body = displayRows.map((l) =>
      [l.id, l.timestamp, l.actor, l.role, l.actionLabel, l.target, l.detail]
        .map((v) => `"${v.replace(/"/g, '""')}"`)
        .join(","),
    );
    triggerTextDownload(
      "CRA-ssistant-审计日志.csv",
      `\uFEFF${[header, ...body].join("\n")}`,
      "text/csv;charset=utf-8",
    );
  };

  return (
    <AppShell
      fullHeight
      topBar={
        <>
          <div className="flex items-center gap-2.5 whitespace-nowrap">
            <h1 className="text-[15px] font-bold text-[var(--ink-primary)]">只追加审计日志与隐私合规</h1>
            <span className="rounded-[var(--radius-sm)] bg-[var(--pass-bg)] px-2 py-0.5 text-[12px] font-semibold text-[var(--pass-ink)]">
              只追加不可篡改
            </span>
          </div>
          <div className="flex items-center gap-3">
            {!connected && (
              <Link
                href="/login"
                className="text-[12px] font-semibold text-[var(--brand)] hover:underline"
              >
                登录查看实时数据库流水
              </Link>
            )}
            <span className="hidden text-[12px] text-[var(--ink-secondary)] lg:inline">
              文档解析与推理均经零留存合规通道
            </span>
            <Button variant="secondary" size="sm" onClick={() => void handleExportCsv()}>
              <DownloadIcon />
              导出审计 CSV
            </Button>
          </div>
        </>
      }
    >
      <div className="flex h-full flex-col gap-4 overflow-y-auto p-5">
        <div className="grid grid-cols-1 gap-3 border-b border-[var(--border)] pb-3.5 md:grid-cols-3 md:divide-x md:divide-[var(--border)]">
          <div className="md:pr-5">
            <div className="text-[12px] text-[var(--ink-muted)]">患者隐私脱敏保护</div>
            <div className="mt-0.5 text-[18px] font-bold text-[var(--pass-ink)]">0 次敏感信息外泄</div>
            <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
              推理前自动替换姓名、身份证与住院号，报告永久仅保留筛选号
            </div>
          </div>
          <div className="md:px-5">
            <div className="text-[12px] text-[var(--ink-muted)]">多中心数据隔离守卫</div>
            <div className="mt-0.5 text-[18px] font-bold text-[var(--ink-primary)]">
              机构 / 试验 / 中心隔离
            </div>
            <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
              审计员默认仅可查看脱敏筛选号与审计流水，禁止解密病历原件姓名
            </div>
          </div>
          <div className="md:pl-5">
            <div className="text-[12px] text-[var(--ink-muted)]">
              {connected ? "数据库只追加记录" : "当前留痕记录"}
            </div>
            <div className="font-mono-num mt-0.5 text-[18px] font-bold text-[var(--ink-primary)]">
              {displayRows.length} 条记录
            </div>
            <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
              实时记录标准发布、上传校验、AI 初筛、人工改判与报告导出
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2">
            <input
              type="search"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="按筛选号、操作人或事件检索"
              className="h-8 w-80 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 text-[12px] text-[var(--ink-primary)]"
            />
            <select
              aria-label="按角色筛选审计日志"
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
              className="h-8 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] text-[var(--ink-primary)]"
            >
              <option value="all">全部角色</option>
              <option value="CRA">CRA</option>
              <option value="CRC">CRC</option>
              <option value="项目管理员">项目管理员</option>
              <option value="审计员">审计员</option>
              <option value="自动任务">自动任务</option>
            </select>
          </div>
          <span className="text-[12px] text-[var(--ink-muted)]">
            命中 {displayRows.length} 条不可篡改事件
          </span>
        </div>

        <div className="overflow-x-auto rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)]">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[12px] text-[var(--ink-muted)]">
                <th className="w-32 whitespace-nowrap px-4 py-2.5 font-semibold">事件编号</th>
                <th className="w-44 whitespace-nowrap px-4 py-2.5 font-semibold">时间戳</th>
                <th className="w-40 whitespace-nowrap px-4 py-2.5 font-semibold">操作人 / 角色</th>
                <th className="w-40 whitespace-nowrap px-4 py-2.5 font-semibold">业务事件</th>
                <th className="w-44 whitespace-nowrap px-4 py-2.5 font-semibold">目标对象</th>
                <th className="px-4 py-2.5 font-semibold">合规摘要（不含敏感身份信息）</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)] text-[12px]">
              {displayRows.map((log) => (
                <tr key={log.id} className="hover:bg-[var(--bg-toolbar)]">
                  <td className="font-mono-num whitespace-nowrap px-4 py-3 font-bold text-[var(--ink-primary)]">
                    {log.id}
                  </td>
                  <td className="font-mono-num whitespace-nowrap px-4 py-3 text-[var(--ink-secondary)]">
                    {log.timestamp}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    <span className="font-semibold text-[var(--ink-primary)]">{log.actor}</span>{" "}
                    <span className="text-[var(--ink-muted)]">· {log.role}</span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 font-semibold text-[var(--brand)]">
                    {log.actionLabel}
                  </td>
                  <td className="font-mono-num whitespace-nowrap px-4 py-3 text-[var(--ink-primary)]">
                    {log.target}
                  </td>
                  <td className="px-4 py-3 text-[var(--ink-secondary)]">{log.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="flex items-center justify-between border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-4 py-2.5 text-[12px] text-[var(--ink-muted)]">
            <span>审计日志采用只追加存储，任何角色均不可修改或删除历史留痕</span>
            <span>时间基准：东八区 (UTC+8)</span>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
