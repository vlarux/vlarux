import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  buildDeepLinkHash,
  clampOffsetB,
  computeLoopRange,
  parseDeepLinkHash,
} from "../src/utils/deepLink.ts";

describe("deepLink hash parser & serializer", () => {
  it("parses empty or malformed hashes safely without throwing", () => {
    assert.deepEqual(parseDeepLinkHash(""), {
      pairId: null,
      frame: null,
      mode: null,
      cam: null,
      offsetB: null,
    });
    assert.deepEqual(parseDeepLinkHash("#"), {
      pairId: null,
      frame: null,
      mode: null,
      cam: null,
      offsetB: null,
    });
    assert.deepEqual(parseDeepLinkHash("#pair=&f=-5&mode=invalid&cam=   &off=notanumber"), {
      pairId: null,
      frame: null,
      mode: null,
      cam: null,
      offsetB: null,
    });
  });

  it("rejects non-safe-integer frames and clamps extreme offsets to [-500, 500]", () => {
    const parsed = parseDeepLinkHash("#pair=pair_0001&f=999999999999999999999&off=-9999");
    assert.equal(parsed.pairId, "pair_0001");
    assert.equal(parsed.frame, null);
    assert.equal(parsed.offsetB, -500);

    const parsedPos = parseDeepLinkHash("#off=750");
    assert.equal(parsedPos.offsetB, 500);
    assert.equal(clampOffsetB(NaN), 0);
    assert.equal(clampOffsetB(999), 500);
    assert.equal(clampOffsetB(-999), -500);
  });

  it("guards NaN/Infinity inputs and preserves f=0 and URL-encoded pairIds", () => {
    const hNan = buildDeepLinkHash({
      pairId: "task a/b::seed 1",
      frame: Number.NaN,
      mode: "side_by_side",
      cam: "all",
      offsetB: Number.POSITIVE_INFINITY,
    });
    const parsed = parseDeepLinkHash(hNan);
    assert.equal(parsed.pairId, "task a/b::seed 1");
    assert.equal(parsed.frame, 0);
    assert.equal(parsed.offsetB, null);
  });

  it("round-trips full deep-link state and omits defaults", () => {
    const hDefault = buildDeepLinkHash({
      pairId: "pair_0002",
      frame: 18,
      mode: "side_by_side",
      cam: "all",
      offsetB: 0,
    });
    assert.equal(hDefault, "#pair=pair_0002&f=18");
    assert.deepEqual(parseDeepLinkHash(hDefault), {
      pairId: "pair_0002",
      frame: 18,
      mode: null,
      cam: null,
      offsetB: null,
    });

    const hFull = buildDeepLinkHash({
      pairId: "pair_0003",
      frame: 42,
      mode: "wipe",
      cam: "front",
      offsetB: -3,
    });
    assert.equal(hFull, "#pair=pair_0003&f=42&mode=wipe&cam=front&off=-3");
    assert.deepEqual(parseDeepLinkHash(hFull), {
      pairId: "pair_0003",
      frame: 42,
      mode: "wipe",
      cam: "front",
      offsetB: -3,
    });
  });
});

describe("computeLoopRange", () => {
  it("returns null for non-finite, 0-, or 1-frame episodes and handles 2-frame minimum", () => {
    assert.equal(computeLoopRange(0, 0, null), null);
    assert.equal(computeLoopRange(0, 1, null), null);
    assert.equal(computeLoopRange(0, Number.POSITIVE_INFINITY, null), null);
    assert.equal(computeLoopRange(Number.NaN, 10, null), null);
    assert.deepEqual(computeLoopRange(0, 2, null), [0, 1]);
  });

  it("clamps +/-20f window to episode boundaries", () => {
    assert.deepEqual(computeLoopRange(42, 100, null), [22, 62]);
    assert.deepEqual(computeLoopRange(5, 100, null), [0, 25]);
    assert.deepEqual(computeLoopRange(95, 100, null), [75, 99]);
  });

  it("prefers active DAgger slice clamped to bounds, falling back to window if slice collapses", () => {
    assert.deepEqual(computeLoopRange(30, 80, { start_frame: 25.2, end_frame: 50.4 }), [25, 50]);
    assert.deepEqual(computeLoopRange(30, 40, { start_frame: 25, end_frame: 99 }), [25, 39]);
    // Degenerate last-frame slice [39, 40] clamped to maxF=39 falls back to +/-20f window [19, 39]
    assert.deepEqual(computeLoopRange(39, 40, { start_frame: 39, end_frame: 40 }), [19, 39]);
    // Inverted slice falls back cleanly
    assert.deepEqual(computeLoopRange(20, 60, { start_frame: 30, end_frame: 10 }), [0, 40]);
  });
});
