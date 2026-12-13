#!/usr/bin/env node
import { execFile } from "node:child_process";
import { access, mkdir, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { chromium } from "playwright-core";

const run = promisify(execFile);
const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const repoRoot = path.resolve(root, "..");
const pyExe = path.join(repoRoot, ".venv", "Scripts", "python.exe");
const MIN_CHANGED = 5.0;

const EDGE = [
  process.env.EDGE_PATH,
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
].filter(Boolean);

let executablePath = null;
for (const c of EDGE) {
  try {
    await access(c);
    executablePath = c;
    break;
  } catch {}
}
if (!executablePath) {
  console.error("Microsoft Edge executable not found");
  process.exit(1);
}

const targets = process.argv.slice(2).filter((a) => !a.startsWith("--"));
if (!targets.length) {
  console.error("Usage: node scripts/check-motion.mjs <url1> [url2 ...]");
  process.exit(1);
}

const tmp = path.join(root, ".motion_tmp");
await rm(tmp, { recursive: true, force: true });
await mkdir(tmp, { recursive: true });

const browser = await chromium.launch({
  executablePath,
  headless: true,
  args: [
    "--use-gl=angle",
    "--use-angle=d3d11",
    "--enable-unsafe-swiftshader",
    "--enable-webgl",
    "--ignore-gpu-blocklist",
  ],
});

let failed = 0;
for (let idx = 0; idx < targets.length; idx++) {
  const url = targets[idx];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text().slice(0, 200));
  });
  page.on("pageerror", (e) => errors.push("pageerror: " + String(e.message).slice(0, 200)));

  await page.goto(url, { waitUntil: "networkidle", timeout: 30000 });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(1400);

  const a = path.join(tmp, `f${idx}-1.png`);
  const b = path.join(tmp, `f${idx}-2.png`);
  await page.screenshot({ path: a });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: b });
  await ctx.close();

  const { stdout } = await run(
    pyExe,
    [
      "-c",
      `from PIL import Image, ImageChops
import sys
a = Image.open(sys.argv[1]).convert('RGB')
b = Image.open(sys.argv[2]).convert('RGB')
d = ImageChops.difference(a, b).convert('L').point(lambda v: 255 if v > 8 else 0)
n = sum(1 for v in d.getdata() if v)
print(round(100.0 * n / (d.size[0] * d.size[1]), 3))`,
      a,
      b,
    ],
    { env: { ...process.env, PYTHONIOENCODING: "utf-8" } },
  );

  const changed = Number(stdout.trim());
  const ok = changed >= MIN_CHANGED && errors.length === 0;
  if (!ok) failed++;
  console.log(
    `${ok ? "MOVES" : "FAIL "} | ${url} | delta=${changed}% (min ${MIN_CHANGED}%) | errors=${errors.length}` +
      (errors.length ? ` | ${errors[0]}` : ""),
  );
}

await browser.close();
await rm(tmp, { recursive: true, force: true });
process.exit(failed ? 1 : 0);
