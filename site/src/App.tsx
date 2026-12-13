import React, { useCallback, useEffect, useState } from "react";
import { DockNav, type PageKind } from "./components/DockNav";
import { PortalModal } from "./components/PortalModal";
import { useSmoothScroll } from "./hooks/useSmoothScroll";
import { en, type Dict } from "./i18n/en";
import { zh } from "./i18n/zh";
import { DemoPage } from "./pages/DemoPage";
import { HomePage } from "./pages/HomePage";
import { StandardPage } from "./pages/StandardPage";
import "./styles/tokens.css";
import "./styles/site.css";

export interface RouteMeta {
  locale: "en" | "zh";
  page: PageKind;
  title: string;
}

export function resolveRoute(pathname: string): RouteMeta {
  const clean = pathname.replace(/\/+$/, "") || "/";
  const isZh = clean === "/zh" || clean.startsWith("/zh/");
  const dict = isZh ? zh : en;

  if (clean === "/demo" || clean === "/en/demo" || clean === "/zh/demo") {
    return { locale: isZh ? "zh" : "en", page: "demo", title: dict.meta.demoTitle };
  }
  if (clean === "/standard" || clean === "/en/standard" || clean === "/zh/standard") {
    return { locale: isZh ? "zh" : "en", page: "standard", title: dict.meta.standardTitle };
  }
  return { locale: isZh ? "zh" : "en", page: "home", title: dict.meta.homeTitle };
}

interface AppProps {
  initialPath?: string;
}

export const App: React.FC<AppProps> = ({ initialPath = "/" }) => {
  const [pathname, setPathname] = useState<string>(() =>
    typeof window !== "undefined" ? window.location.pathname : initialPath,
  );
  const [cliOpen, setCliOpen] = useState(false);
  const [homeOnLight, setHomeOnLight] = useState(false);
  const [onPhotoBand, setOnPhotoBand] = useState(false);

  const route = resolveRoute(pathname);
  const dict: Dict = route.locale === "zh" ? zh : en;
  const onLightHeader = route.page !== "home" || homeOnLight;
  useSmoothScroll(pathname);

  useEffect(() => {
    const onPop = () => setPathname(window.location.pathname);
    const onScroll = () => setOnPhotoBand(window.scrollY > (window.innerHeight || 800) * 0.45);
    onScroll();
    window.addEventListener("popstate", onPop);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("scroll", onScroll);
    };
  }, []);

  useEffect(() => {
    document.title = route.title;
    document.documentElement.lang = route.locale === "zh" ? "zh-CN" : "en";
  }, [route.title, route.locale]);

  const navigate = useCallback((to: string) => {
    if (typeof window === "undefined") return;
    window.history.pushState({}, "", to);
    setPathname(to);
    window.scrollTo({ top: 0, behavior: "auto" });
  }, []);

  return (
    <>
      <DockNav
        dict={dict}
        page={route.page}
        onLightHeader={onLightHeader}
        onPhotoBand={route.page === "home" && onPhotoBand}
        onNavigate={navigate}
      />

      {route.page === "home" && (
        <HomePage
          dict={dict}
          onLightChange={setHomeOnLight}
          onOpenCli={() => setCliOpen(true)}
          onNavigate={navigate}
        />
      )}
      {route.page === "demo" && <DemoPage dict={dict} />}
      {route.page === "standard" && <StandardPage dict={dict} onOpenCli={() => setCliOpen(true)} />}

      <PortalModal open={cliOpen} onClose={() => setCliOpen(false)} copy={dict.modal} />
    </>
  );
};
