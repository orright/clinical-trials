import type { CSSProperties, ReactNode } from "react";

export type SkeletonTone = "default" | "subtle" | "brand";
export type SkeletonRadius = "sm" | "md" | "lg" | "full";

const TONE_CLASS: Record<SkeletonTone, string> = {
  default: "",
  subtle: "cra-skeleton-subtle",
  brand: "cra-skeleton-brand",
};

const RADIUS_CLASS: Record<SkeletonRadius, string> = {
  sm: "rounded-[var(--radius-sm)]",
  md: "rounded-[var(--radius-md)]",
  lg: "rounded-[var(--radius-lg)]",
  full: "rounded-full",
};

interface SkeletonProps {
  className?: string;
  tone?: SkeletonTone;
  radius?: SkeletonRadius;
  style?: CSSProperties;
}

/**
 * Atomic shimmer placeholder aligned with CRA-ssistant clinical surface tokens.
 * GPU-composited sweep only; automatically degrades to static surface under prefers-reduced-motion.
 */
export function Skeleton({
  className = "",
  tone = "default",
  radius = "sm",
  style,
}: SkeletonProps) {
  return (
    <span
      aria-hidden="true"
      style={style}
      className={`cra-skeleton block ${TONE_CLASS[tone]} ${RADIUS_CLASS[radius]} ${className}`}
    />
  );
}

interface SkeletonTextProps {
  widths?: string[];
  lineHeightClass?: string;
  gapClass?: string;
  tone?: SkeletonTone;
  className?: string;
}

export function SkeletonText({
  widths = ["100%", "86%", "64%"],
  lineHeightClass = "h-3",
  gapClass = "space-y-2",
  tone = "subtle",
  className = "",
}: SkeletonTextProps) {
  return (
    <div aria-hidden="true" className={`${gapClass} ${className}`}>
      {widths.map((w, idx) => (
        <Skeleton
          key={idx}
          tone={tone}
          className={lineHeightClass}
          style={{ width: w }}
        />
      ))}
    </div>
  );
}

interface TopProgressBarProps {
  fixed?: boolean;
  className?: string;
}

/**
 * 2px clinical cobalt hairline progress track for route/auth/data transitions.
 */
export function TopProgressBar({ fixed = false, className = "" }: TopProgressBarProps) {
  return (
    <div
      aria-hidden="true"
      className={`${
        fixed ? "fixed inset-x-0 top-0 z-50" : "absolute inset-x-0 top-0 z-40"
      } h-[2px] w-full overflow-hidden bg-[var(--brand-soft)] ${className}`}
    >
      <div className="cra-top-progress-bar h-full w-1/2 rounded-r-full" />
    </div>
  );
}

interface InlineProgressTrackProps {
  className?: string;
}

/**
 * Compact indeterminate progress track for inline parsing/OCR banners.
 */
export function InlineProgressTrack({ className = "" }: InlineProgressTrackProps) {
  return (
    <div
      aria-hidden="true"
      className={`h-1 w-full overflow-hidden rounded-full bg-[var(--brand-soft)] ${className}`}
    >
      <div className="cra-top-progress-bar h-full w-1/2 rounded-full" />
    </div>
  );
}

interface LoadingRegionProps {
  label: string;
  className?: string;
  children: ReactNode;
}

/**
 * Accessible loading landmark: preserves screen-reader status announcement via sr-only
 * while rendering pure visual skeletons for sighted users.
 */
export function LoadingRegion({ label, className = "", children }: LoadingRegionProps) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className={className}>
      <span className="sr-only">{label}</span>
      {children}
    </div>
  );
}

interface ContentRevealProps {
  className?: string;
  children: ReactNode;
}

/**
 * Quiet clinical entrance transition (200ms fade + 4px settle, zero overshoot)
 * when loaded content replaces its skeleton.
 */
export function ContentReveal({ className = "", children }: ContentRevealProps) {
  return <div className={`cra-content-enter ${className}`}>{children}</div>;
}
