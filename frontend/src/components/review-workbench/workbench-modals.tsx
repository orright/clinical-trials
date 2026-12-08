"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import type { DiscrepancyQuery } from "@/lib/clinical-store";

interface RunCompareModalProps {
  open: boolean;
  onClose: () => void;
  caseId: string;
}

const DIFF_ROWS = [
  {
    code: "INC-03",
    v1: "413 μmol/L (07-12) · 符合入选",
    v2: "443 μmol/L (07-15 最新) · 符合入选",
    status: "事实更新 · 仍符合",
    changed: false,
  },
  {
    code: "EXC-05",
    v1: "ALT 0.45×ULN · 未见医嘱单（信息不足）",
    v2: "ALT 0.45×ULN · eGFR 149.4 · 检出头孢哌酮舒巴坦（待人工确认）",
    status: "底层证据变化 · 强制重审",
    changed: true,
  },
  {
    code: "INC-01 / 02 / 04",
    v1: "全部符合入选（已人工核对）",
    v2: "证据指纹未变 · 自动继承 v1 核对态",
    status: "未变化 · 已继承",
    changed: false,
  },
];

export function RunCompareModal({ open, onClose, caseId }: RunCompareModalProps) {
  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="审核轮次对比"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-[740px] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-[var(--border)] pb-3">
          <div>
            <h2 className="text-[15px] font-bold text-[var(--ink-primary)]">
              {caseId} 审核轮次差异对比（Run v1 → Run v2）
            </h2>
            <p className="mt-0.5 text-[12px] text-[var(--ink-muted)]">
              仅当底层证据与初筛结论均未变动时继承上一轮人工改判；证据变动项强制标记重审
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>

        <table className="mt-4 w-full border-collapse text-left text-[12px]">
          <thead>
            <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
              <th className="w-32 px-3 py-2 font-semibold">标准编号</th>
              <th className="px-3 py-2 font-semibold">Run v1 (07-13)</th>
              <th className="px-3 py-2 font-semibold">Run v2 (07-15 补传后)</th>
              <th className="w-40 px-3 py-2 font-semibold">继承策略</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {DIFF_ROWS.map((row) => (
              <tr key={row.code} className={row.changed ? "bg-[var(--warn-bg)]" : ""}>
                <td className="font-mono-num whitespace-nowrap px-3 py-2.5 font-bold text-[var(--ink-primary)]">
                  {row.code}
                </td>
                <td className="px-3 py-2.5 text-[var(--ink-secondary)]">{row.v1}</td>
                <td className="px-3 py-2.5 font-medium text-[var(--ink-primary)]">{row.v2}</td>
                <td
                  className={`px-3 py-2.5 font-semibold ${
                    row.changed ? "text-[var(--warn-ink)]" : "text-[var(--pass-ink)]"
                  }`}
                >
                  {row.status}
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className="mt-4 flex justify-end border-t border-[var(--border)] pt-3">
          <Button variant="primary" size="sm" onClick={onClose}>
            返回当前轮次 Run v2
          </Button>
        </div>
      </div>
    </div>
  );
}

interface ReturnForInfoModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: (items: string[], comment: string) => void;
  caseId: string;
  exc05Pending: boolean;
  queries: DiscrepancyQuery[];
}

export function ReturnForInfoModal({
  open,
  onClose,
  onConfirm,
  caseId,
  exc05Pending,
  queries,
}: ReturnForInfoModalProps) {
  const presets = [
    ...(exc05Pending
      ? ["EXC-05：头孢哌酮舒巴坦停药证明及 PI 合并用药确认"]
      : []),
    "EXC-12：筛选前 28 天其他临床试验参与史研究者问诊记录",
    "源文档 Query：更正住院病程 P14“2岁女童”性别笔误",
    ...queries
      .filter((q) => !q.text.includes("2岁女童"))
      .map((q) => `${q.id}：${q.text}`),
  ];

  const [selected, setSelected] = useState<string[]>(presets);
  const [comment, setComment] = useState("请在 24 小时内补传确认记录并触发新一轮复核。");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setSelected(
        exc05Pending
          ? [
              "EXC-05：头孢哌酮舒巴坦停药证明及 PI 合并用药确认",
              "源文档 Query：更正住院病程 P14“2岁女童”性别笔误",
            ]
          : ["源文档 Query：更正住院病程 P14“2岁女童”性别笔误"],
      );
      setError(null);
    }
  }, [exc05Pending, open]);

  if (!open) return null;

  const toggleItem = (item: string) => {
    setError(null);
    setSelected((prev) =>
      prev.includes(item) ? prev.filter((x) => x !== item) : [...prev, item],
    );
  };

  const handleSubmit = () => {
    if (selected.length === 0) {
      setError("请至少勾选一项需要 CRC 补充或澄清的事项");
      return;
    }
    onConfirm(selected, comment.trim());
    onClose();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="退回补材"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-[540px] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-[var(--border)] pb-3">
          <div>
            <h2 className="text-[15px] font-bold text-[var(--ink-primary)]">
              退回中心补充材料（{caseId}）
            </h2>
            <p className="mt-0.5 text-[12px] text-[var(--ink-muted)]">
              退回后将向 Site 02 协调员（CRC）生成补材待办，并保留当前 Run v2 复核快照
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>

        <div className="mt-4 space-y-2.5 text-[12px]">
          <div className="font-semibold text-[var(--ink-primary)]">
            勾选缺失或待澄清事项 *
            {!exc05Pending && (
              <span className="ml-2 font-normal text-[var(--pass-ink)]">
                （EXC-05 已确认清除，自动移出待补清单）
              </span>
            )}
          </div>
          {presets.map((item) => (
            <label
              key={item}
              className="flex cursor-pointer items-start gap-2.5 rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] px-3 py-2 text-[var(--ink-primary)]"
            >
              <input
                type="checkbox"
                checked={selected.includes(item)}
                onChange={() => toggleItem(item)}
                className="mt-0.5 accent-[var(--brand)]"
              />
              <span>{item}</span>
            </label>
          ))}

          <label className="block pt-1">
            <span className="font-semibold text-[var(--ink-primary)]">给 CRC 的补充说明</span>
            <textarea
              rows={2}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] px-3 py-2 text-[12px] text-[var(--ink-primary)]"
            />
          </label>

          {error && (
            <div className="rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-3 py-2 font-semibold text-[var(--fail-ink)]">
              {error}
            </div>
          )}
        </div>

        <div className="mt-4 flex justify-end gap-2 border-t border-[var(--border)] pt-3">
          <Button variant="secondary" size="sm" onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" size="sm" onClick={handleSubmit}>
            确认退回并通知 CRC
          </Button>
        </div>
      </div>
    </div>
  );
}
