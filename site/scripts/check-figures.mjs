#!/usr/bin/env node
import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { VENDOR_MATRIX } from "../src/data/metrics.ts";

for (const spec of VENDOR_MATRIX) {
  const file = path.join(root,"public",spec.demoHref);
  const html = await readFile(file,"utf8");
  await stat(path.join(root,"public",spec.previewImg));
  const payload = JSON.parse(html.split("window.__VLARUX_BUNDLE__=")[1].split(";</script>")[0]);
  const {report,telemetry,videos_b64} = payload;
  const {stats,pairs} = report;
  assert.equal(report.schema_version,"vlarux.comparison.v2");
  assert.equal(Number(((await stat(file)).size/2**20).toFixed(2)),spec.bundleMb);
  for (const pair of pairs) for (const ep of [pair.episode_a,pair.episode_b]) {
    assert.equal(ep.fps,spec.fps);
    assert.equal(ep.action_dim,spec.dof);
    assert.ok(telemetry[ep.episode_uid]);
    assert.deepEqual(ep.cameras.map(c=>c.camera_key).sort(),[...spec.cameras].sort());
    for (const camera of ep.cameras) assert.ok(videos_b64[camera.proxy_video_id]);
  }
  if (spec.id!=="so100") {
    assert.equal(stats.n_paired,0);
    assert.equal(stats.delta_pp,null);
    assert.equal(pairs.length,1);
    assert.deepEqual(pairs[0].episode_a.cameras.map(c=>c.proxy_video_id),pairs[0].episode_b.cameras.map(c=>c.proxy_video_id));
    continue;
  }
  assert.deepEqual([stats.n_paired,stats.a_pass_b_fail,stats.a_fail_b_pass,stats.mcnemar_exact_p,pairs.length],[12,5,0,0.0625,6]);
  assert.equal(stats.evidence_gaps.length,0);
  const p = pairs.find(x=>x.seed===1001);
  const a = telemetry[p.episode_a.episode_uid], b = telemetry[p.episode_b.episode_uid];
  assert.deepEqual([p.first_divergence_frame, report.run_a.checkpoint.n_action_steps,a.chunks[0].executed_steps],[32,8,4]);
  assert.deepEqual(a.action_names,b.action_names);
  assert.equal(a.actions.length,b.actions.length);
  const data = {
    pairs: stats.n_paired, flips: stats.a_pass_b_fail, p: stats.mcnemar_exact_p, delta: +stats.delta_pp.toFixed(1),
    replays: pairs.length, configured:report.run_a.checkpoint.n_action_steps, recorded:a.chunks[0].executed_steps,
    pin:p.first_divergence_frame, names:a.action_names,
    differences:a.actions.map((row,i)=>row.map((x,j)=>+Math.abs(x-b.actions[i][j]).toFixed(5))),
  };
  const output = path.join(root,"src/data/so100.json");
  const expected = JSON.stringify(data)+"\n";
  if (process.argv.includes("--write")) await writeFile(output,expected);
  assert.ok((await readFile(output,"utf8")).trim()===expected.trim(),"Regenerate SO100 readings with node scripts/check-figures.mjs --write");
}
console.log("Compared replay files, scores and SO100 action series against embedded reports.");
