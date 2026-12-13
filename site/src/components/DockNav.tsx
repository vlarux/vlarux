import React, { useEffect, useState } from "react";
import type { Dict } from "../i18n/en";
import { tokens } from "../tokens";
import { VlaruxLockup, VlaruxMark } from "./VlaruxMark";

export type PageKind = "home" | "demo" | "standard" | "brand";

interface DockNavProps {
  dict: Dict;
  page: PageKind;
  onNavigate: (to: string) => void;
  onOpenCli: () => void;
}

export const DockNav: React.FC<DockNavProps> = ({ dict, page, onNavigate, onOpenCli }) => {
  const [scrollDeg, setScrollDeg] = useState(0);
  const [copied, setCopied] = useState(false);

  const prefix = dict.locale === "zh" ? "/zh" : "/en";
  const pageSuffix = page === "home" ? "" : `/${page}`;
  const langHref = `${dict.nav.langTarget}${pageSuffix}`;

  useEffect(() => {
    const onScroll = () => {
      const max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const deg = Math.round(Math.min(1, Math.max(0, window.scrollY / max)) * 90);
      setScrollDeg(deg);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [page]);

  const handleLink = (e: React.MouseEvent<HTMLAnchorElement>, to: string) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    onNavigate(to);
  };

  const handleQuickCopy = async () => {
    try {
      await navigator.clipboard.writeText(dict.nav.cliLabel);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      onOpenCli();
    }
  };

  const links: Array<{ id: PageKind; label: string; to: string }> = [
    { id: "home", label: dict.nav.home, to: prefix },
    { id: "demo", label: dict.nav.archive, to: `${prefix}/demo` },
    { id: "standard", label: dict.nav.standard, to: `${prefix}/standard` },
    { id: "brand", label: dict.nav.brand, to: `${prefix}/brand` },
  ];

  return (
    <>
      {/* Desktop Fixed 56px Midnight Klein Architectural Caliper Rail */}
      <aside className="vx-rail" aria-label="Primary architectural rail">
        <a
          href={prefix}
          className="vx-rail-mark"
          onClick={(e) => handleLink(e, prefix)}
          aria-label="VLARUX home"
        >
          <VlaruxMark size={24} ink={tokens.color.bone} accent={tokens.color.kleinAccent} />
        </a>

        <nav className="vx-rail-links" aria-label="Primary navigation">
          {links.map((item) => (
            <a
              key={item.id}
              href={item.to}
              className={page === item.id ? "active" : undefined}
              onClick={(e) => handleLink(e, item.to)}
            >
              {item.label}
            </a>
          ))}
          <a href={langHref} className="vx-rail-lang" onClick={(e) => handleLink(e, langHref)}>
            {dict.nav.langToggle}
          </a>
        </nav>

        <span className="vx-rail-deg" aria-label="Scroll caliper angle">
          {String(scrollDeg).padStart(2, "0")}°
        </span>
      </aside>

      {/* Top Architectural Bar (Desktop slim chrome + Mobile compact header) */}
      <header className="vx-topbar">
        <a
          href={prefix}
          className="vx-topbar-brand"
          onClick={(e) => handleLink(e, prefix)}
          aria-label="VLARUX"
        >
          <VlaruxLockup size={19} ink={tokens.color.bone} accent={tokens.color.kleinAccent} />
        </a>

        <nav className="vx-mobile-nav" aria-label="Mobile navigation">
          {links.map((item) => (
            <a
              key={item.id}
              href={item.to}
              className={page === item.id ? "active" : undefined}
              onClick={(e) => handleLink(e, item.to)}
            >
              {item.label}
            </a>
          ))}
          <a href={langHref} onClick={(e) => handleLink(e, langHref)}>
            {dict.nav.langToggle}
          </a>
        </nav>

        <div className="vx-topbar-actions">
          <button type="button" className="vx-top-cmd" onClick={handleQuickCopy}>
            <span>$ {dict.nav.cliLabel}</span>
            <span className="vx-cmd-tag">{copied ? dict.nav.copied : dict.nav.copy}</span>
          </button>
          <button type="button" className="vx-top-btn" onClick={onOpenCli}>
            CLI ↗
          </button>
        </div>
      </header>
    </>
  );
};
