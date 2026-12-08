import type { ButtonHTMLAttributes } from "react";

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
type ButtonSize = "sm" | "md";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-[var(--brand)] border-[var(--brand)] text-white hover:bg-[var(--brand-hover)] disabled:bg-slate-200 disabled:border-slate-300 disabled:text-slate-500 disabled:opacity-100",
  secondary:
    "bg-[var(--bg-surface)] border-[var(--border-strong)] text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)] disabled:bg-slate-100 disabled:text-slate-400",
  ghost:
    "bg-transparent border-transparent text-[var(--ink-secondary)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]",
  danger:
    "bg-[var(--fail-ink)] border-[var(--fail-ink)] text-white hover:opacity-90",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-8 px-3 text-[12px]",
  md: "h-[34px] px-3.5 text-[12px]",
};

export function Button({
  variant = "secondary",
  size = "sm",
  className = "",
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-[var(--radius-md)] border font-semibold transition-colors duration-[var(--dur-fast)] cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...rest}
    />
  );
}
