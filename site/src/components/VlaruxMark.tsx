import React from "react";
import { tokens } from "../tokens";

export interface VlaruxMarkProps {
  size?: number;
  ink?: string;
  accent?: string;
  showGrid?: boolean;
  className?: string;
}

/**
 * VLARUX V-Split Vernier Monogram
 * 64x64 architectural grid. Right lower leg physically shears along an 18-deg plane,
 * representing Run A vs Run B trajectory bifurcation pinned at frame f37.
 */
export const VlaruxMark: React.FC<VlaruxMarkProps> = ({
  size = 24,
  ink = tokens.color.bone,
  accent = tokens.color.kleinAccent,
  showGrid = false,
  className,
}) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 64 64"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    className={className}
    aria-hidden="true"
  >
    {showGrid && (
      <g stroke="currentColor" strokeOpacity="0.22" strokeWidth="0.75">
        <rect x="4" y="4" width="56" height="56" />
        <line x1="32" y1="4" x2="32" y2="60" strokeDasharray="2 3" />
        <line x1="4" y1="32" x2="60" y2="32" strokeDasharray="2 3" />
        <line x1="20" y1="4" x2="44" y2="60" strokeDasharray="1 3" />
        <circle cx="32" cy="32" r="22" strokeDasharray="2 3" />
      </g>
    )}
    <polygon points="8,10 21,10 34,54 23,54" fill={ink} />
    <polygon points="43,10 56,10 46,35 35,35" fill={ink} />
    <polygon points="40,35 51,35 41,58 31,58" fill={accent} />
    <rect x="29" y="31" width="6" height="2" fill={accent} />
  </svg>
);

export const VlaruxLockup: React.FC<{
  size?: number;
  ink?: string;
  accent?: string;
  className?: string;
}> = ({ size = 20, ink = tokens.color.bone, accent = tokens.color.kleinAccent, className }) => (
  <span className={className ? `vx-lockup ${className}` : "vx-lockup"} style={{ color: ink }}>
    <VlaruxMark size={size} ink={ink} accent={accent} />
    <span className="vx-lockup-word">VLARUX</span>
  </span>
);

export function buildVlaruxSvgMarkup(variant: "dark" | "light" | "klein"): string {
  const bg =
    variant === "dark"
      ? tokens.color.void
      : variant === "light"
        ? tokens.color.alabaster
        : tokens.color.kleinDeep;
  const ink = variant === "light" ? tokens.color.inkDark : tokens.color.bone;
  const accent = variant === "light" ? tokens.color.klein : tokens.color.kleinAccent;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <rect width="64" height="64" rx="10" fill="${bg}" />
  <polygon points="8,10 21,10 34,54 23,54" fill="${ink}" />
  <polygon points="43,10 56,10 46,35 35,35" fill="${ink}" />
  <polygon points="40,35 51,35 41,58 31,58" fill="${accent}" />
  <rect x="29" y="31" width="6" height="2" fill="${accent}" />
</svg>`;
}
