import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { parseMp4AvcTrack } from "../src/video/isobmff.ts";

function u32(v: number): number[] {
  return [(v >>> 24) & 0xff, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];
}

function u16(v: number): number[] {
  return [(v >>> 8) & 0xff, v & 0xff];
}

function fourcc(tag: string): number[] {
  return [tag.charCodeAt(0), tag.charCodeAt(1), tag.charCodeAt(2), tag.charCodeAt(3)];
}

function makeBox(type: string, payload: number[]): number[] {
  return [...u32(8 + payload.length), ...fourcc(type), ...payload];
}

function buildSyntheticMp4(opts: {
  timescale?: number;
  width?: number;
  height?: number;
  sampleSizes?: number[];
  keyFrames1Based?: number[] | null;
  includeCtts?: boolean;
  stscFirstChunk?: number;
  stscSamplesPerChunk?: number;
  mdatPayloadLen?: number;
} = {}): Uint8Array {
  const timescale = opts.timescale ?? 12800;
  const width = opts.width ?? 320;
  const height = opts.height ?? 240;
  const sampleSizes = opts.sampleSizes ?? [16, 12, 12, 12];
  const mdatPayloadLen = opts.mdatPayloadLen ?? sampleSizes.reduce((a, b) => a + b, 0);

  // mdhd v0: version(1)+flags(3) + ctime(4) + mtime(4) + timescale(4) + duration(4) + lang(4)
  const mdhd = makeBox("mdhd", [0, 0, 0, 0, ...u32(0), ...u32(0), ...u32(timescale), ...u32(2048), 0, 0, 0, 0]);
  // hdlr: version/flags(4) + pre_defined(4) + handler_type("vide") + reserved(12)
  const hdlr = makeBox("hdlr", [0, 0, 0, 0, 0, 0, 0, 0, ...fourcc("vide"), ...new Array(12).fill(0)]);

  // avcC: version=1, profile=0x42 (Baseline), compat=0xc0, level=0x1e
  const avcC = makeBox("avcC", [0x01, 0x42, 0xc0, 0x1e, 0xff, 0xe1, 0x00, 0x02, 0x67, 0x42]);
  const visualHeader = new Array(78).fill(0);
  visualHeader[24] = u16(width)[0];
  visualHeader[25] = u16(width)[1];
  visualHeader[26] = u16(height)[0];
  visualHeader[27] = u16(height)[1];
  const avc1 = makeBox("avc1", [...visualHeader, ...avcC]);
  const stsd = makeBox("stsd", [0, 0, 0, 0, ...u32(1), ...avc1]);

  // stts: all samples duration = 512 ticks (25 fps at 12800)
  const stts = makeBox("stts", [0, 0, 0, 0, ...u32(1), ...u32(sampleSizes.length), ...u32(512)]);

  // stsz
  const stszPayload = [0, 0, 0, 0, ...u32(0), ...u32(sampleSizes.length)];
  for (const s of sampleSizes) stszPayload.push(...u32(s));
  const stsz = makeBox("stsz", stszPayload);

  // stsc
  const stsc = makeBox("stsc", [
    0,
    0,
    0,
    0,
    ...u32(1),
    ...u32(opts.stscFirstChunk ?? 1),
    ...u32(opts.stscSamplesPerChunk ?? Math.max(1, sampleSizes.length)),
    ...u32(1),
  ]);

  // stss (optional)
  const stssBoxes: number[] = [];
  if (opts.keyFrames1Based !== null) {
    const kfs = opts.keyFrames1Based ?? [1];
    const p = [0, 0, 0, 0, ...u32(kfs.length)];
    for (const k of kfs) p.push(...u32(k));
    stssBoxes.push(...makeBox("stss", p));
  }

  // Optional ctts (B-frames)
  const cttsBoxes = opts.includeCtts ? makeBox("ctts", [0, 0, 0, 0, ...u32(1), ...u32(1), ...u32(512)]) : [];

  // Place mdat right after ftyp so stco offset is deterministic!
  const ftyp = makeBox("ftyp", [...fourcc("isom"), ...u32(0), ...fourcc("isom")]);
  const mdatOffset = ftyp.length + 8;
  const mdat = makeBox("mdat", new Array(mdatPayloadLen).fill(0xab));

  const stco = makeBox("stco", [0, 0, 0, 0, ...u32(1), ...u32(mdatOffset)]);
  const stbl = makeBox("stbl", [...stsd, ...stts, ...stsz, ...stsc, ...stco, ...stssBoxes, ...cttsBoxes]);
  const minf = makeBox("minf", stbl);
  const mdia = makeBox("mdia", [...mdhd, ...hdlr, ...minf]);
  const trak = makeBox("trak", mdia);
  const moov = makeBox("moov", trak);

  return new Uint8Array([...ftyp, ...mdat, ...moov]);
}

