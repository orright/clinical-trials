"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  createTenantApi,
  deleteTenantApi,
  type ApiTenantDirectoryItem,
} from "@/lib/api-admin";
import { ApiError } from "@/lib/api-client";

export function TenantDirectoryPanel({
  tenants,
  onReload,
  onNotice,
  onError,
}: {
  tenants: ApiTenantDirectoryItem[];
  onReload: () => Promise<void>;
  onNotice: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [createOpen, setCreateOpen] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [withAdmin, setWithAdmin] = useState(false);
  const [adminName, setAdminName] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [confirmDelete, setConfirmDelete] = useState<ApiTenantDirectoryItem | null>(null);
  const [busy, setBusy] = useState(false);

  const handleCreate = async () => {
    if (code.trim().length < 2 || name.trim().length < 2) {
      onError("请填写至少 2 个字符的租户编号与租户名称");
      return;
    }
    if (withAdmin && (!adminName.trim() || !adminEmail.trim() || adminPassword.length < 8)) {
      onError("若同步创建初始管理员，请完整填写姓名、邮箱及不少于 8 位密码");
      return;
    }
    setBusy(true);
    try {
      const created = await createTenantApi({
        code: code.trim(),
        name: name.trim(),
        ...(withAdmin
          ? {
              admin_full_name: adminName.trim(),
              admin_email: adminEmail.trim(),
              admin_password: adminPassword,
            }
          : {}),
      });
      setCreateOpen(false);
      setCode("");
      setName("");
      setWithAdmin(false);
      setAdminName("");
      setAdminEmail("");
      setAdminPassword("");
      await onReload();
      onNotice(
        `已新增租户 [${created.code}] ${created.name}` +
          (created.user_count > 0 ? "，并创建了该租户的初始管理员账号" : ""),
      );
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "新增租户失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (target: ApiTenantDirectoryItem) => {
    setBusy(true);
    try {
      await deleteTenantApi(target.id);
      setConfirmDelete(null);
      await onReload();
      onNotice(`已删除租户 [${target.code}] ${target.name}，并写入只追加审计日志`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "删除租户失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] shadow-[var(--shadow-card)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-5 py-3.5">
        <div>
          <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">
            平台租户目录（{tenants.length}）
          </h3>
          <p className="mt-0.5 text-[11.5px] text-[var(--ink-muted)]">
            支持新增独立租户及清理尚无项目与审计留痕的空租户
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setCreateOpen((prev) => !prev)}
        >
          {createOpen ? "收起表单" : "+ 新增租户"}
        </Button>
      </div>

      {createOpen && (
        <div className="border-b border-[var(--border)] bg-[var(--bg-toolbar)]/50 p-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="text-[12px]">
              <span className="text-[var(--ink-secondary)]">租户编号 *</span>
              <input
                type="text"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="例如：TENANT-002"
                className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] bg-white px-3"
              />
            </label>
            <label className="text-[12px] sm:col-span-2">
              <span className="text-[var(--ink-secondary)]">租户名称 *</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：星海医药研发（上海）有限公司"
                className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] bg-white px-3"
              />
            </label>
          </div>

          <label className="mt-3 inline-flex cursor-pointer items-center gap-2 text-[12px] text-[var(--ink-primary)]">
            <input
              type="checkbox"
              checked={withAdmin}
              onChange={(e) => setWithAdmin(e.target.checked)}
            />
            <span>同步创建该租户的初始管理员账号（选填）</span>
          </label>

          {withAdmin && (
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="text-[12px]">
                <span className="text-[var(--ink-secondary)]">管理员姓名 *</span>
                <input
                  type="text"
                  value={adminName}
                  onChange={(e) => setAdminName(e.target.value)}
                  placeholder="例如：李主任"
                  className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] bg-white px-3"
                />
              </label>
              <label className="text-[12px]">
                <span className="text-[var(--ink-secondary)]">管理员邮箱 *</span>
                <input
                  type="email"
                  value={adminEmail}
                  onChange={(e) => setAdminEmail(e.target.value)}
                  placeholder="admin@tenant-002.com"
                  className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] bg-white px-3"
                />
              </label>
              <label className="text-[12px]">
                <span className="text-[var(--ink-secondary)]">初始密码（≥ 8 位）*</span>
                <input
                  type="password"
                  value={adminPassword}
                  onChange={(e) => setAdminPassword(e.target.value)}
                  placeholder="输入初始密码"
                  className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] bg-white px-3"
                />
              </label>
            </div>
          )}

          <div className="mt-3 flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={busy}
              onClick={() => void handleCreate()}
            >
              {busy ? "创建中…" : "确认新增租户"}
            </Button>
          </div>
        </div>
      )}

      {confirmDelete && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--fail-border)] bg-[var(--fail-bg)] px-5 py-3 text-[12.5px]">
          <span className="font-semibold text-[var(--fail-ink)]">
            确认删除租户 [{confirmDelete.code}] {confirmDelete.name}？此操作不可撤销。
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={busy}
              onClick={() => setConfirmDelete(null)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={busy}
              onClick={() => void handleDelete(confirmDelete)}
            >
              {busy ? "删除中…" : "确认永久删除"}
            </Button>
          </div>
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-[12.5px]">
          <thead>
            <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
              <th className="px-4 py-2.5 font-semibold">租户编号</th>
              <th className="px-4 py-2.5 font-semibold">租户名称</th>
              <th className="px-4 py-2.5 font-semibold">成员 / 项目 / 中心 / 案例</th>
              <th className="px-4 py-2.5 font-semibold">创建日期</th>
              <th className="px-4 py-2.5 text-right font-semibold">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {tenants.map((item) => (
              <tr key={item.id} className="hover:bg-[var(--bg-toolbar)]/40">
                <td className="font-mono-num whitespace-nowrap px-4 py-2.5 font-bold text-[var(--ink-primary)]">
                  {item.code}
                </td>
                <td className="px-4 py-2.5 font-semibold text-[var(--ink-primary)]">
                  {item.name}
                  {item.is_current && (
                    <span className="ml-2 rounded bg-[var(--brand-soft)] px-1.5 py-0.5 text-[10.5px] font-semibold text-[var(--brand)]">
                      当前所属
                    </span>
                  )}
                </td>
                <td className="font-mono-num whitespace-nowrap px-4 py-2.5 text-[var(--ink-secondary)]">
                  {item.user_count} 人 · {item.study_count} 项 · {item.site_count} 中心 ·{" "}
                  {item.case_count} 例
                </td>
                <td className="font-mono-num whitespace-nowrap px-4 py-2.5 text-[var(--ink-muted)]">
                  {item.created_at.slice(0, 10)}
                </td>
                <td className="whitespace-nowrap px-4 py-2.5 text-right">
                  {item.is_current ? (
                    <span className="text-[11.5px] text-[var(--ink-muted)]">当前租户不可删</span>
                  ) : (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setConfirmDelete(item)}
                      className="cursor-pointer font-medium text-[var(--fail-ink)] hover:underline disabled:opacity-50"
                    >
                      删除租户
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
