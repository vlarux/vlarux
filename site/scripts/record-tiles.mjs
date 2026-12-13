#!/usr/bin/env node
import { execFile } from "node:child_process";
import { access, mkdir, readdir, rm } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";
import { chromium } from "playwright-core";

const run = promisify(execFile);

const ARTIFACT_DIR = "C:\\Users\\z\\.gemini\\antigravity\\brain\\9ac4f8fe-6fad-4c50-ba72-9ab12cca7c22";
const TILES = [
  { key: "proto_a_v4", url: "http://127.0.0.1:4173/prototypes/proto-a/index.html" },
  { key: "proto_b_v4", url: "http://127.0.0.1:4173/prototypes/proto-b/index.html" },
  { key: "proto_c_v4", url: "http://127.0.0.1:4173/prototypes/proto-c/index.html" },
];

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
  console.error("Edge not found");
  process.exit(1);
}

await run("ffmpeg", ["-version"]);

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

for (const tile of TILES) {
  const raw = path.join(ARTIFACT_DIR, "scratch", `_raw_${tile.key}`);
  await rm(raw, { recursive: true, force: true });
  await mkdir(raw, { recursive: true });

  const ctx = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    deviceScaleFactor: 1,
    recordVideo: { dir: raw, size: { width: 1280, height: 720 } },
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(String(e)));

  await page.goto(tile.url, { waitUntil: "networkidle", timeout: 30000 });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(1200);

  // Capture crisp Hero still & hold 3s to showcase ambient real-3D motion
  await page.screenshot({ path: path.join(ARTIFACT_DIR, `${tile.key}_hero.png`) });
  await page.waitForTimeout(2600);

  // Smoothly scroll through all sections
  await page.evaluate(async () => {
    const total = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
    const t0 = performance.now();
    const ms = 5500;
    await new Promise((done) => {
      const step = () => {
        const p = Math.min(1, (performance.now() - t0) / ms);
        window.scrollTo(0, total * p);
        if (p < 1) requestAnimationFrame(step);
        else done();
      };
      requestAnimationFrame(step);
    });
  });

  await page.evaluate(() => {
    window.scrollTo(0, Math.round((document.documentElement.scrollHeight - window.innerHeight) * 0.52));
  });
  await page.waitForTimeout(900);
  await page.screenshot({ path: path.join(ARTIFACT_DIR, `${tile.key}_mid.png`) });
  await page.waitForTimeout(900);

  await ctx.close();
  const [webm] = (await readdir(raw)).filter((f) => f.endsWith(".webm"));
  if (!webm) {
    throw new Error(`No .webm captured for ${tile.key}`);
  }
  const webmPath = path.join(raw, webm);
  const mp4Path = path.join(ARTIFACT_DIR, `${tile.key}.mp4`);
  await run("ffmpeg", [
    "-y",
    "-i",
    webmPath,
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    "-crf",
    "21",
    "-movflags",
    "+faststart",
    mp4Path,
  ]);
  await rm(raw, { recursive: true, force: true });
  console.log(`Recorded ${tile.key}.mp4 | errors=${errors.length}`);
}

await browser.close();
