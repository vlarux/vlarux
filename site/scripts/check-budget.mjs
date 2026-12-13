#!/usr/bin/env node
import { readFile } from "node:fs/promises";
import path from "node:path";
import { gzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const html = await readFile(path.join(root, "dist/index.html"), "utf8");

const entryJsMatch = html.match(/src="(\/assets\/[^"]+\.js)"/);
const entryCssMatch = html.match(/href="(\/assets\/[^"]+\.css)"/);
if (!entryJsMatch || !entryCssMatch) {
  console.error("Unable to locate entry JS/CSS asset references in dist/index.html");
  process.exit(1);
}

const jsGz = gzipSync(await readFile(path.join(root, "dist", entryJsMatch[1].replace(/^\//, "")))).length;
const cssGz = gzipSync(await readFile(path.join(root, "dist", entryCssMatch[1].replace(/^\//, "")))).length;

const JS_LIMIT = 150 * 1024;
const CSS_LIMIT = 70 * 1024;

console.log(`budget check: entry JS ${(jsGz / 1024).toFixed(2)} KB gz (limit 150 KB) | CSS ${(cssGz / 1024).toFixed(2)} KB gz (limit 70 KB)`);

if (jsGz > JS_LIMIT || cssGz > CSS_LIMIT) {
  console.error("Bundle budget exceeded");
  process.exit(1);
}
