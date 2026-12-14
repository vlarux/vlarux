import assert from "node:assert/strict";
import test from "node:test";
import { runCheckpointAudit } from "../src/lib/ckptAudit.ts";

const contract = (std) => JSON.stringify({norm_stats:{actions:{mean:[0], std:[std]}}});
test("incomplete evidence cannot be marked clean", () => {
  assert.ok(runCheckpointAudit("{}", "{}").length);
  assert.ok(runCheckpointAudit(contract(1), "{}").length);
});
test("scale threshold agrees with CLI", () => {
  assert.ok(runCheckpointAudit(contract(1),contract(2)).some(f => f.severity === "CRITICAL"));
  assert.equal(runCheckpointAudit(contract(1),contract(1)).length,0);
});
test("chunk equality alone is not a defect", () => {
  const c = JSON.stringify({chunk_size:50,n_action_steps:50});
  assert.ok(!runCheckpointAudit(c).some(f=>f.rule==="open_loop_chunk"));
});

test("malformed normalizers cannot look clean",()=>{
  for (const value of [null, {mean:[0],std:[-1]}, {mean:[null],std:[1]}, {mean:[0,0],std:[1]}]) {
    const raw=JSON.stringify({norm_stats:{action:value}});
    assert.ok(runCheckpointAudit(raw,raw).some(f=>f.severity==="CRITICAL"));
  }
});
test("scale ratio is symmetric at warning and critical boundaries",()=>{
  for(const [scale,severity] of [[1.25,"WARNING"],[1.5,"CRITICAL"]])
    for(const [a,b] of [[1,scale],[scale,1]])
      assert.ok(runCheckpointAudit(contract(a),contract(b)).some(f=>f.rule==="scale" && f.severity===severity));
});
