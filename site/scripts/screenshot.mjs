#!/usr/bin/env node
// Visual QA: playwright-core driving local Edge across 4 viewports x 2 langs x 3 routes.
import { chromium } from "playwright-core";
import { mkdir, writeFile, access } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const opt = (n, d) => {
  const i = args.indexOf(n);
  return i >= 0 ? args[i + 1] : d;
};
const flag = (n) => args.includes(n);

const EDGE_CANDIDATES = [
  process.env.EDGE_PATH,
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
].filter(Boolean);

let executablePath = null;
for (const c of EDGE_CANDIDATES) {
  try {
    await access(c);
    executablePath = c;
    break;
  } catch {}
}
if (!executablePath) {
  console.error("Edge not found; set EDGE_PATH");
  process.exit(1);
}

const base = opt("--base", "http://localhost:4373").replace(/\/$/, "");
const widths = opt("--widths", "390,768,1280,1536").split(",").map(Number);
const langs = opt("--langs", "en,zh").split(",");
const routes = opt("--routes", "home,demo,standard")
  .split(",")
  .map((r) => (r === "home" || r === "/" ? "/" : "/" + r.replace(/^\/+/, "")));
const motion = flag("--motion");
const outDir = path.resolve(root, opt("--out", "qa/screenshots"));

const browser = await chromium.launch({
  executablePath,
  headless: true,
  args: flag("--gpu")
    ? ["--use-gl=angle", "--use-angle=d3d11", "--enable-unsafe-swiftshader"]
    : ["--disable-gpu"],
});

const results = [];
let failures = 0;

for (const lang of langs) {
  for (const width of widths) {
    const ctx = await browser.newContext({
      viewport: { width, height: 900 },
      deviceScaleFactor: 1,
      reducedMotion: motion ? "no-preference" : "reduce",
      locale: lang === "zh" ? "zh-CN" : "en-US",
    });
    const page = await ctx.newPage();
    const errors = [];
    page.on("console", (m) => {
      if (m.type() === "error") {
        const txt = m.text();
        if (!txt.includes("favicon.ico")) errors.push(txt.slice(0, 300));
      }
    });
    page.on("pageerror", (e) => errors.push("pageerror: " + String(e.message).slice(0, 300)));

    for (const route of routes) {
      errors.length = 0;
      const url = `${base}/${lang}${route === "/" ? "" : route}`;
      const slug = route === "/" ? "home" : route.replace(/^\//, "").replace(/[/:]/g, "_");
      const file = path.join(outDir, lang, String(width), `${slug}.png`);
      await mkdir(path.dirname(file), { recursive: true });

      let status = "ok";
      let overflow = false;
      let title = "";
      try {
        const res = await page.goto(url, { waitUntil: "networkidle", timeout: 45000 });
        if (!res || res.status() >= 400) status = `http ${res?.status()}`;
        await page.evaluate(() => document.fonts.ready);
        await page.waitForTimeout(motion ? 2200 : 450);

        await page.evaluate(async () => {
          const total = document.documentElement.scrollHeight;
          for (let y = 0; y < total; y += Math.round(window.innerHeight * 0.6)) {
            window.scrollTo(0, y);
            await new Promise((r) => setTimeout(r, 80));
          }
          window.scrollTo(0, 0);
          await new Promise((r) => setTimeout(r, 200));
        });

        title = await page.title();
        overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
        );
        await page.screenshot({ path: file, fullPage: true });
      } catch (e) {
        status = "error: " + String(e.message).slice(0, 160);
      }

      const bad = status !== "ok" || overflow || errors.length > 0;
      if (bad) failures++;
      results.push({ lang, width, route, status, overflow, errors: [...errors], title, file });
      console.log(
        `${bad ? "BAD " : "ok  "} ${lang} ${String(width).padStart(4)} ${route.padEnd(12)} ${status}${overflow ? " OVERFLOW" : ""}${errors.length ? " console:" + errors.length : ""}`,
      );
    }
    await ctx.close();
  }
}

await browser.close();
const reportFile = path.join(outDir, "report.json");
await writeFile(reportFile, JSON.stringify(results, null, 2));
console.log(`\n${results.length} captures, ${failures} with problems -> ${reportFile}`);
process.exit(failures > 0 ? 1 : 0);