describe("ISOBMFF AVC track parser", () => {
  it("parses valid short-GOP Baseline H.264 track accurately", () => {
    const mp4 = buildSyntheticMp4({
      timescale: 12800,
      width: 640,
      height: 480,
      sampleSizes: [24, 16, 16, 16, 20],
      keyFrames1Based: [1, 5],
    });
    const track = parseMp4AvcTrack(mp4);
    assert.equal(track.codec, "avc1.42c01e");
    assert.equal(track.width, 640);
    assert.equal(track.height, 480);
    assert.equal(track.fps, 25);
    assert.equal(track.samples.length, 5);
    assert.deepEqual(track.keyframeIndices, [0, 4]);
    assert.equal(track.samples[0].isKey, true);
    assert.equal(track.samples[1].isKey, false);
    assert.equal(track.samples[1].offset - track.samples[0].offset, 24);
    assert.equal(track.samples[1].timestampUs, 40_000);
  });

  it("rejects fragmented MP4s (sampleCount=0) for Tier-2 fallback", () => {
    const mp4 = buildSyntheticMp4({ sampleSizes: [] });
    assert.throws(() => parseMp4AvcTrack(mp4), /Fragmented or empty MP4/);
  });

  it("rejects B-frame streams containing ctts for Tier-2 fallback", () => {
    const mp4 = buildSyntheticMp4({ includeCtts: true });
    assert.throws(() => parseMp4AvcTrack(mp4), /contains ctts/);
  });

  it("rejects timescale=0, zero dimensions, and out-of-bounds sample offsets", () => {
    assert.throws(() => parseMp4AvcTrack(buildSyntheticMp4({ timescale: 0 })), /timescale=0/);
    assert.throws(() => parseMp4AvcTrack(buildSyntheticMp4({ width: 0 })), /zero dimensions/);
    assert.throws(
      () => parseMp4AvcTrack(buildSyntheticMp4({ sampleSizes: [5000, 5000], mdatPayloadLen: 10 })),
      /exceeds MP4 buffer length/,
    );
  });

  it("handles missing stss box by marking all samples as keyframes", () => {
    const mp4 = buildSyntheticMp4({ sampleSizes: [12, 12, 12], keyFrames1Based: null });
    const track = parseMp4AvcTrack(mp4);
    assert.deepEqual(track.keyframeIndices, [0, 1, 2]);
    assert.equal(track.samples.every((s) => s.isKey), true);
  });

  it("rejects invalid stsc tables and missing sample-0 keyframes", () => {
    assert.throws(() => parseMp4AvcTrack(buildSyntheticMp4({ stscFirstChunk: 2 })), /firstChunk > 1/);
    assert.throws(
      () => parseMp4AvcTrack(buildSyntheticMp4({ stscSamplesPerChunk: 0 })),
      /samplesPerChunk=0/,
    );
    assert.throws(
      () => parseMp4AvcTrack(buildSyntheticMp4({ keyFrames1Based: [2] })),
      /lacks valid keyframe at sample 0/,
    );
  });
});
