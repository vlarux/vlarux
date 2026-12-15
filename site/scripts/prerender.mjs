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

for(const [name,svg] of Object.entries(ssrMod.identity)) {
  await writeFile(path.join(distDir,name),svg,"utf8")
}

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

  const slug = route.replace(/^\/(en|zh)(?=\/|$)/, "").replace(/^\/$/, "");
  const canonical = "https://vlarux.com/" + (lang.startsWith("zh") ? "zh" : "en") + slug;
  const descriptions = {
    "/demo": ["对比机器人两次端锅的动作，再从 100 条药盒装篮成功记录中找出重抓迹象。","Compare two grasps of a pot and check 100 successful box transfers for possible retries."],
    "/standard": ["下载真机样例，在本地安装 VLARUX，设置相机和跟踪目标，复核结果并安排复测。","Install VLARUX locally. Set up tracking, inspect the evidence and compare retests."],
    "/brand": ["下载 VLARUX 的品牌标志和字标。","Download the VLARUX symbol and wordmark."]
  }
  const description = (descriptions[slug] ?? [
    "VLARUX 在本地对照真机录像和夹爪记录，标出可能抓空、掉落或重抓的时刻。从 74 次测试中看一次发生在 4.40 秒的掉落。",
    "VLARUX screens robot videos and gripper logs locally for misses, drops and retries. See a drop at 4.40 seconds in a batch of 74 real runs."
  ])[lang.startsWith("zh") ? 0 : 1]
  pageHtml = pageHtml.replace(/<meta name="description"[^>]*>/, [
    '<meta name="description" content="'+description+'">',
    '<link rel="canonical" href="'+canonical+'">',
    ...["en","zh"].map(l=>'<link rel="alternate" hreflang="'+l+'" href="https://vlarux.com/'+l+slug+'">'),
    '<meta property="og:title" content="'+title+'">',
    '<meta property="og:image" content="https://vlarux.com/assets/night/night.png">',
    '<meta property="og:url" content="'+canonical+'">'
  ].join("\n    "));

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
