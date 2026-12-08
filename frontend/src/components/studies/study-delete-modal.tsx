"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { ApiStudy } from "@/lib/api-client";

export function StudyDeleteModal({
  study,
  deleting,
  onCancel,
  onConfirm,
}: {
  study: ApiStudy;
  deleting: boolean;
  onCancel: () => void;
  onConfirm: () => Promise<void>;
}) {
  const [confirmCode, setConfirmCode] = useState("");
  const matched = confirmCode.trim() === study.code;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
      <div className="w-full max-w-[460px] rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-xl">
        <h3 className="text-[15px] font-bold text-[var(--fail-ink)]">
          永久删除试验项目：{study.code}
        </h3>
        <p className="mt-2 text-[12.5px] leading-relaxed text-[var(--ink-secondary)]">
          即将永久删除项目「<strong className="text-[var(--ink-primary)]">{study.name}</strong>
          」及其下全部研究中心（{study.sites.length} 个）、入排标准版本、受试者案例、审核轮次与对象存储文件。
          只追加 GCP 审计日志将按合规要求保留。此操作不可撤销。
        </p>

        <label className="mt-4 block text-[12px]">
          <span className="text-[var(--ink-secondary)]">
            请输入方案编号 <code className="font-mono-num font-bold text-[var(--fail-ink)]">{study.code}</code> 以确认删除：
          </span>
          <input
            type="text"
            value={confirmCode}
            onChange={(e) => setConfirmCode(e.target.value)}
            placeholder={study.code}
            className="font-mono-num mt-1.5 h-9 w-full rounded border border-[var(--border-strong)] px-3 text-[13px]"
          />
        </label>

        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" size="sm" disabled={deleting} onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="danger"
            size="sm"
            disabled={!matched || deleting}
            onClick={() => void onConfirm()}
          >
            {deleting ? "正在彻底删除…" : "确认永久删除项目"}
          </Button>
        </div>
      </div>
    </div>
  );
}
