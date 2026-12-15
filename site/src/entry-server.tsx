import React from "react";
import { renderToString } from "react-dom/server";
import { App, resolveRoute } from "./App";
import { svgText, symbol } from "./components/VlaruxMark";
import { tokens } from "./tokens";

export const identity = {
  "mark.svg": svgText("symbol"),
  "wordmark.svg": svgText("lettering"),
  "mark-white.svg": svgText("symbol",tokens.color.white),
  "wordmark-white.svg": svgText("lettering",tokens.color.white),
  "favicon.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-14 -19 128 128"><path fill="'+tokens.color.blue+'" d="M-14 -19h128v128H-14z"/><path fill="white" d="'+symbol+'"/></svg>'
};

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
