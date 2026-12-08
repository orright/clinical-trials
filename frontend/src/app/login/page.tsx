"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";

import { LoginCoverSvg } from "@/components/login/login-cover-svg";
import { ApiError, loginApi } from "@/lib/api-client";

type LoginTab = "email" | "quick";

const SHOW_DEMO_ROLES = process.env.NODE_ENV === "development";

const DEV_ACCOUNTS = [
  { label: "项目管理员 · 沈默", email: "admin@huadong-ped.org", scope: "全项目 / 全部中心" },
  { label: "Site 02 CRA · 林清", email: "linqing.cra@huadong-ped.org", scope: "Site 02 复核" },
  { label: "Site 02 CRC · 陈宁", email: "chenning.crc@huadong-ped.org", scope: "Site 02 原件可见" },
  { label: "独立审计员 · 顾衡", email: "auditor@huadong-ped.org", scope: "只读 / 禁看原件" },
];

function LoginPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rawNext = searchParams.get("next") ?? "/cases";
  const safeNext = rawNext.startsWith("/") && !rawNext.startsWith("//") ? rawNext : "/cases";

  const [tab, setTab] = useState<LoginTab>("email");
  const [lang, setLang] = useState<"zh" | "en">("zh");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [helperMsg, setHelperMsg] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setErrorMsg(null);
    setHelperMsg(null);
    setSubmitting(true);
    try {
      await loginApi(email, password);
      router.replace(safeNext);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg("无法连接认证服务，请确认后端 API 已启动后重试");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid min-h-[100dvh] w-full grid-cols-1 bg-[var(--bg-surface)] text-[var(--ink-primary)] lg:grid-cols-[52%_48%]">
      {/* Left Half: Airy Life-Sciences Pastel Hero Cover (TrialOS-inspired) */}
      <section className="relative hidden min-h-[100dvh] overflow-hidden lg:flex lg:flex-col lg:justify-center">
        <LoginCoverSvg className="pointer-events-none absolute inset-0 h-full w-full select-none" />

        <div className="relative z-10 max-w-[600px] px-14 pb-16 xl:px-20">
          <div className="text-[22px] font-semibold tracking-tight text-[#2A4B9B]">
            {lang === "zh" ? "CRA-ssistant 临床研究" : "CRA-ssistant Clinical"}
          </div>
          <h1 className="mt-2 bg-gradient-to-r from-[#2D4EA6] via-[#4C5BD4] to-[#6B5CE7] bg-clip-text text-[26px] leading-[1.35] font-bold tracking-tight text-transparent xl:text-[30px]">
            {lang === "zh"
              ? "临床试验入组智能审核平台"
              : "Clinical Trial Screening Platform"}
          </h1>
          <p className="mt-8 text-[14.5px] leading-[1.9] font-normal text-[#465A76]">
            {lang === "zh" ? (
              <>
                夯实临床试验受试者筛选数智化基础设施，
                <br />
                以页级原文溯源与确定性规则助力多中心高效合规入组
              </>
            ) : (
              <>
                Precision source-traceable eligibility verification across trial sites,
                <br />
                built for GCP-compliant multi-center clinical screening collaboration.
              </>
            )}
          </p>
        </div>
      </section>

      {/* Right Half: Pure White Minimal Split Auth Column */}
      <section className="safe-pb relative flex min-h-[100dvh] flex-col justify-between bg-[var(--bg-surface)] px-5 py-6 sm:px-14 sm:py-7">
        {/* Top-Right Language Switcher */}
        <div className="flex items-center justify-between lg:justify-end">
          <div className="flex items-center gap-2 lg:hidden">
            <span className="flex h-7 w-7 items-center justify-center rounded-[var(--radius-md)] bg-[var(--brand)] text-[12px] font-bold text-white">
              CR
            </span>
            <span className="text-[15px] font-bold text-[var(--ink-primary)]">CRA-ssistant</span>
          </div>

          <div className="flex items-center gap-1.5 text-[12px] text-[var(--ink-muted)]">
            <button
              type="button"
              onClick={() => setLang("zh")}
              className={`cursor-pointer transition-colors ${
                lang === "zh" ? "font-semibold text-[var(--ink-primary)]" : "hover:text-[var(--ink-primary)]"
              }`}
            >
              简体
            </button>
            <span>/</span>
            <button
              type="button"
              onClick={() => setLang("en")}
              className={`cursor-pointer transition-colors ${
                lang === "en" ? "font-semibold text-[var(--ink-primary)]" : "hover:text-[var(--ink-primary)]"
              }`}
            >
              EN
            </button>
          </div>
        </div>

        {/* Centered Brand Wordmark & Clean Underline Auth Form */}
        <div className="mx-auto my-auto w-full max-w-[360px] py-10">
          {/* Dual-Mark Clinical Brand Lockup (TrialOS | Wiz rhythm) */}
          <div className="mb-10 flex items-center justify-center gap-3.5">
            <span className="text-[28px] font-bold tracking-[-0.03em] text-[var(--ink-primary)]">
              CRA<span className="text-[var(--brand)]">-ssistant</span>
            </span>
            <span className="h-6 w-px bg-[var(--border-strong)]" aria-hidden="true" />
            <span className="inline-flex items-center gap-1.5 text-[15px] font-semibold tracking-tight text-[var(--ink-secondary)]">
              <span className="flex h-6 w-6 items-center justify-center rounded-[6px] bg-[var(--brand)] text-[11px] font-bold text-white">
                CR
              </span>
              Screen
            </span>
          </div>

          {/* Minimal Underlined Tab Bar */}
          <div className="flex items-center gap-7 border-b border-[var(--border-subtle)] text-[14px]">
            <button
              type="button"
              onClick={() => {
                setTab("email");
                setHelperMsg(null);
              }}
              className={`relative cursor-pointer pb-2.5 transition-colors ${
                tab === "email"
                  ? "font-semibold text-[var(--ink-primary)]"
                  : "text-[var(--ink-muted)] hover:text-[var(--ink-secondary)]"
              }`}
            >
              {lang === "zh" ? "账号登录" : "Sign In"}
              {tab === "email" && (
                <span className="absolute right-0 bottom-0 left-0 h-[2px] rounded-full bg-[var(--brand)]" />
              )}
            </button>
            {SHOW_DEMO_ROLES && (
              <button
                type="button"
                onClick={() => {
                  setTab("quick");
                  setHelperMsg(null);
                }}
                className={`relative cursor-pointer pb-2.5 transition-colors ${
                  tab === "quick"
                    ? "font-semibold text-[var(--ink-primary)]"
                    : "text-[var(--ink-muted)] hover:text-[var(--ink-secondary)]"
                }`}
              >
                {lang === "zh" ? "测试角色" : "Demo Roles"}
                {tab === "quick" && (
                  <span className="absolute right-0 bottom-0 left-0 h-[2px] rounded-full bg-[var(--brand)]" />
                )}
              </button>
            )}
          </div>

          {SHOW_DEMO_ROLES && tab === "quick" && (
            <div className="mt-5 space-y-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)] p-2.5">
              <div className="px-1 text-[11.5px] text-[var(--ink-muted)]">
                点击一键填充开发环境机构账号（默认密码 CraDev!2026）
              </div>
              {DEV_ACCOUNTS.map((acc) => (
                <button
                  key={acc.email}
                  type="button"
                  onClick={() => {
                    setEmail(acc.email);
                    setTab("email");
                    setErrorMsg(null);
                  }}
                  className="flex w-full cursor-pointer items-center justify-between rounded-[var(--radius-sm)] bg-[var(--bg-surface)] px-2.5 py-2 text-left text-[12px] transition-colors hover:bg-[var(--brand-soft)]"
                >
                  <span className="font-semibold text-[var(--ink-primary)]">{acc.label}</span>
                  <span className="text-[11px] text-[var(--ink-muted)]">{acc.scope}</span>
                </button>
              ))}
            </div>
          )}

          {/* Borderless Bottom-Underline Form */}
          <form onSubmit={handleSubmit} className="mt-7 space-y-6">
            <label className="block">
              <span className="block text-[12px] font-medium text-[var(--ink-muted)]">
                {lang === "zh" ? "账号" : "Institutional Email"}
              </span>
              <input
                type="email"
                required
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@institution.org"
                className="mt-1.5 w-full border-0 border-b border-[var(--border-strong)] bg-transparent pb-2 text-[14px] text-[var(--ink-primary)] outline-none transition-colors placeholder:text-[var(--ink-muted)]/60 focus:border-[var(--brand)]"
              />
            </label>

            <label className="block">
              <span className="block text-[12px] font-medium text-[var(--ink-muted)]">
                {lang === "zh" ? "密码" : "Password"}
              </span>
              <div className="relative mt-1.5 flex items-center">
                <input
                  type={showPassword ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={lang === "zh" ? "请输入登录密码" : "Enter password"}
                  className="w-full border-0 border-b border-[var(--border-strong)] bg-transparent pr-9 pb-2 text-[14px] text-[var(--ink-primary)] outline-none transition-colors placeholder:text-[var(--ink-muted)]/60 focus:border-[var(--brand)]"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "隐藏密码" : "显示密码"}
                  className="absolute right-0 bottom-2 cursor-pointer p-1 text-[var(--ink-muted)] transition-colors hover:text-[var(--ink-primary)]"
                >
                  {showPassword ? (
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                      <circle cx="12" cy="12" r="3" />
                    </svg>
                  ) : (
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" />
                      <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" />
                      <line x1="1" y1="1" x2="23" y2="23" />
                    </svg>
                  )}
                </button>
              </div>
            </label>

            {errorMsg && (
              <div className="rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-3 py-2 text-[12px] font-semibold text-[var(--fail-ink)]">
                {errorMsg}
              </div>
            )}

            {helperMsg && (
              <div className="rounded-[var(--radius-md)] bg-[var(--brand-soft)] px-3 py-2 text-[12px] text-[var(--brand)]">
                {helperMsg}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="mt-2 h-11 w-full cursor-pointer rounded-full bg-[var(--brand)] text-[14px] font-semibold tracking-wider text-white shadow-[0_8px_20px_-6px_rgba(29,78,216,0.48)] transition-all hover:bg-[var(--brand-hover)] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting
                ? lang === "zh"
                  ? "正在校验账号…"
                  : "Signing in…"
                : lang === "zh"
                  ? "登 录"
                  : "Sign In"}
            </button>

            <div className="flex items-center justify-between pt-0.5 text-[12px] text-[var(--ink-muted)]">
              <button
                type="button"
                onClick={() =>
                  setHelperMsg("账号密码重置需由试验项目管理员核验身份后在后台重置。")
                }
                className="cursor-pointer transition-colors hover:text-[var(--brand)]"
              >
                {lang === "zh" ? "忘记密码？" : "Forgot password?"}
              </button>
              <button
                type="button"
                onClick={() =>
                  setHelperMsg("多中心强隔离系统不开放自助注册，请联系申办方或 CRO 项目管理员开通授权。")
                }
                className="cursor-pointer transition-colors hover:text-[var(--brand)]"
              >
                {lang === "zh" ? "申请机构授权" : "Request Access"}
              </button>
            </div>
          </form>
        </div>

        {/* Bottom Minimal Compliance & Region Footer */}
        <footer className="text-center text-[11.5px] text-[var(--ink-muted)]">
          <div>
            {lang === "zh"
              ? "系统仅作临床资料核查辅助，最终入组资格须由主要研究者（PI）确认"
              : "Clinical screening assistant only. Final enrollment eligibility must be confirmed by the PI."}
          </div>
          <div className="mt-2.5 flex flex-wrap items-center justify-center gap-2.5 text-[11px]">
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border)] px-2.5 py-0.5 text-[var(--ink-secondary)]">
              CHINA (中国)
            </span>
            <span className="text-[var(--border-strong)]">|</span>
            <span>© 2026 CRA-ssistant</span>
            <span className="text-[var(--border-strong)]">|</span>
            <span>GCP 四级强隔离与零留存脱敏合规</span>
          </div>
        </footer>
      </section>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-[var(--bg-surface)] text-[13px] text-[var(--ink-muted)]">
          正在加载登录页…
        </div>
      }
    >
      <LoginPageInner />
    </Suspense>
  );
}
