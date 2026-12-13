import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ isSsrBuild }) => ({
  plugins: [react()],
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
