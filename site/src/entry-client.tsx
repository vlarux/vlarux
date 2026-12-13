import React from "react";
import { createRoot, hydrateRoot } from "react-dom/client";
import { App, resolveRoute } from "./App";

const rootEl = document.getElementById("root")!;
const app = (
  <React.StrictMode>
    <App />
  </React.StrictMode>
);

const ssrRoute = rootEl.getAttribute("data-ssr-route");
const currentMeta = resolveRoute(window.location.pathname);
const ssrMeta = ssrRoute ? resolveRoute(ssrRoute) : null;
const canHydrate =
  rootEl.hasChildNodes() &&
  ssrMeta !== null &&
  ssrMeta.locale === currentMeta.locale &&
  ssrMeta.page === currentMeta.page;

if (canHydrate) {
  hydrateRoot(rootEl, app);
} else {
  createRoot(rootEl).render(app);
}
