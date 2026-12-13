#!/usr/bin/env node
import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const src = await readFile(path.join(root, "src/data/metrics.ts"), "utf8");

function mustMatchNumber(key) {
  const m = src.match(new RegExp(`${key}:\\s*([0-9.]+)`));
  if (!m) {
    console.error(`Missing numeric constant: ${key}`);
    process.exit(1);
  }
  return Number(m[1]);
}

const scaleSec = mustMatchNumber("scale1000Sec");
const rows = mustMatchNumber("scale1000Rows");
const dof = mustMatchNumber("scale1000Dof");
const p50 = mustMatchNumber("tapOpenpiP50Ms");
const drops = mustMatchNumber("tapDroppedFrames");
const ckpt = mustMatchNumber("ckptDiffMs");

if (scaleSec <= 0 || rows !== 100000 || dof !== 32 || p50 <= 0 || drops !== 0 || ckpt <= 0) {
  console.error("Measured benchmark invariant failed in src/data/metrics.ts");
  process.exit(1);
}

const demos = [...src.matchAll(/demoHref:\s*"(\/demos\/[^"]+)"/g)].map((m) => m[1]);
if (demos.length !== 6) {
  console.error(`Expected 6 VENDOR_MATRIX entries, got ${demos.length}`);
  process.exit(1);
}

let totalBytes = 0;
for (const href of demos) {
  const full = path.join(root, "public", href.replace(/^\//, ""));
  const st = await stat(full);
  if (!st.isFile() || st.size < 100_000) {
    console.error(`Missing or invalid offline demo bundle: ${full} (${st.size} bytes)`);
    process.exit(1);
  }
  totalBytes += st.size;
}

const totalMb = totalBytes / (1024 * 1024);
if (totalMb >= 18.0) {
  console.error(`Total public/demos payload exceeds 18 MB budget: ${totalMb.toFixed(2)} MB`);
  process.exit(1);
}

const previews = [...src.matchAll(/previewImg:\s*"(\/assets\/previews\/[^"]+)"/g)].map((m) => m[1]);
if (previews.length !== 6) {
  console.error(`Expected 6 previewImg entries, got ${previews.length}`);
  process.exit(1);
}
for (const p of previews) {
  const full = path.join(root, "public", p.replace(/^\//, ""));
  const st = await stat(full);
  if (!st.isFile() || st.size < 1_000) {
    console.error(`Missing or invalid preview image: ${full}`);
    process.exit(1);
  }
}

console.log(`figures ok: 6 vendor bundles (${totalMb.toFixed(2)} MB) + 6 preview frames, 0 invariants violated`);
