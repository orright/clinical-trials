"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { UploadIcon } from "@/components/ui/icons";
import {
  ApiError,
  createCriteriaDraftApi,
  deleteCriteriaVersionApi,
  importCriteriaJsonApi,
  publishCriteriaVersionApi,
  type ApiCriteriaVersion,
  type ApiStudy,
} from "@/lib/api-client";

const SAMPLE_IMPORT_JSON = JSON.stringify(
  {
    入选标准评估: [
      { 序号: "1", 评估内容: "年龄1~18岁（不含18岁）的儿童或青少年患者（签署知情同意书日起）；" },
    ],
    排除标准评估: [{ 序号: "1", 评估内容: "诊断为急性早幼粒细胞白血病患者；" }],
  },
  null,
  2,
);

const POLICY_LABELS: Record<string, string> = {
  must_have_objective_record: "必须有客观检验/影像记录",
  negative_if_unmentioned_pending_pi: "未见阳性记录（待 PI 问诊确认）",
  conditional_by_demographics: "按人口学条件适用",
};

export function StudyCriteriaPanel({
  study,
  versions,
  selectedVersionId,
  canManage = true,
  onSelectVersion,
  onReload,
  onNotice,
  onError,
}: {
  study: ApiStudy;
  versions: ApiCriteriaVersion[];
  selectedVersionId: string | null;
  canManage?: boolean;
  onSelectVersion: (id: string) => void;
  onReload: () => Promise<void>;
  onNotice: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [filter, setFilter] = useState<"all" | "inclusion" | "exclusion">("all");
  const [importOpen, setImportOpen] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [importLabel, setImportLabel] = useState(`V${versions.length + 1}.0`);
  const [importJsonText, setImportJsonText] = useState(SAMPLE_IMPORT_JSON);
  const [busy, setBusy] = useState(false);

  const activeVersion = versions.find((v) => v.id === selectedVersionId) ?? versions[0] ?? null;
  const rows = activeVersion?.criteria ?? [];
  const visible = filter === "all" ? rows : rows.filter((c) => c.criterion_type === filter);
  const incCount = rows.filter((c) => c.criterion_type === "inclusion").length;
  const excCount = rows.filter((c) => c.criterion_type === "exclusion").length;

  const handleCloneDraft = async () => {
    setBusy(true);
    try {
      const nextLabel = `V${versions.length + 1}.0`;
      const created = await createCriteriaDraftApi(study.id, nextLabel, activeVersion?.id);
      await onReload();
      onSelectVersion(created.id);
      onNotice(`已基于 ${activeVersion?.version_label ?? "模板"} 克隆修订草稿 ${created.version_label}`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "创建修订草稿失败");
    } finally {
      setBusy(false);
    }
  };

  const handlePublish = async () => {
    if (!activeVersion || activeVersion.status !== "draft") return;
    setBusy(true);
    try {
      const pub = await publishCriteriaVersionApi(study.id, activeVersion.id);
      await onReload();
      onNotice(`已发布不可变锁定版本 ${pub.version_label}，并写入只追加审计日志`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "发布版本失败");
    } finally {
      setBusy(false);
    }
  };

  const handleImportJson = async () => {
    setBusy(true);
    try {
      const parsed = JSON.parse(importJsonText) as Record<string, unknown>;
      const created = await importCriteriaJsonApi(study.id, importLabel.trim(), parsed, false);
      await onReload();
      onSelectVersion(created.id);
      setImportOpen(false);
      onNotice(`已导入 ${created.version_label}（共 ${created.criteria.length} 条标准，草稿态）`);
    } catch (err) {
      if (err instanceof SyntaxError) {
        onError("JSON 语法有误，请检查括号与引号");
      } else {
        onError(err instanceof ApiError ? err.message : "导入评估表 JSON 失败");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteVersion = async () => {
    if (!activeVersion) return;
    setBusy(true);
    try {
      const deletedLabel = activeVersion.version_label;
      await deleteCriteriaVersionApi(study.id, activeVersion.id);
      setConfirmDeleteOpen(false);
      await onReload();
      onNotice(`已删除入排标准版本 ${deletedLabel}，并写入只追加审计日志`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "删除入排标准版本失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={activeVersion?.id ?? ""}
            onChange={(e) => {
              setConfirmDeleteOpen(false);
              onSelectVersion(e.target.value);
            }}
            className="font-mono-num h-8 rounded border border-[var(--border-strong)] bg-white px-2.5 text-[12.5px] font-semibold"
          >
            {versions.length === 0 ? (
              <option value="">暂无标准版本</option>
            ) : (
              versions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.version_label} · {v.status === "published" ? "已发布锁定" : "草稿"}（
                  {v.criteria.length} 条）
                </option>
              ))
            )}
          </select>
          <div className="inline-flex rounded border border-[var(--border)] bg-[var(--bg-toolbar)] p-0.5 text-[11.5px]">
            {(
              [
                ["all", `全部 (${rows.length})`],
                ["inclusion", `入选 (${incCount})`],
                ["exclusion", `排除 (${excCount})`],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setFilter(k)}
                className={`cursor-pointer rounded px-2 py-0.5 font-medium ${
                  filter === k
                    ? "bg-[var(--brand)] text-white"
                    : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canManage && (
            <>
              <Button variant="secondary" size="sm" onClick={() => setImportOpen((o) => !o)}>
                <UploadIcon />
                导入评估表 JSON
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={busy}
                onClick={() => void handleCloneDraft()}
              >
                克隆修订草稿
              </Button>
              {activeVersion?.status === "draft" && (
                <Button
                  variant="primary"
                  size="sm"
                  disabled={busy}
                  onClick={() => void handlePublish()}
                >
                  发布并锁定版本
                </Button>
              )}
              {activeVersion && (
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => setConfirmDeleteOpen((prev) => !prev)}
                  className="text-[var(--fail-ink)] hover:bg-[var(--fail-bg)] hover:text-[var(--fail-ink)]"
                >
                  删除当前版本
                </Button>
              )}
            </>
          )}
        </div>
      </div>

      {confirmDeleteOpen && activeVersion && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--fail-border)] bg-[var(--fail-bg)] px-4 py-3 text-[12.5px]">
          <span className="font-semibold text-[var(--fail-ink)]">
            确认删除入排标准版本「{activeVersion.version_label}」（
            {activeVersion.status === "published" ? "已发布锁定" : "草稿"}，共{" "}
            {activeVersion.criteria.length} 条）？若已关联历史审核轮次，后端将按合规要求拦截删除。
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={busy}
              onClick={() => setConfirmDeleteOpen(false)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={busy}
              onClick={() => void handleDeleteVersion()}
            >
              {busy ? "删除中…" : "确认删除版本"}
            </Button>
          </div>
        </div>
      )}

      {importOpen && (
        <div className="rounded-[var(--radius-md)] border border-[var(--brand)]/35 bg-[var(--bg-toolbar)]/70 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[12.5px] font-bold text-[var(--ink-primary)]">
              导入《入组审核评估表.json》为新草稿版本
            </span>
            <input
              type="text"
              value={importLabel}
              onChange={(e) => setImportLabel(e.target.value)}
              placeholder="版本号如 V2.2"
              className="font-mono-num h-8 w-32 rounded border border-[var(--border-strong)] bg-white px-2 text-[12px]"
            />
          </div>
          <textarea
            rows={7}
            value={importJsonText}
            onChange={(e) => setImportJsonText(e.target.value)}
            className="font-mono-num mt-2 w-full rounded border border-[var(--border-strong)] bg-white p-2.5 text-[11.5px]"
          />
          <div className="mt-2 flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setImportOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={busy}
              onClick={() => void handleImportJson()}
            >
              确认导入草稿
            </Button>
          </div>
        </div>
      )}

      <div className="overflow-x-auto rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)]">
        <table className="w-full min-w-[560px] border-collapse text-left text-[12.5px]">
          <thead>
            <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
              <th className="w-24 whitespace-nowrap px-3.5 py-2.5 font-semibold">编号</th>
              <th className="w-20 whitespace-nowrap px-3.5 py-2.5 font-semibold">类型</th>
              <th className="px-3.5 py-2.5 font-semibold">入排标准条文</th>
              <th className="w-52 whitespace-nowrap px-3.5 py-2.5 font-semibold">证据核查策略</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {visible.length === 0 ? (
              <tr>
                <td colSpan={4} className="py-10 text-center text-[var(--ink-muted)]">
                  当前项目尚未导入入排标准，请点击「导入评估表 JSON」创建并发布标准版本
                </td>
              </tr>
            ) : (
              visible.map((c) => (
                <tr key={c.id}>
                  <td className="font-mono-num whitespace-nowrap px-3.5 py-2.5 font-bold text-[var(--brand)]">
                    {c.code}
                  </td>
                  <td className="whitespace-nowrap px-3.5 py-2.5">
                    <span
                      className={`inline-block whitespace-nowrap rounded px-2 py-0.5 text-[11px] font-semibold ${
                        c.criterion_type === "inclusion"
                          ? "bg-[var(--pass-bg)] text-[var(--pass-ink)]"
                          : "bg-[var(--fail-bg)] text-[var(--fail-ink)]"
                      }`}
                    >
                      {c.criterion_type === "inclusion" ? "入选" : "排除"}
                    </span>
                  </td>
                  <td className="px-3.5 py-2.5 text-[var(--ink-primary)]">{c.text}</td>
                  <td className="px-3.5 py-2.5 text-[11.5px] text-[var(--ink-secondary)]">
                    {POLICY_LABELS[c.evidence_policy] ?? c.evidence_policy}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
