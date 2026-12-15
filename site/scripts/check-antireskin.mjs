#!/usr/bin/env node
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

async function walk(dir) {
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await walk(p)));
    else if (/\.(ts|tsx|css)$/.test(entry.name)) out.push(p);
  }
  return out;
}

const files = await walk(path.join(root, "src"));
const BANNED_RULES = [
  [/vx-telemetry-panel|vx-chrono-visual|vx-hero-actions|vx-dock-nav|fluid-ribbon\.jpg/, "retired hero structure or imagery"],
  [/从一次失手看起|GRASP MISSED|午夜克莱因蓝中的精密游标/, "retired sample or brand copy"],
  [/#14b8a6/i, "legacy D1 teal must never leak into Klein Kinetic production code"],
  [/#0a0c10/i, "legacy D1 obsidian must never leak into Klein Kinetic production code"],
  [/#f3efe8/i, "legacy D2 limestone must never leak into Klein Kinetic production code"],
  [/#b84a39/i, "legacy D2 terracotta must never leak into Klein Kinetic production code"],
  [/#ea580c/i, "legacy D2 industrial orange must never leak into Klein Kinetic production code"],
  [/SECTION\s+0\d\s*\/\//i, "banned AI developer template eyebrow"],
  [/\b(?:PLATE|FIG)\s+0\d\b/i, "banned AI developer plate label"],
];

let errors = 0;
for (const file of files) {
  const rel = path.relative(root, file).replace(/\\/g, "/");
  if (rel.startsWith("src/tokens/")) continue;
  if (rel === "src/styles/tokens.css") continue;

  const text = await readFile(file, "utf8");
  if (rel === "src/pages/HomePage.tsx" &&
      (!text.includes("<CubeCase") || !text.includes('mountGlobe(node,"c"') ||
      !text.includes("记忆，升华机器人") || /<(Pot|Basket)Case/.test(text))) {
    console.error("Keep the C hero, brand line and a single block story on the home page.");
    errors++;
  }
  for (const [re, msg] of BANNED_RULES) {
    if (re.test(text)) {
      console.error(`anti-reskin fail (${rel}): ${msg}`);
      errors++;
    }
  }

  // Enforce CSS/UI single-source tokens (Three.js scene uses numeric 0x... colors, not # hex)
  const hexMatches = [...text.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  if (hexMatches.length > 0) {
    console.error(`anti-reskin fail (${rel}): hardcoded CSS hex ${hexMatches.join(", ")} (use tokens)`);
    errors++;
  }
}

if (errors > 0) process.exit(1);
console.log(`anti-reskin lint ok: verified ${files.length} production source files`);
