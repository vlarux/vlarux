#!/usr/bin/env node
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const distDir = path.join(root, "dist");
const template = await readFile(path.join(distDir, "index.html"), "utf8");
const ssrMod = await import(pathToFileURL(path.join(root, "dist-ssr/entry-server.js")).href);

const ROUTES = [
  "/",
  "/en",
  "/zh",
  "/demo",
  "/en/demo",
  "/zh/demo",
  "/standard",
  "/en/standard",
  "/zh/standard",
  "/brand",
  "/en/brand",
  "/zh/brand",
];

for (const route of ROUTES) {
  const { html, title, lang } = ssrMod.render(route);
  if (/opacity\s*:\s*0\b/i.test(html)) {
    console.error(`G7 fail on ${route}: found opacity:0 hiding initial SSR content`);
    process.exit(1);
  }

  let pageHtml = template
    .replace('<html lang="en">', `<html lang="${lang}">`)
    .replace(/<title>.*?<\/title>/, `<title>${title}</title>`)
    .replace('<div id="root"><!--app-html--></div>', `<div id="root" data-ssr-route="${route}">${html}</div>`);

  const stripped = pageHtml
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/<style[\s\S]*?<\/style>/gi, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

  if (stripped.length < 300) {
    console.error(`G7 fail on ${route}: no-JS readable content too short (${stripped.length} chars)`);
    process.exit(1);
  }

  const targetFile =
    route === "/"
      ? path.join(distDir, "index.html")
      : path.join(distDir, route.replace(/^\//, ""), "index.html");
  await mkdir(path.dirname(targetFile), { recursive: true });
  await writeFile(targetFile, pageHtml, "utf8");
  console.log(`prerender ${route.padEnd(14)} -> no-JS chars=${stripped.length}, sections=${(pageHtml.match(/<section/g) || []).length}`);
}
