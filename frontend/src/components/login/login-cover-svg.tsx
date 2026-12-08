import { useId } from "react";

interface LoginCoverSvgProps {
  className?: string;
}

/**
 * Airy life-sciences pastel atmospheric vector backdrop for the 50/50 split login hero.
 * Uses soft ice-cyan, mist-blue, and frosted lavender gradients with translucent glass orbs.
 */
export function LoginCoverSvg({ className = "h-full w-full" }: LoginCoverSvgProps) {
  const uid = useId().replace(/:/g, "");
  const id = (name: string) => `${uid}-${name}`;

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 1000 1080"
      fill="none"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
      className={className}
    >
      <defs>
        {/* Main luminous diagonal pastel life-sciences wash */}
        <linearGradient id={id("base")} x1="0" y1="0" x2="1000" y2="1080" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#DCE8FA" />
          <stop offset="46%" stopColor="#E1EAF9" />
          <stop offset="100%" stopColor="#E6E5FA" />
        </linearGradient>

        {/* Top-right soft aqua/cyan atmospheric bloom */}
        <radialGradient
          id={id("aqua-glow")}
          cx="0"
          cy="0"
          r="1"
          gradientUnits="userSpaceOnUse"
          gradientTransform="translate(860 120) rotate(135) scale(760 660)"
        >
          <stop offset="0%" stopColor="#9CE2F2" stopOpacity="0.82" />
          <stop offset="48%" stopColor="#BCEBF6" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#DCE8FA" stopOpacity="0" />
        </radialGradient>

        {/* Lower-center soft periwinkle/lavender bloom */}
        <radialGradient
          id={id("lavender-glow")}
          cx="0"
          cy="0"
          r="1"
          gradientUnits="userSpaceOnUse"
          gradientTransform="translate(360 880) rotate(-20) scale(640 520)"
        >
          <stop offset="0%" stopColor="#C7D2FE" stopOpacity="0.62" />
          <stop offset="55%" stopColor="#DDD6FE" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#E6E5FA" stopOpacity="0" />
        </radialGradient>

        {/* Lower-right pale frosted blue highlight */}
        <radialGradient
          id={id("ice-glow")}
          cx="0"
          cy="0"
          r="1"
          gradientUnits="userSpaceOnUse"
          gradientTransform="translate(900 940) scale(480)"
        >
          <stop offset="0%" stopColor="#BFDBFE" stopOpacity="0.52" />
          <stop offset="100%" stopColor="#E6E5FA" stopOpacity="0" />
        </radialGradient>

        {/* Translucent frosted floating glass sphere gradients */}
        <radialGradient id={id("orb-lg")} cx="35%" cy="30%" r="70%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.65" />
          <stop offset="58%" stopColor="#FFFFFF" stopOpacity="0.2" />
          <stop offset="100%" stopColor="#BAE6FD" stopOpacity="0.06" />
        </radialGradient>
        <radialGradient id={id("orb-sm")} cx="32%" cy="28%" r="72%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.72" />
          <stop offset="65%" stopColor="#E0F2FE" stopOpacity="0.22" />
          <stop offset="100%" stopColor="#C7D2FE" stopOpacity="0.05" />
        </radialGradient>

        <filter id={id("soft-blur")} x="-25%" y="-25%" width="150%" height="150%">
          <feGaussianBlur stdDeviation="24" />
        </filter>
        <filter id={id("micro-blur")} x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="3" />
        </filter>
      </defs>

      {/* Atmospheric gradient backdrop */}
      <rect width="1000" height="1080" fill={`url(#${id("base")})`} />
      <rect width="1000" height="1080" fill={`url(#${id("aqua-glow")})`} />
      <rect width="1000" height="1080" fill={`url(#${id("lavender-glow")})`} />
      <rect width="1000" height="1080" fill={`url(#${id("ice-glow")})`} />

      {/* Large soft translucent glass spheres matching reference bokeh depth */}
      <circle cx="315" cy="395" r="185" fill={`url(#${id("orb-lg")})`} filter={`url(#${id("micro-blur")})`} />
      <circle cx="315" cy="395" r="185" stroke="#FFFFFF" strokeOpacity="0.35" strokeWidth="1.2" />

      <circle cx="628" cy="456" r="24" fill={`url(#${id("orb-sm")})`} />
      <circle cx="628" cy="456" r="24" stroke="#FFFFFF" strokeOpacity="0.55" strokeWidth="1" />

      <circle cx="810" cy="740" r="215" fill={`url(#${id("orb-lg")})`} opacity="0.65" filter={`url(#${id("soft-blur")})`} />
      <circle cx="148" cy="835" r="120" fill={`url(#${id("orb-sm")})`} opacity="0.55" filter={`url(#${id("soft-blur")})`} />

      {/* Ultra-delicate precision molecular / clinical rings */}
      <circle cx="720" cy="240" r="148" stroke="#FFFFFF" strokeOpacity="0.3" strokeWidth="1" />
      <circle cx="720" cy="240" r="228" stroke="#FFFFFF" strokeOpacity="0.18" strokeWidth="1" strokeDasharray="4 10" />
    </svg>
  );
}
