"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { DownloadIcon } from "@/components/ui/icons";
import {
  ApiError,
  downloadAuditCsvApi,
  fetchAuditLogsApi,
  getAuthSession,
  type ApiAuditLog,
} from "@/lib/api-client";

function downloadCsvFile(filename: string, content: string): void {
  const blob = new Blob([content], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function formatIsoStamp(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export default function AuditPage() {
  const [keyword, setKeyword] = useState("");
  const [roleFilter, setRoleFilter] = useState("all");
  const [logs, setLogs] = useState<ApiAuditLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadRemote = useCallback(async (kw: string, role: string) => {
    const session = getAuthSession();
    if (!session) {
      setLogs([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setErrorMsg(null);
    try {
      const rows = await fetchAuditLogsApi({ keyword: kw, role });
      setLogs(rows);
    } catch (err) {
      setLogs([]);
      setErrorMsg(err instanceof ApiError ? err.message : "加载审计日志失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRemote(keyword, roleFilter);
    const onAuth = () => void loadRemote(keyword, roleFilter);
    window.addEventListener("cra-auth-changed", onAuth);
    return () => window.removeEventListener("cra-auth-changed", onAuth);
  }, [keyword, roleFilter, loadRemote]);

  const handleExportCsv = async () => {
    setErrorMsg(null);
    try {
      const csvText = await downloadAuditCsvApi({ keyword, role: roleFilter });
      downloadCsvFile("CRA-ssistant-审计日志.csv", csvText);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "导出审计 CSV 失败");
    }
  };

  return (
    <AppShell
      fullHeight
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2 whitespace-nowrap">
            <h1 className="truncate text-[14px] font-bold text-[var(--ink-primary)] sm:text-[15px]">
              <span className="hidden sm:inline">只追加审计日志与隐私合规</span>
              <span className="sm:hidden">审计日志</span>
            </h1>
            <span className="hidden rounded-[var(--radius-sm)] bg-[var(--pass-bg)] px-2 py-0.5 text-[11.5px] font-semibold text-[var(--pass-ink)] sm:inline">
              只追加不可篡改
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <span className="hidden text-[12px] text-[var(--ink-secondary)] lg:inline">
              文档解析与推理均经零留存合规通道
            </span>
            <Button variant="secondary" size="sm" onClick={() => void handleExportCsv()}>
              <DownloadIcon />
              <span className="hidden sm:inline">导出审计 CSV</span>
              <span className="sm:hidden">导出 CSV</span>
            </Button>
          </div>
        </>
      }
    >
      <div className="flex h-full flex-col gap-4 overflow-y-auto p-3.5 md:p-5">
        {errorMsg && (
          <div className="rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-4 py-2 text-[12px] font-semibold text-[var(--fail-ink)]">
            {errorMsg}
          </div>
        )}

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
            <div className="text-[12px] text-[var(--ink-muted)]">数据库只追加记录</div>
            <div className="font-mono-num mt-0.5 text-[18px] font-bold text-[var(--ink-primary)]">
              {logs.length} 条记录
            </div>
            <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
              实时记录标准发布、上传校验、AI 初筛、人工改判与报告导出
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
            <input
              type="search"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="按筛选号、操作人或事件检索"
              className="h-8 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 text-[12px] text-[var(--ink-primary)] sm:w-80"
            />
            <select
              aria-label="按角色筛选审计日志"
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
              className="h-8 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] text-[var(--ink-primary)] sm:w-auto"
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
            命中 {logs.length} 条不可篡改事件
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
              {loading ? (
                <tr>
                  <td colSpan={6} className="py-10 text-center text-[var(--ink-muted)]">
                    正在加载审计日志…
                  </td>
                </tr>
              ) : logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-10 text-center text-[var(--ink-muted)]">
                    暂无符合条件的审计日志记录
                  </td>
                </tr>
              ) : (
                logs.map((row) => (
                  <tr key={row.id} className="hover:bg-[var(--bg-toolbar)]">
                    <td className="font-mono-num whitespace-nowrap px-4 py-3 font-bold text-[var(--ink-primary)]">
                      {row.event_code}
                    </td>
                    <td className="font-mono-num whitespace-nowrap px-4 py-3 text-[var(--ink-secondary)]">
                      {formatIsoStamp(row.created_at)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <span className="font-semibold text-[var(--ink-primary)]">
                        {row.actor_name}
                      </span>{" "}
                      <span className="text-[var(--ink-muted)]">· {row.actor_role}</span>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-semibold text-[var(--brand)]">
                      {row.action_label}
                    </td>
                    <td className="font-mono-num whitespace-nowrap px-4 py-3 text-[var(--ink-primary)]">
                      {row.target_label}
                    </td>
                    <td className="px-4 py-3 text-[var(--ink-secondary)]">{row.detail}</td>
                  </tr>
                ))
              )}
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
