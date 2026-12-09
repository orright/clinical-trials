"use client";

import { useId } from "react";

interface BrandIconProps {
  size?: number;
  className?: string;
}

/**
 * CRA-ssistant Brand Icon:
 * Precision Clinical "C" Verification Ring interlocked with an emerald-cyan
 * eligibility checkmark over a deep clinical-cobalt squircle.
 */
export function BrandIcon({ size = 36, className = "" }: BrandIconProps) {
  const uid = useId().replace(/:/g, "");
  const bgId = `cra-bg-${uid}`;
  const checkId = `cra-chk-${uid}`;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={`shrink-0 ${className}`}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={bgId} x1="4" y1="3" x2="44" y2="45" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1E3A8A" />
          <stop offset="48%" stopColor="#1D4ED8" />
          <stop offset="100%" stopColor="#4F46E5" />
        </linearGradient>
        <linearGradient id={checkId} x1="18" y1="24" x2="38" y2="14" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#34D399" />
          <stop offset="100%" stopColor="#67E8F9" />
        </linearGradient>
      </defs>

      {/* Deep Clinical Cobalt Squircle */}
      <rect x="2" y="2" width="44" height="44" rx="12" fill={`url(#${bgId})`} />
      {/* Subtle Specular Inner Rim */}
      <rect
        x="2.75"
        y="2.75"
        width="42.5"
        height="42.5"
        rx="11.25"
        stroke="white"
        strokeOpacity="0.22"
        strokeWidth="1.2"
      />

      {/* Subtle Clinical Cross Depth Watermark */}
      <path
        d="M24 11V37M11 24H37"
        stroke="white"
        strokeOpacity="0.1"
        strokeWidth="4.5"
        strokeLinecap="round"
      />

      {/* Open "C" Clinical Compliance Ring */}
      <path
        d="M32.4 15.2A12.2 12.2 0 1 0 32.4 32.8"
        stroke="white"
        strokeWidth="3.8"
        strokeLinecap="round"
      />

      {/* Interlocking Eligibility Verification Checkmark */}
      <path
        d="M19.5 24.4L23.5 28.4L36.2 15.6"
        stroke={`url(#${checkId})`}
        strokeWidth="3.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

interface BrandLogoProps {
  variant?: "lockup" | "hero" | "compact";
  lang?: "zh" | "en";
  className?: string;
}

export function BrandLogo({
  variant = "lockup",
  lang = "zh",
  className = "",
}: BrandLogoProps) {
  if (variant === "compact") {
    return (
      <div className={`inline-flex items-center gap-2 ${className}`}>
        <BrandIcon size={28} />
        <span className="text-[15px] font-bold tracking-[-0.02em] text-[var(--ink-primary)]">
          CRA<span className="text-[var(--brand)]">-ssistant</span>
        </span>
      </div>
    );
  }

  if (variant === "hero") {
    return (
      <div className={`inline-flex items-center gap-3 ${className}`}>
        <BrandIcon size={38} className="shadow-[0_6px_18px_-4px_rgba(29,78,216,0.45)] rounded-[10px]" />
        <div className="flex items-center gap-2.5">
          <span className="text-[21px] font-bold tracking-[-0.025em] text-[#1E3A8A]">
            CRA<span className="text-[#2563EB]">-ssistant</span>
          </span>
          <span className="rounded-full border border-[#2563EB]/20 bg-white/75 px-2.5 py-0.5 text-[11.5px] font-semibold text-[#2A4B9B] backdrop-blur-xs">
            {lang === "zh" ? "临床研究" : "Clinical"}
          </span>
        </div>
      </div>
    );
  }

  return (
    <div className={`flex items-center justify-center gap-3.5 ${className}`}>
      <BrandIcon
        size={46}
        className="rounded-[12px] shadow-[0_8px_22px_-6px_rgba(29,78,216,0.45)]"
      />
      <div className="flex flex-col text-left">
        <span className="text-[26px] leading-none font-bold tracking-[-0.03em] text-[var(--ink-primary)]">
          CRA<span className="text-[var(--brand)]">-ssistant</span>
        </span>
        <span className="mt-1.5 text-[11.5px] font-medium tracking-[0.06em] text-[var(--ink-muted)]">
          {lang === "zh" ? "临床入组智能审核平台" : "CLINICAL SCREENING ENGINE"}
        </span>
      </div>
    </div>
  );
}
