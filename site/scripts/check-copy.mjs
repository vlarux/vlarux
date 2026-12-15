#!/usr/bin/env node
import { readFile, readdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const files = ["src/i18n/en.ts", "src/i18n/zh.ts", "src/App.tsx", ...await Promise.all(["pages","components"].map(async dir => (await readdir(path.join(root,"src",dir))).filter(name=>name.endsWith(".tsx")).map(name=>"src/"+dir+"/"+name))).then(list=>list.flat())];

const BANNED = [
  /全球首个/,
  /世界第一/,
  /行业领先/,
  /检验检测报告/,
  /\b(CMA|CNAS|SGS)\b/,
  /\bcertif(y|ied)\b/i,
  /\baccredit(ed)?\b/i,
  /\bguarantee\b/i,
  /\bstate-of-the-art\b/i,
  /100%\s*accurate/i,
  /不是[^。\n]{1,30}而是/,
];

let hits = 0;
for (const rel of files) {
  const text = await readFile(path.join(root, rel), "utf8");
  for (const re of BANNED) {
    const m = text.match(re);
    if (m) {
      console.error(`copy lint violation in ${rel}: matched ${re} -> "${m[0]}"`);
      hits++;
    }
  }
}

if (hits > 0) process.exit(1);
console.log(`copy lint ok: scanned ${files.join(", ")}`);
