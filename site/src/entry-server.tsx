import React from "react";
import { renderToString } from "react-dom/server";
import { App, resolveRoute } from "./App";

export function render(url: string): { html: string; title: string; lang: string } {
  const route = resolveRoute(url);
  const html = renderToString(
    <React.StrictMode>
      <App initialPath={url} />
    </React.StrictMode>,
  );
  return {
    html,
    title: route.title,
    lang: route.locale === "zh" ? "zh-CN" : "en",
  };
}
