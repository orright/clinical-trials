"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  createSiteApi,
  grantStudyMembershipApi,
  revokeStudyMembershipApi,
  updateSiteApi,
  type ApiStudyMembership,
  type ApiTenantUser,
  type StudyRoleCode,
} from "@/lib/api-admin";
import { ApiError, type ApiSite, type ApiStudy } from "@/lib/api-client";

const ROLE_LABELS_ZH: Record<StudyRoleCode, string> = {
  admin: "项目管理员 (Admin)",
  pm: "项目经理 (PM)",
  cra: "临床监查员 (CRA)",
  crc: "中心协调员 (CRC)",
  auditor: "只读审计员 (Auditor)",
};

export function StudySitesPanel({
  study,
  onChanged,
  onNotice,
  onError,
}: {
  study: ApiStudy;
  onChanged: () => Promise<void>;
  onNotice: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [creating, setCreating] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [coord, setCoord] = useState("");
  const [sitePi, setSitePi] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editCoord, setEditCoord] = useState("");
  const [editSitePi, setEditSitePi] = useState("");
  const [saving, setSaving] = useState(false);

  const handleCreate = async () => {
    if (!code.trim() || !name.trim()) {
      onError("请填写研究中心编号与中心名称");
      return;
    }
    setSaving(true);
    try {
      await createSiteApi(study.id, {
        code: code.trim(),
        name: name.trim(),
        coordinator_name: coord.trim(),
        principal_investigator: sitePi.trim(),
      });
      setCode("");
      setName("");
      setCoord("");
      setSitePi("");
      setCreating(false);
      await onChanged();
      onNotice("已新增研究中心并写入审计日志");
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "新增研究中心失败");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveEdit = async (site: ApiSite) => {
    if (!editName.trim()) return;
    setSaving(true);
    try {
      await updateSiteApi(study.id, site.id, {
        name: editName.trim(),
        coordinator_name: editCoord.trim(),
        principal_investigator: editSitePi.trim(),
      });
      setEditingId(null);
      await onChanged();
      onNotice(`已更新研究中心 ${site.code}`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "更新研究中心失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">
            参研中心清单（{study.sites.length}）
          </h3>
          <p className="text-[12px] text-[var(--ink-muted)]">
            每个中心在数据库层按 Site 级强隔离，CRC 默认仅可见所属中心受试者
          </p>
        </div>
        <Button variant="primary" size="sm" onClick={() => setCreating((v) => !v)}>
          {creating ? "收起表单" : "+ 新增研究中心"}
        </Button>
      </div>

      {creating && (
        <div className="rounded-[var(--radius-md)] border border-[var(--brand)]/35 bg-[var(--bg-toolbar)]/70 p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">中心编号 *</span>
              <input
                type="text"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="如 Site 03"
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2.5"
              />
            </label>
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">中心医院名称 *</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 华南儿童医院血液科"
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2.5"
              />
            </label>
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">分中心主要研究员（PI）</span>
              <input
                type="text"
                value={sitePi}
                onChange={(e) => setSitePi(e.target.value)}
                placeholder="选填（为空回退牵头 PI）"
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2.5"
              />
            </label>
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">主要协调员（CRC）</span>
              <input
                type="text"
                value={coord}
                onChange={(e) => setCoord(e.target.value)}
                placeholder="选填"
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2.5"
              />
            </label>
          </div>
          <div className="mt-3 flex justify-end">
            <Button
              variant="primary"
              size="sm"
              disabled={saving}
              onClick={() => void handleCreate()}
            >
              {saving ? "保存中…" : "确认新增中心"}
            </Button>
          </div>
        </div>
      )}

      <div className="overflow-x-auto rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)]">
        <table className="w-full border-collapse text-left text-[12.5px]">
          <thead>
            <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
              <th className="w-28 px-3.5 py-2.5 font-semibold">中心编号</th>
              <th className="px-3.5 py-2.5 font-semibold">研究中心名称</th>
              <th className="w-40 px-3.5 py-2.5 font-semibold">分中心 PI</th>
              <th className="w-36 px-3.5 py-2.5 font-semibold">协调员 (CRC)</th>
              <th className="w-28 px-3.5 py-2.5 text-right font-semibold">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {study.sites.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-8 text-center text-[var(--ink-muted)]">
                  该项目尚未添加研究中心，点击右上角「+ 新增研究中心」开始配置
                </td>
              </tr>
            ) : (
              study.sites.map((site) => {
                const isEditing = editingId === site.id;
                return (
                  <tr key={site.id}>
                    <td className="font-mono-num px-3.5 py-2.5 font-bold text-[var(--brand)]">
                      {site.code}
                    </td>
                    <td className="px-3.5 py-2.5">
                      {isEditing ? (
                        <input
                          type="text"
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          className="h-7 w-full rounded border border-[var(--border-strong)] px-2"
                        />
                      ) : (
                        <span className="font-medium text-[var(--ink-primary)]">{site.name}</span>
                      )}
                    </td>
                    <td className="px-3.5 py-2.5 text-[var(--ink-secondary)]">
                      {isEditing ? (
                        <input
                          type="text"
                          value={editSitePi}
                          onChange={(e) => setEditSitePi(e.target.value)}
                          placeholder="留空回退牵头 PI"
                          className="h-7 w-full rounded border border-[var(--border-strong)] px-2"
                        />
                      ) : (
                        site.principal_investigator || "跟随牵头 PI"
                      )}
                    </td>
                    <td className="px-3.5 py-2.5 text-[var(--ink-secondary)]">
                      {isEditing ? (
                        <input
                          type="text"
                          value={editCoord}
                          onChange={(e) => setEditCoord(e.target.value)}
                          className="h-7 w-full rounded border border-[var(--border-strong)] px-2"
                        />
                      ) : (
                        site.coordinator_name || "待分配"
                      )}
                    </td>
                    <td className="space-x-2 px-3.5 py-2.5 text-right">
                      {isEditing ? (
                        <>
                          <button
                            type="button"
                            disabled={saving}
                            onClick={() => void handleSaveEdit(site)}
                            className="cursor-pointer font-semibold text-[var(--brand)] hover:underline"
                          >
                            保存
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="cursor-pointer text-[var(--ink-muted)] hover:underline"
                          >
                            取消
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setEditingId(site.id);
                            setEditName(site.name);
                            setEditCoord(site.coordinator_name);
                            setEditSitePi(site.principal_investigator ?? "");
                          }}
                          className="cursor-pointer font-semibold text-[var(--brand)] hover:underline"
                        >
                          编辑
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function StudyMembershipsPanel({
  study,
  memberships,
  tenantUsers,
  canManage,
  onChanged,
  onNotice,
  onError,
}: {
  study: ApiStudy;
  memberships: ApiStudyMembership[];
  tenantUsers: ApiTenantUser[];
  canManage: boolean;
  onChanged: () => Promise<void>;
  onNotice: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState<StudyRoleCode>("cra");
  const [siteId, setSiteId] = useState<string>("__study_wide__");
  const [piiView, setPiiView] = useState(false);
  const [saving, setSaving] = useState(false);

  const isAuditor = role === "auditor";

  const handleGrant = async () => {
    if (!userId) {
      onError("请先选择租户成员");
      return;
    }
    setSaving(true);
    try {
      await grantStudyMembershipApi(study.id, {
        user_id: userId,
        site_id: siteId === "__study_wide__" ? null : siteId,
        role,
        unredacted_pii_view: isAuditor ? false : piiView,
      });
      await onChanged();
      onNotice("已分配项目/中心权限并写入只追加审计日志");
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "分配成员权限失败");
    } finally {
      setSaving(false);
    }
  };

  const handleRevoke = async (m: ApiStudyMembership) => {
    try {
      await revokeStudyMembershipApi(study.id, m.id);
      await onChanged();
      onNotice(`已撤销 ${m.user_full_name} 的 ${m.role.toUpperCase()} 权限`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "撤销权限失败");
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">
          项目成员与未脱敏原件权限（{memberships.length}）
        </h3>
        <p className="text-[12px] text-[var(--ink-muted)]">
          独立控制 Org / Study / Site 作用域与「未脱敏原件查看（unredacted_pii_view）」；审计员永久禁止原件权限
        </p>
      </div>

      {canManage && (
        <div className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)]/70 p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">选择租户成员 *</span>
              <select
                value={userId}
                onChange={(e) => setUserId(e.target.value)}
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2"
              >
                <option value="">请选择成员…</option>
                {tenantUsers
                  .filter((u) => u.is_active)
                  .map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name} ({u.email})
                    </option>
                  ))}
              </select>
            </label>
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">项目角色 *</span>
              <select
                value={role}
                onChange={(e) => {
                  const next = e.target.value as StudyRoleCode;
                  setRole(next);
                  if (next === "auditor") {
                    setPiiView(false);
                    setSiteId("__study_wide__");
                  }
                }}
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2"
              >
                {(Object.keys(ROLE_LABELS_ZH) as StudyRoleCode[]).map((r) => (
                  <option key={r} value={r}>
                    {ROLE_LABELS_ZH[r]}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">数据作用域（中心）</span>
              <select
                value={siteId}
                onChange={(e) => setSiteId(e.target.value)}
                className="mt-1 h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2"
              >
                <option value="__study_wide__">全项目（所有中心）</option>
                {study.sites.map((s) => (
                  <option key={s.id} value={s.id}>
                    [{s.code}] {s.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <label
              className={`inline-flex items-center gap-2 text-[12px] ${
                isAuditor ? "text-[var(--ink-muted)]" : "cursor-pointer text-[var(--ink-primary)]"
              }`}
            >
              <input
                type="checkbox"
                disabled={isAuditor}
                checked={!isAuditor && piiView}
                onChange={(e) => setPiiView(e.target.checked)}
              />
              <span>
                开通「未脱敏临床原件查看权限（unredacted_pii_view）」
                {isAuditor && "（审计员永久禁用）"}
              </span>
            </label>
            <Button variant="primary" size="sm" disabled={saving} onClick={() => void handleGrant()}>
              {saving ? "授权中…" : "+ 分配成员权限"}
            </Button>
          </div>
        </div>
      )}

      <div className="overflow-x-auto rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)]">
        <table className="w-full border-collapse text-left text-[12.5px]">
          <thead>
            <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
              <th className="px-3.5 py-2.5 font-semibold">成员</th>
              <th className="px-3.5 py-2.5 font-semibold">角色</th>
              <th className="px-3.5 py-2.5 font-semibold">数据作用域</th>
              <th className="px-3.5 py-2.5 font-semibold">未脱敏原件权限</th>
              <th className="w-24 px-3.5 py-2.5 text-right font-semibold">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {memberships.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-8 text-center text-[var(--ink-muted)]">
                  暂无显式项目成员授权记录
                </td>
              </tr>
            ) : (
              memberships.map((m) => (
                <tr key={m.id}>
                  <td className="px-3.5 py-2.5">
                    <div className="font-semibold text-[var(--ink-primary)]">
                      {m.user_full_name}
                    </div>
                    <div className="font-mono-num text-[11px] text-[var(--ink-muted)]">
                      {m.user_email}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5">
                    <span className="rounded bg-[var(--brand-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
                      {ROLE_LABELS_ZH[m.role] ?? m.role}
                    </span>
                  </td>
                  <td className="px-3.5 py-2.5 text-[var(--ink-secondary)]">
                    {m.site_code ? `[${m.site_code}] ${m.site_name}` : "全项目（所有中心）"}
                  </td>
                  <td className="px-3.5 py-2.5">
                    {m.unredacted_pii_view ? (
                      <span className="rounded bg-[var(--warn-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--warn-ink)]">
                        允许查看原件
                      </span>
                    ) : (
                      <span className="rounded bg-[var(--bg-toolbar)] px-2 py-0.5 text-[11px] text-[var(--ink-muted)]">
                        仅限脱敏文本
                      </span>
                    )}
                  </td>
                  <td className="px-3.5 py-2.5 text-right">
                    {canManage && (
                      <button
                        type="button"
                        onClick={() => void handleRevoke(m)}
                        className="cursor-pointer font-semibold text-[var(--fail-ink)] hover:underline"
                      >
                        撤销
                      </button>
                    )}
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
