import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ isSsrBuild }) => ({
  plugins: [react(), {
    name: "preview-prerendered-routes",
    configurePreviewServer(server) {
      server.middlewares.use((req, _res, next) => {
        const url = new URL(req.url ?? "/", "http://localhost");
        if (/^\/(?:en|zh)(?:\/(?:demo|standard|brand))?$|^\/(?:demo|standard|brand)$/.test(url.pathname)) {
          req.url = url.pathname + "/index.html" + url.search;
        }
        next();
      });
    }
  }],
  build: isSsrBuild
    ? {
        outDir: "dist-ssr",
        emptyOutDir: true,
        ssr: "src/entry-server.tsx",
      }
    : {
        outDir: "dist",
        emptyOutDir: true,
      },
}));
