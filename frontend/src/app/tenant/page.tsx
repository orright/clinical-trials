"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AdminOnlyNotice } from "@/components/shell/admin-only-notice";
import { AppShell } from "@/components/shell/app-shell";
import { TenantDirectoryPanel } from "@/components/tenant/tenant-directory-panel";
import { Button } from "@/components/ui/button";
import { ArrowLeftIcon } from "@/components/ui/icons";
import { TopProgressBar } from "@/components/ui/skeleton";
import { TenantBodySkeleton } from "@/components/ui/admin-loading";
import {
  createTenantUserApi,
  fetchTenantDirectoryApi,
  fetchTenantOverviewApi,
  fetchTenantUsersApi,
  updateTenantProfileApi,
  updateTenantUserApi,
  type ApiTenantDirectoryItem,
  type ApiTenantOverview,
  type ApiTenantUser,
} from "@/lib/api-admin";
import { ApiError, getAuthSession } from "@/lib/api-client";

export default function TenantManagementPage() {
  const [loading, setLoading] = useState(true);
  const [isTenantAdmin, setIsTenantAdmin] = useState(false);
  const [tenant, setTenant] = useState<ApiTenantOverview | null>(null);
  const [tenantDirectory, setTenantDirectory] = useState<ApiTenantDirectoryItem[]>([]);
  const [users, setUsers] = useState<ApiTenantUser[]>([]);
  const [canListUsers, setCanListUsers] = useState(true);
  const [currentUserId, setCurrentUserId] = useState("");

  const [editingTenantName, setEditingTenantName] = useState(false);
  const [tenantNameDraft, setTenantNameDraft] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newIsAdmin, setNewIsAdmin] = useState(false);

  const [resetTarget, setResetTarget] = useState<ApiTenantUser | null>(null);
  const [resetPassword, setResetPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    const session = getAuthSession();
    if (!session) {
      setIsTenantAdmin(false);
      setLoading(false);
      return;
    }
    setCurrentUserId(session.user.id);
    setIsTenantAdmin(session.user.is_tenant_admin);
    if (!session.user.is_tenant_admin) {
      setTenant(null);
      setTenantDirectory([]);
      setUsers([]);
      setCanListUsers(false);
      setLoading(false);
      return;
    }
    try {
      const overview = await fetchTenantOverviewApi();
      setTenant(overview);
      setTenantNameDraft(overview.name);
      if (overview.can_manage_tenant) {
        setTenantDirectory(
          await fetchTenantDirectoryApi().catch(() => [] as ApiTenantDirectoryItem[]),
        );
      } else {
        setTenantDirectory([]);
      }
      try {
        setUsers(await fetchTenantUsersApi());
        setCanListUsers(true);
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          setCanListUsers(false);
          setUsers([]);
        } else {
          throw err;
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "加载租户信息失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
    const onAuth = () => void loadData();
    window.addEventListener("cra-auth-changed", onAuth);
    return () => window.removeEventListener("cra-auth-changed", onAuth);
  }, [loadData]);

  const handleSaveTenantName = async () => {
    if (!tenantNameDraft.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const updated = await updateTenantProfileApi(tenantNameDraft.trim());
      setTenant(updated);
      setEditingTenantName(false);
      setNotice("已更新租户名称并写入审计日志");
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "更新租户名称失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateUser = async () => {
    if (!newEmail.trim() || !newName.trim() || newPassword.length < 8) {
      setErrorMsg("请填写有效邮箱、姓名与不少于 8 位的初始密码");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await createTenantUserApi({
        email: newEmail.trim(),
        full_name: newName.trim(),
        password: newPassword,
        is_tenant_admin: newIsAdmin,
      });
      setCreateOpen(false);
      setNewEmail("");
      setNewName("");
      setNewPassword("");
      setNewIsAdmin(false);
      await loadData();
      setNotice("已创建新成员账号，可前往「项目管理」分配试验/中心权限");
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "新增成员失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleActive = async (u: ApiTenantUser) => {
    setErrorMsg(null);
    try {
      await updateTenantUserApi(u.id, { is_active: !u.is_active });
      await loadData();
      setNotice(`已${u.is_active ? "停用" : "启用"}成员账号 ${u.email}`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "更新成员状态失败");
    }
  };

  const handleToggleAdmin = async (u: ApiTenantUser) => {
    setErrorMsg(null);
    try {
      await updateTenantUserApi(u.id, { is_tenant_admin: !u.is_tenant_admin });
      await loadData();
      setNotice(`已更新 ${u.full_name} 的租户管理员权限`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "更新管理员角色失败");
    }
  };

  const handleUnlock = async (u: ApiTenantUser) => {
    setErrorMsg(null);
    try {
      await updateTenantUserApi(u.id, { unlock_account: true });
      await loadData();
      setNotice(`已解除 ${u.email} 的登录锁定`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "解除锁定失败");
    }
  };

  const handleResetPassword = async () => {
    if (!resetTarget || resetPassword.length < 8) {
      setErrorMsg("新密码不少于 8 位");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await updateTenantUserApi(resetTarget.id, { new_password: resetPassword });
      setResetTarget(null);
      setResetPassword("");
      setNotice(`已重置 ${resetTarget.email} 的登录密码并吊销旧会话`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "重置密码失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AppShell
      fullHeight
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2">
            <Link
              href="/workspace"
              className="inline-flex h-[30px] shrink-0 items-center gap-1 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-toolbar)] px-2.5 text-[12px] font-semibold text-[var(--ink-primary)] transition-colors hover:border-[var(--brand)] hover:bg-[var(--bg-selected)] hover:text-[var(--brand)]"
            >
              <ArrowLeftIcon width={13} height={13} />
              <span className="hidden sm:inline">我的工作台</span>
            </Link>
            <span className="hidden text-[var(--border-strong)] sm:inline">/</span>
            <h1 className="truncate text-[14px] font-bold text-[var(--ink-primary)] sm:text-[15px]">
              租户与账号管理
            </h1>
            {tenant && (
              <>
                <span className="hidden text-[var(--border-strong)] sm:inline">/</span>
                <span className="font-mono-num hidden truncate text-[13px] font-semibold text-[var(--ink-secondary)] sm:inline">
                  {tenant.code} · {tenant.name}
                </span>
              </>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {tenant?.can_manage_tenant && (
              <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
                <span className="hidden sm:inline">+ 新增成员账号</span>
                <span className="sm:hidden">+ 新增成员</span>
              </Button>
            )}
          </div>
        </>
      }
    >
      {loading && <TopProgressBar fixed />}
      {loading ? (
        <TenantBodySkeleton />
      ) : !isTenantAdmin ? (
        <AdminOnlyNotice moduleName="租户与账号管理" />
      ) : (
        <div className="cra-content-enter h-full overflow-y-auto bg-[var(--bg-canvas)] p-3.5 md:p-6">
          <div className="mx-auto max-w-[1120px] space-y-5">
            {(notice || errorMsg) && (
              <div
                className={`flex items-center justify-between rounded-[var(--radius-md)] px-4 py-2.5 text-[12.5px] font-semibold ${
                  errorMsg
                    ? "bg-[var(--fail-bg)] text-[var(--fail-ink)]"
                    : "bg-[var(--pass-bg)] text-[var(--pass-ink)]"
                }`}
              >
                <span>{errorMsg || notice}</span>
                <button
                  type="button"
                  onClick={() => {
                    setNotice(null);
                    setErrorMsg(null);
                  }}
                  className="cursor-pointer underline"
                >
                  关闭
                </button>
              </div>
            )}

            {/* Tenant Profile Card */}
            {tenant && (
              <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-card)]">
                <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-4">
                  <div>
                    <div className="text-[11.5px] font-semibold text-[var(--ink-muted)]">
                      当前所属租户（租户级强隔离）
                    </div>
                    {editingTenantName ? (
                      <div className="mt-1.5 flex flex-wrap items-center gap-2">
                        <input
                          type="text"
                          value={tenantNameDraft}
                          onChange={(e) => setTenantNameDraft(e.target.value)}
                          className="h-8 w-full rounded border border-[var(--border-strong)] px-2.5 text-[14px] sm:w-[320px]"
                        />
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={submitting}
                          onClick={() => void handleSaveTenantName()}
                        >
                          保存
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => {
                            setEditingTenantName(false);
                            setTenantNameDraft(tenant.name);
                          }}
                        >
                          取消
                        </Button>
                      </div>
                    ) : (
                      <div className="mt-1 flex items-center gap-2.5">
                        <h2 className="text-[18px] font-bold text-[var(--ink-primary)]">
                          {tenant.name}
                        </h2>
                        <span className="font-mono-num rounded bg-[var(--bg-toolbar)] px-2 py-0.5 text-[11.5px] font-semibold text-[var(--ink-secondary)]">
                          {tenant.code}
                        </span>
                        {tenant.can_manage_tenant && (
                          <button
                            type="button"
                            onClick={() => setEditingTenantName(true)}
                            className="cursor-pointer text-[12px] font-semibold text-[var(--brand)] hover:underline"
                          >
                            修改名称
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="font-mono-num text-[12px] text-[var(--ink-muted)]">
                    创建日期：{tenant.created_at.slice(0, 10)}
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {[
                    ["租户成员数", `${tenant.user_count} 人`],
                    ["试验项目数", `${tenant.study_count} 项`],
                    ["参研中心数", `${tenant.site_count} 个`],
                    ["在管受试者案例", `${tenant.case_count} 例`],
                  ].map(([label, val]) => (
                    <div
                      key={label}
                      className="rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-toolbar)]/70 px-4 py-3"
                    >
                      <div className="text-[11.5px] text-[var(--ink-muted)]">{label}</div>
                      <div className="font-mono-num mt-1 text-[18px] font-bold text-[var(--ink-primary)]">
                        {val}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* Multi-Tenant Directory (Tenant Admin Only) */}
            {tenant?.can_manage_tenant && (
              <TenantDirectoryPanel
                tenants={tenantDirectory}
                onReload={loadData}
                onNotice={(msg) => {
                  setErrorMsg(null);
                  setNotice(msg);
                }}
                onError={(msg) => {
                  setNotice(null);
                  setErrorMsg(msg);
                }}
              />
            )}

            {/* Create User Inline Panel */}
            {createOpen && (
              <section className="rounded-[var(--radius-lg)] border border-[var(--brand)]/35 bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-card)]">
                <div className="flex items-center justify-between">
                  <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">
                    新增租户成员账号
                  </h3>
                  <button
                    type="button"
                    onClick={() => setCreateOpen(false)}
                    className="cursor-pointer text-[12px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                  >
                    取消
                  </button>
                </div>
                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <label className="text-[12px]">
                    <span className="text-[var(--ink-secondary)]">成员姓名 *</span>
                    <input
                      type="text"
                      value={newName}
                      onChange={(e) => setNewName(e.target.value)}
                      placeholder="例如：王明"
                      className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
                    />
                  </label>
                  <label className="text-[12px]">
                    <span className="text-[var(--ink-secondary)]">登录邮箱 *</span>
                    <input
                      type="email"
                      value={newEmail}
                      onChange={(e) => setNewEmail(e.target.value)}
                      placeholder="例如：wangming@huadong-ped.org"
                      className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
                    />
                  </label>
                  <label className="text-[12px]">
                    <span className="text-[var(--ink-secondary)]">初始密码（≥ 8 位）*</span>
                    <input
                      type="password"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="请输入初始登录密码"
                      className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
                    />
                  </label>
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px] text-[var(--ink-primary)]">
                    <input
                      type="checkbox"
                      checked={newIsAdmin}
                      onChange={(e) => setNewIsAdmin(e.target.checked)}
                    />
                    <span>授予租户管理员身份（可创建项目、管理账号与分配授权）</span>
                  </label>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={submitting}
                    onClick={() => void handleCreateUser()}
                  >
                    {submitting ? "创建中…" : "确认创建成员"}
                  </Button>
                </div>
              </section>
            )}

            {/* Reset Password Inline Panel */}
            {resetTarget && (
              <section className="rounded-[var(--radius-lg)] border border-[var(--warn-border)] bg-[var(--warn-bg)] p-4 text-[12.5px]">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="font-semibold text-[var(--warn-ink)]">
                    重置密码：{resetTarget.full_name}（{resetTarget.email}）
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="password"
                      value={resetPassword}
                      onChange={(e) => setResetPassword(e.target.value)}
                      placeholder="输入新密码（≥ 8 位）"
                      className="h-8 w-full rounded border border-[var(--border-strong)] bg-white px-2.5 text-[12px] sm:w-[200px]"
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={submitting}
                      onClick={() => void handleResetPassword()}
                    >
                      确认重置
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setResetTarget(null);
                        setResetPassword("");
                      }}
                    >
                      取消
                    </Button>
                  </div>
                </div>
              </section>
            )}

            {/* Tenant Member Table */}
            <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] shadow-[var(--shadow-card)]">
              <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
                <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">
                  租户成员目录（{users.length}）
                </h3>
                <span className="text-[11.5px] text-[var(--ink-muted)]">
                  项目/中心级角色（PM/CRA/CRC/Auditor）及原件查看权限请在「项目管理」中按试验分配
                </span>
              </div>

              {!canListUsers ? (
                <div className="p-8 text-center text-[13px] text-[var(--ink-muted)]">
                  当前角色无成员目录管理权限，如需新增成员或调整授权请联系租户管理员。
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-left text-[12.5px]">
                    <thead>
                      <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
                        <th className="px-4 py-2.5 font-semibold">姓名</th>
                        <th className="px-4 py-2.5 font-semibold">登录邮箱</th>
                        <th className="px-4 py-2.5 font-semibold">租户身份</th>
                        <th className="px-4 py-2.5 font-semibold">项目授权数</th>
                        <th className="px-4 py-2.5 font-semibold">账号状态</th>
                        <th className="px-4 py-2.5 text-right font-semibold">管理操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {users.map((u) => {
                        const isSelf = u.id === currentUserId;
                        const isLocked =
                          u.locked_until !== null && new Date(u.locked_until) > new Date();
                        return (
                          <tr key={u.id} className="hover:bg-[var(--bg-toolbar)]/40">
                            <td className="px-4 py-2.5 font-semibold text-[var(--ink-primary)]">
                              {u.full_name}
                              {isSelf && (
                                <span className="ml-1.5 rounded bg-[var(--brand-soft)] px-1.5 py-0.5 text-[10.5px] text-[var(--brand)]">
                                  当前登录
                                </span>
                              )}
                            </td>
                            <td className="font-mono-num px-4 py-2.5 text-[var(--ink-secondary)]">
                              {u.email}
                            </td>
                            <td className="px-4 py-2.5">
                              {u.is_tenant_admin ? (
                                <span className="rounded bg-[var(--brand-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
                                  租户管理员
                                </span>
                              ) : (
                                <span className="rounded bg-[var(--bg-toolbar)] px-2 py-0.5 text-[11px] text-[var(--ink-secondary)]">
                                  租户成员
                                </span>
                              )}
                            </td>
                            <td className="font-mono-num px-4 py-2.5 text-[var(--ink-secondary)]">
                              {u.membership_count} 项
                            </td>
                            <td className="px-4 py-2.5">
                              {!u.is_active ? (
                                <span className="rounded bg-[var(--fail-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--fail-ink)]">
                                  已停用
                                </span>
                              ) : isLocked ? (
                                <span className="rounded bg-[var(--warn-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--warn-ink)]">
                                  已锁定
                                </span>
                              ) : (
                                <span className="rounded bg-[var(--pass-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--pass-ink)]">
                                  正常
                                </span>
                              )}
                            </td>
                            <td className="space-x-2.5 px-4 py-2.5 text-right text-[12px]">
                              {tenant?.can_manage_tenant && (
                                <>
                                  {!isSelf && (
                                    <button
                                      type="button"
                                      onClick={() => void handleToggleAdmin(u)}
                                      className="cursor-pointer font-medium text-[var(--brand)] hover:underline"
                                    >
                                      {u.is_tenant_admin ? "撤销管理员" : "设为管理员"}
                                    </button>
                                  )}
                                  {isLocked && (
                                    <button
                                      type="button"
                                      onClick={() => void handleUnlock(u)}
                                      className="cursor-pointer font-medium text-[var(--warn-ink)] hover:underline"
                                    >
                                      解锁
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => setResetTarget(u)}
                                    className="cursor-pointer font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] hover:underline"
                                  >
                                    重置密码
                                  </button>
                                  {!isSelf && (
                                    <button
                                      type="button"
                                      onClick={() => void handleToggleActive(u)}
                                      className={`cursor-pointer font-medium hover:underline ${
                                        u.is_active
                                          ? "text-[var(--fail-ink)]"
                                          : "text-[var(--pass-ink)]"
                                      }`}
                                    >
                                      {u.is_active ? "停用" : "启用"}
                                    </button>
                                  )}
                                </>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </AppShell>
  );
}
