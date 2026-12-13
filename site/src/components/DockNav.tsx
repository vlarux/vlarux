import React from "react";
import { VlaruxMark } from "./VlaruxMark";
import type { Dict } from "../i18n/en";
import { tokens } from "../tokens";

export type PageKind = "home" | "demo" | "standard";

interface DockNavProps {
  dict: Dict;
  page: PageKind;
  onLightHeader: boolean;
  onPhotoBand: boolean;
  onNavigate: (to: string) => void;
}

export const DockNav: React.FC<DockNavProps> = ({ dict, page, onLightHeader, onPhotoBand, onNavigate }) => {
  const prefix = dict.locale === "zh" ? "/zh" : "/en";
  const targetLocalePrefix = dict.nav.langTarget;
  const targetLangHref =
    page === "home"
      ? targetLocalePrefix
      : `${targetLocalePrefix}/${page}`;

  const handleLink = (e: React.MouseEvent<HTMLAnchorElement>, href: string) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    onNavigate(href);
  };

  const brandClass = onLightHeader
    ? "kk-brand on-light"
    : onPhotoBand
      ? "kk-brand on-photo"
      : "kk-brand";

  return (
    <>
      <a
        href={prefix}
        onClick={(e) => handleLink(e, prefix)}
        className={brandClass}
      >
        <VlaruxMark
          size={20}
          stroke={onLightHeader ? tokens.color.klein : tokens.color.gesso}
          accent={tokens.color.gold}
        />
        <span>VLARUX</span>
      </a>

      <nav className="kk-dock" aria-label="Primary navigation">
        <a
          href={prefix}
          onClick={(e) => handleLink(e, prefix)}
          aria-current={page === "home" ? "page" : undefined}
          className={page === "home" ? "active" : undefined}
        >
          {dict.nav.home}
        </a>
        <a
          href={`${prefix}/demo`}
          onClick={(e) => handleLink(e, `${prefix}/demo`)}
          aria-current={page === "demo" ? "page" : undefined}
          className={page === "demo" ? "active" : undefined}
        >
          {dict.nav.archive}
        </a>
        <a
          href={`${prefix}/standard`}
          onClick={(e) => handleLink(e, `${prefix}/standard`)}
          aria-current={page === "standard" ? "page" : undefined}
          className={page === "standard" ? "active" : undefined}
        >
          {dict.nav.standard}
        </a>
        <a
          href={targetLangHref}
          onClick={(e) => handleLink(e, targetLangHref)}
          className="kk-lang-link"
        >
          {dict.nav.langToggle}
        </a>
      </nav>
    </>
  );
};
