"use client";

import Link from "next/link";
import type { ReactNode } from "react";

interface WorkspaceAppCardProps {
  href: string;
  icon: ReactNode;
  title: string;
  subtitle: string;
  description: string;
  scopeTag: string;
  scopeTone?: "neutral" | "warn";
  primary?: boolean;
  ctaLabel: string;
  metrics: ReactNode;
}

export function WorkspaceAppCard({
  href,
  icon,
  title,
  subtitle,
  description,
  scopeTag,
  scopeTone = "neutral",
  primary = false,
  ctaLabel,
  metrics,
}: WorkspaceAppCardProps) {
  return (
    <Link
      href={href}
      className={`group flex flex-col justify-between gap-4 rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 transition-all duration-[var(--dur-fast)] hover:border-[var(--brand)] hover:shadow-[var(--shadow-sheet)] ${
        primary ? "border-l-[3px] border-l-[var(--brand)]" : ""
      }`}
    >
      <div>
        <div className="flex items-start gap-3">
          <div
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-[var(--radius-lg)] border ${
              primary
                ? "border-[var(--brand-soft)] bg-[var(--bg-selected)] text-[var(--brand)]"
                : "border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-secondary)]"
            }`}
          >
            {icon}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[15px] font-bold text-[var(--ink-primary)]">{title}</span>
              <span
                className={`rounded-[var(--radius-sm)] px-2 py-0.5 text-[11px] font-semibold ${
                  scopeTone === "warn"
                    ? "bg-[var(--warn-bg)] text-[var(--warn-ink)]"
                    : "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]"
                }`}
              >
                {scopeTag}
              </span>
            </div>
            <div className="mt-0.5 text-[11.5px] text-[var(--ink-muted)]">{subtitle}</div>
          </div>
        </div>
        <p className="mt-3 text-[13px] leading-relaxed text-[var(--ink-secondary)]">
          {description}
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3 text-[12px]">
        <div className="flex flex-wrap items-center gap-3 text-[var(--ink-secondary)]">
          {metrics}
        </div>
        <span
          className={`inline-flex items-center rounded-[var(--radius-md)] px-3 py-1.5 text-[12px] font-semibold transition-colors ${
            primary
              ? "bg-[var(--brand)] text-white group-hover:bg-[var(--brand-hover)]"
              : "border border-[var(--border-strong)] bg-[var(--bg-toolbar)] text-[var(--ink-primary)] group-hover:border-[var(--brand)] group-hover:text-[var(--brand)]"
          }`}
        >
          {ctaLabel}
        </span>
      </div>
    </Link>
  );
}
