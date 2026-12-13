#!/usr/bin/env node
// Unified Stage 3 QA runner:
// 1. Starts ephemeral clean-URL HTTP server over site/dist
// 2. Pass 1: 24 captures under reduced-motion (390/768/1280/1536 x en,zh x home,demo,standard)
// 3. Pass 2: 24 captures under --motion --gpu
// 4. Live hero 2.5s pixel-change assertion (>= 5.0%, 0 errors)
// 5. Records 8s MP4 showcase (qa/clips/vlarux_live_d3.mp4 + vlarux_live_hero.png + vlarux_live_mid.png)
import { chromium } from "playwright-core";
import { access, mkdir, readdir, readFile, rm } from "node:fs/promises";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const distDir = path.join(root, "dist");
const pyExe = path.resolve(root, "..", ".venv/Scripts/python.exe");

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".svg": "image/svg+xml",
  ".json": "application/json",
  ".woff2": "font/woff2",
};

function startCleanServer(dir) {
  return new Promise((resolve) => {
    const srv = http.createServer(async (req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      let rel = urlPath.replace(/^\/+/, "");
      if (!rel) rel = "index.html";
      const candidate = path.resolve(dir, rel);
      if (!candidate.startsWith(dir)) {
        res.writeHead(403);
        res.end("Forbidden");
        return;
      }
      try {
        const data = await readFile(candidate);
        res.writeHead(200, { "Content-Type": MIME[path.extname(candidate).toLowerCase()] || "application/octet-stream" });
        res.end(data);
      } catch {
        try {
          const data = await readFile(path.join(dir, rel, "index.html"));
          res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
          res.end(data);
        } catch {
          res.writeHead(404);
          res.end("Not found");
        }
      }
    });
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      resolve({ srv, baseUrl: `http://127.0.0.1:${addr.port}` });
    });
  });
}

async function runNodeScript(scriptRel, scriptArgs) {
  const { stdout, stderr } = await run(process.execPath, [path.join(root, scriptRel), ...scriptArgs], { cwd: root });
  if (stdout) process.stdout.write(stdout);
  if (stderr) process.stderr.write(stderr);
}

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
if (!executablePath) throw new Error("Edge not found");

const { srv, baseUrl } = await startCleanServer(distDir);
console.log(`QA static server listening at ${baseUrl}`);

try {
  console.log("\n=== PASS 1: Reduced Motion Matrix (24 captures) ===");
  await runNodeScript("scripts/screenshot.mjs", [
    "--base",
    baseUrl,
    "--langs",
    "en,zh",
    "--routes",
    "home,demo,standard",
    "--widths",
    "390,768,1280,1536",
    "--out",
    "qa/screenshots-reduce",
  ]);

  console.log("\n=== PASS 2: Motion + GPU Matrix (24 captures) ===");
  await runNodeScript("scripts/screenshot.mjs", [
    "--base",
    baseUrl,
    "--langs",
    "en,zh",
    "--routes",
    "home,demo,standard",
    "--widths",
    "390,768,1280,1536",
    "--motion",
    "--gpu",
    "--out",
    "qa/screenshots-motion",
  ]);

  console.log("\n=== PASS 3: Live Hero 2.5s Pixel Motion + 8s Showcase MP4 ===");
  const clipDir = path.join(root, "qa/clips");
  const rawDir = path.join(clipDir, "_raw_live");
  await rm(rawDir, { recursive: true, force: true });
  await mkdir(rawDir, { recursive: true });

  const browser = await chromium.launch({
    executablePath,
    headless: true,
    args: ["--use-gl=angle", "--use-angle=d3d11", "--enable-unsafe-swiftshader", "--autoplay-policy=no-user-gesture-required"],
  });

  const ctx = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
    recordVideo: { dir: rawDir, size: { width: 1280, height: 800 } },
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("favicon.ico")) errors.push(m.text().slice(0, 200));
  });
  page.on("pageerror", (e) => errors.push("pageerror: " + String(e.message).slice(0, 200)));

  await page.goto(`${baseUrl}/en`, { waitUntil: "networkidle" });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(1600);

  const hero1 = path.join(clipDir, "vlarux_live_hero.png");
  const hero2 = path.join(clipDir, "_hero_check2.png");
  await page.screenshot({ path: hero1 });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: hero2 });

  const { stdout: pctOut } = await run(pyExe, [
    "-c",
    "from PIL import Image, ImageChops; import sys; a=Image.open(sys.argv[1]).convert('RGB'); b=Image.open(sys.argv[2]).convert('RGB'); d=ImageChops.difference(a,b).convert('L').point(lambda v: 255 if v>8 else 0); n=sum(d.point(lambda v: v and 1).getdata()); print(round(100.0*n/(d.size[0]*d.size[1]),3))",
    hero1,
    hero2,
  ]);
  await rm(hero2, { force: true });
  const pct = Number(pctOut.trim());
  console.log(`LIVE HERO MOTION: ${pct}% of pixels changed over 2.5s (errors=${errors.length})`);
  if (pct < 5.0 || errors.length > 0) {
    throw new Error(`Hero motion gate failed: pct=${pct}, errors=${errors.join("; ")}`);
  }

  // Smooth full scroll through Acts 1-4 for MP4 recording
  await page.evaluate(async (ms) => {
    const total = document.documentElement.scrollHeight - window.innerHeight;
    const t0 = performance.now();
    await new Promise((done) => {
      const step = () => {
        const p = Math.min(1, (performance.now() - t0) / ms);
        window.scrollTo(0, total * p);
        p < 1 ? requestAnimationFrame(step) : done();
      };
      requestAnimationFrame(step);
    });
  }, 6000);

  await page.evaluate(() => {
    const total = document.documentElement.scrollHeight - window.innerHeight;
    window.scrollTo(0, Math.round(total * 0.36));
  });
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(clipDir, "vlarux_live_mid.png") });

  await ctx.close();
  await browser.close();

  const [webm] = (await readdir(rawDir)).filter((f) => f.endsWith(".webm"));
  const mp4Out = path.join(clipDir, "vlarux_live_d3.mp4");
  await run("ffmpeg", [
    "-y",
    "-i",
    path.join(rawDir, webm),
    "-vf",
    "scale=1280:-2",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    "-crf",
    "22",
    "-movflags",
    "+faststart",
    mp4Out,
  ]);
  await rm(rawDir, { recursive: true, force: true });
  console.log(`Recorded showcase MP4: ${mp4Out}`);
} finally {
  srv.close();
}
