"use client";

import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { createStudyApi, updateStudyApi } from "@/lib/api-admin";
import { ApiError, type ApiStudy } from "@/lib/api-client";
import { buildStudyHref, resolveStudyVersionLabel } from "@/lib/portal-context";

export function StudyCreateCard({
  onCreated,
  onError,
}: {
  onCreated: (study: ApiStudy) => Promise<void>;
  onError: (msg: string) => void;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [sponsorName, setSponsorName] = useState("");
  const [leadPi, setLeadPi] = useState("");
  const [strictPii, setStrictPii] = useState(true);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async () => {
    if (!code.trim() || !name.trim()) {
      onError("请填写试验方案编号与项目名称");
      return;
    }
    setSaving(true);
    try {
      const created = await createStudyApi({
        code: code.trim(),
        name: name.trim(),
        sponsor_name: sponsorName.trim(),
        principal_investigator: leadPi.trim(),
        strict_pii_redaction: strictPii,
      });
      setCode("");
      setName("");
      setSponsorName("");
      setLeadPi("");
      setStrictPii(true);
      await onCreated(created);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "创建试验项目失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-[var(--radius-lg)] border border-[var(--brand)]/35 bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-sheet)]">
      <h2 className="text-[14px] font-bold text-[var(--ink-primary)]">新建临床试验项目</h2>
      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <label className="text-[12px]">
          <span className="text-[var(--ink-secondary)]">方案编号 *</span>
          <input
            type="text"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="如 CT-2026-ONC-09"
            className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
          />
        </label>
        <label className="text-[12px] sm:col-span-2">
          <span className="text-[var(--ink-secondary)]">试验项目全称 *</span>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="输入方案名称"
            className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
          />
        </label>
        <label className="text-[12px] sm:col-span-2">
          <span className="text-[var(--ink-secondary)]">申办方（Sponsor）</span>
          <input
            type="text"
            value={sponsorName}
            onChange={(e) => setSponsorName(e.target.value)}
            placeholder="如 华东儿科生物制药有限公司（选填）"
            className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
          />
        </label>
        <label className="text-[12px]">
          <span className="text-[var(--ink-secondary)]">牵头主要研究员（Lead PI）</span>
          <input
            type="text"
            value={leadPi}
            onChange={(e) => setLeadPi(e.target.value)}
            placeholder="如 张明远 主任医师（选填）"
            className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
          />
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px]">
          <input
            type="checkbox"
            checked={strictPii}
            onChange={(e) => setStrictPii(e.target.checked)}
          />
          <span>强制开启 PII 脱敏网关（送入大模型前严格替换姓名/住院号/身份证）</span>
        </label>
        <Button
          variant="primary"
          size="sm"
          disabled={saving}
          onClick={() => void handleSubmit()}
        >
          {saving ? "创建中…" : "确认创建项目"}
        </Button>
      </div>
    </div>
  );
}

export type StudyProjectTab = "criteria" | "sites" | "members";

export function StudyProfileCard({
  study,
  versionsCount,
  membershipsCount,
  activeTab,
  canManageStudy,
  isTenantAdmin,
  onSelectTab,
  onSaved,
  onRequestDelete,
  onError,
}: {
  study: ApiStudy;
  versionsCount: number;
  membershipsCount: number;
  activeTab: StudyProjectTab;
  canManageStudy: boolean;
  isTenantAdmin: boolean;
  onSelectTab: (tab: StudyProjectTab) => void;
  onSaved: () => Promise<void>;
  onRequestDelete: () => void;
  onError: (msg: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState(study.name);
  const [editSponsor, setEditSponsor] = useState(study.sponsor_name ?? "");
  const [editLeadPi, setEditLeadPi] = useState(study.principal_investigator ?? "");
  const [editStrictPii, setEditStrictPii] = useState(study.strict_pii_redaction);
  const [saving, setSaving] = useState(false);

  const startEdit = () => {
    setEditName(study.name);
    setEditSponsor(study.sponsor_name ?? "");
    setEditLeadPi(study.principal_investigator ?? "");
    setEditStrictPii(study.strict_pii_redaction);
    setEditing(true);
  };

  const handleSave = async () => {
    if (!editName.trim()) return;
    setSaving(true);
    try {
      await updateStudyApi(study.id, {
        name: editName.trim(),
        sponsor_name: editSponsor.trim(),
        principal_investigator: editLeadPi.trim(),
        strict_pii_redaction: editStrictPii,
      });
      setEditing(false);
      await onSaved();
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "更新项目配置失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-sheet)]">
      {editing ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="text-[12px] sm:col-span-3">
              <span className="text-[var(--ink-secondary)]">
                试验项目全称（<span className="font-mono-num font-semibold">{study.code}</span>）
              </span>
              <input
                type="text"
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] px-2.5 text-[13px]"
              />
            </label>
            <label className="text-[12px] sm:col-span-2">
              <span className="text-[var(--ink-secondary)]">申办方（Sponsor）</span>
              <input
                type="text"
                value={editSponsor}
                onChange={(e) => setEditSponsor(e.target.value)}
                placeholder="输入申办方名称"
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] px-2.5 text-[12.5px]"
              />
            </label>
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">牵头主要研究员（Lead PI）</span>
              <input
                type="text"
                value={editLeadPi}
                onChange={(e) => setEditLeadPi(e.target.value)}
                placeholder="输入牵头 PI"
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] px-2.5 text-[12.5px]"
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px]">
              <input
                type="checkbox"
                checked={editStrictPii}
                onChange={(e) => setEditStrictPii(e.target.checked)}
              />
              <span>强制开启 PII 脱敏网关</span>
            </label>
            <div className="flex gap-2">
              <Button variant="secondary" size="sm" onClick={() => setEditing(false)}>
                取消
              </Button>
              <Button variant="primary" size="sm" disabled={saving} onClick={() => void handleSave()}>
                保存配置
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono-num rounded bg-[var(--brand-soft)] px-2 py-0.5 text-[12px] font-bold text-[var(--brand)]">
                {study.code}
              </span>
              <span className="rounded bg-[var(--pass-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--pass-ink)]">
                {study.strict_pii_redaction ? "PII 脱敏网关已启用" : "脱敏策略：宽松"}
              </span>
              <span className="font-mono-num text-[12px] text-[var(--ink-muted)]">
                当前锁定标准：{resolveStudyVersionLabel(study)}
              </span>
            </div>
            <h2 className="mt-1.5 text-[17px] font-bold text-[var(--ink-primary)]">{study.name}</h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px] text-[var(--ink-secondary)]">
              <span>
                <span className="text-[var(--ink-muted)]">申办方：</span>
                <strong className="font-medium text-[var(--ink-primary)]">
                  {study.sponsor_name || "待维护"}
                </strong>
              </span>
              <span>
                <span className="text-[var(--ink-muted)]">牵头 PI：</span>
                <strong className="font-medium text-[var(--ink-primary)]">
                  {study.principal_investigator || "待维护"}
                </strong>
              </span>
              {study.tenant_name && (
                <span>
                  <span className="text-[var(--ink-muted)]">租户：</span>
                  <strong className="font-medium text-[var(--ink-primary)]">
                    {study.tenant_name}
                  </strong>
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {canManageStudy && (
              <Button variant="secondary" size="sm" onClick={startEdit}>
                编辑配置
              </Button>
            )}
            {isTenantAdmin && (
              <Button
                variant="ghost"
                size="sm"
                onClick={onRequestDelete}
                className="text-[var(--fail-ink)] hover:bg-[var(--fail-bg)] hover:text-[var(--fail-ink)]"
              >
                删除项目
              </Button>
            )}
            <Link href={buildStudyHref("/cases", study.id)}>
              <Button variant="primary" size="sm">
                进入筛查 →
              </Button>
            </Link>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="mt-4 flex gap-4 overflow-x-auto whitespace-nowrap border-t border-[var(--border-subtle)] pt-3 text-[12.5px] sm:gap-5 sm:text-[13px]">
        {(
          [
            ["criteria", `入排标准版本 (${versionsCount})`],
            ["sites", `研究中心管理 (${study.sites.length})`],
            ["members", `成员与原件权限 (${membershipsCount})`],
          ] as const
        ).map(([tabId, label]) => (
          <button
            key={tabId}
            type="button"
            onClick={() => onSelectTab(tabId)}
            className={`cursor-pointer border-b-2 pb-1.5 font-semibold transition-colors ${
              activeTab === tabId
                ? "border-[var(--brand)] text-[var(--brand)]"
                : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
