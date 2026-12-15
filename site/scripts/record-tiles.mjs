#!/usr/bin/env node
import { execFile } from "node:child_process";
import { access, mkdir, mkdtemp, readdir } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";
import { chromium } from "playwright-core";

const run = promisify(execFile);

const ARTIFACT_DIR = path.resolve(process.env.VLARUX_RECORD_DIR ?? "qa/klein");
await mkdir(ARTIFACT_DIR, { recursive: true });
const production = process.env.VLARUX_VIEW === "night";
const TILES = production ? [{key:"VLARUX",url:(process.env.VLARUX_PREVIEW ?? "http://127.0.0.1:4373")+"/zh"}] : ["a", "b", "c"].filter(view => !process.env.VLARUX_VIEW || view === process.env.VLARUX_VIEW).map(view => ({
  key: "klein-" + view,
  url: "http://127.0.0.1:4173/prototypes/klein/" + view + ".html",
}));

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
  const raw = await mkdtemp(path.join(ARTIFACT_DIR, "capture-"));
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

  await page.goto(tile.url, { waitUntil: "domcontentloaded", timeout: 30000 });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForSelector(production?".planet[data-live=true]":".sphere[data-live=true]");
  await page.waitForTimeout(600);

  // Capture crisp Hero still & hold 3s to showcase ambient real-3D motion
  await page.screenshot({ path: path.join(ARTIFACT_DIR, `${tile.key}_hero.png`) });
  await page.waitForTimeout(production?3500:5900);

  async function scrollToPart(section,hold=1500){
    await page.evaluate(async ({section,ms}) => {
      const start=scrollY;
      const total=document.querySelector(section).getBoundingClientRect().top;
      const t0=performance.now();
      await new Promise(done=>{
        const step=now=>{
          const p=Math.min(1,Math.max(0,(now-t0)/ms));
          scrollTo(0,start+total*(1-Math.cos(Math.PI*p))/2);
          if(p<1)requestAnimationFrame(step);
          else done();
        };
        requestAnimationFrame(step);
      });
    },{section,ms:production?1120:2850});
    await page.waitForTimeout(hold);
  }

  if(production){
    await scrollToPart("#case",2800);
    await scrollToPart("#review",2300);
  }
  await scrollToPart(production?"#recordings":"#film",1100);
  await page.screenshot({ path: path.join(ARTIFACT_DIR, tile.key + "_mid.png") });
  if(production){
    await page.locator(".start-film").click();
    await page.waitForTimeout(11850);
    await scrollToPart("#evidence",1300);
    for(let i=0;i<4;i++) await page.locator("#budget").press("ArrowLeft");
    await page.waitForTimeout(1000);
    await scrollToPart("#report",2200);
    await scrollToPart("#retest",1900);
    await scrollToPart("#local",1600);
    await scrollToPart("#pilot",3000);
  }else{
    await page.locator(".transport button").first().click();
    await page.waitForTimeout(tile.key.endsWith("b") ? 1300 : 3200);
    await page.locator(".lenses button").last().click();
    await page.waitForTimeout(600);
    await page.locator(".transport button").first().click();
    await page.waitForTimeout(1900);
  }
  await ctx.close();
  const [webm] = (await readdir(raw)).filter((f) => f.endsWith(".webm"));
  if (!webm) {
    throw new Error(`No .webm captured for ${tile.key}`);
  }
  const webmPath = path.join(raw, webm);
  const mp4Path = path.join(ARTIFACT_DIR, `${tile.key}.mp4`);
  await run("ffmpeg", [
    "-y",
    "-ss", "1.05",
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
  if (errors.length) throw Error(errors.join(" | "));
  console.log(`Recorded ${tile.key}.mp4 | errors=${errors.length}`);
}

await browser.close();
