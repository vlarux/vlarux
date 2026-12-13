/**
 * Zero-dependency ~220-LOC ISOBMFF (MP4) parser tailored for short-GOP zero-B-frame H.264
 * (`-profile:v baseline -g 10 -bf 0 -movflags +faststart`) proxy videos.
 *
 * Avoids bundling 2.4 MB `mp4box` while giving WebCodecs `VideoDecoder` exact sample byte
 * offsets, timestamps, keyframe flags, and `avcC` description bytes for <4ms random seeks.
 * Rejects fragmented MP4s, B-frame `ctts` streams, or malformed tables cleanly so Tier-2
 * `<video>` fallback activates automatically instead of rendering black frames.
 */

export interface Mp4Sample {
  index: number;
  offset: number;
  size: number;
  timestampUs: number;
  durationUs: number;
  isKey: boolean;
}

export interface ParsedMp4VideoTrack {
  codec: string;
  width: number;
  height: number;
  timescale: number;
  fps: number;
  description: Uint8Array;
  samples: Mp4Sample[];
  keyframeIndices: number[];
}

interface BoxHeader {
  type: string;
  start: number;
  dataStart: number;
  end: number;
}

function readFourCC(view: DataView, pos: number): string {
  return String.fromCharCode(
    view.getUint8(pos),
    view.getUint8(pos + 1),
    view.getUint8(pos + 2),
    view.getUint8(pos + 3),
  );
}

function iterBoxes(view: DataView, start: number, end: number): BoxHeader[] {
  const boxes: BoxHeader[] = [];
  let pos = start;
  while (pos + 8 <= end) {
    let size = view.getUint32(pos);
    const type = readFourCC(view, pos + 4);
    let headerLen = 8;
    if (size === 1 && pos + 16 <= end) {
      const hi = view.getUint32(pos + 8);
      const lo = view.getUint32(pos + 12);
      size = hi * 4294967296 + lo;
      headerLen = 16;
    } else if (size === 0) {
      size = end - pos;
    }
    if (size < headerLen || pos + size > end) break;
    boxes.push({ type, start: pos, dataStart: pos + headerLen, end: pos + size });
    pos += size;
  }
  return boxes;
}

function findBox(view: DataView, start: number, end: number, target: string): BoxHeader | null {
  for (const box of iterBoxes(view, start, end)) {
    if (box.type === target) return box;
  }
  return null;
}

export function parseMp4AvcTrack(bytes: Uint8Array): ParsedMp4VideoTrack {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const totalLen = bytes.byteLength;
  const moov = findBox(view, 0, totalLen, "moov");
  if (!moov) throw new Error("MP4 missing moov box");

  const traks = iterBoxes(view, moov.dataStart, moov.end).filter((b) => b.type === "trak");
  for (const trak of traks) {
    const mdia = findBox(view, trak.dataStart, trak.end, "mdia");
    if (!mdia) continue;
    const hdlr = findBox(view, mdia.dataStart, mdia.end, "hdlr");
    if (!hdlr || hdlr.dataStart + 12 > hdlr.end) continue;
    const handlerType = readFourCC(view, hdlr.dataStart + 8);
    if (handlerType !== "vide") continue;

    // mdhd: timescale
    const mdhd = findBox(view, mdia.dataStart, mdia.end, "mdhd");
    if (!mdhd || mdhd.dataStart + 16 > mdhd.end) throw new Error("Video track missing valid mdhd");
    const mdhdVer = view.getUint8(mdhd.dataStart);
    if (mdhdVer === 1 && mdhd.dataStart + 24 > mdhd.end) {
      throw new Error("Truncated mdhd v1 box");
    }
    const timescale =
      mdhdVer === 1
        ? view.getUint32(mdhd.dataStart + 20)
        : view.getUint32(mdhd.dataStart + 12);
    if (timescale === 0) throw new Error("MP4 video track has timescale=0");

    const minf = findBox(view, mdia.dataStart, mdia.end, "minf");
    if (!minf) throw new Error("Video track missing minf");
    const stbl = findBox(view, minf.dataStart, minf.end, "stbl");
    if (!stbl) throw new Error("Video track missing stbl");

    // Reject B-frame composition-offset streams (let Tier-2 <video> handle PTS reordering)
    if (findBox(view, stbl.dataStart, stbl.end, "ctts")) {
      throw new Error("MP4 contains ctts (B-frames); falling back to Tier-2 <video>");
    }

    // stsd -> avc1 / avc3 -> avcC
    const stsd = findBox(view, stbl.dataStart, stbl.end, "stsd");
    if (!stsd || stsd.dataStart + 8 > stsd.end) throw new Error("Video track missing stsd");
    const entryStart = stsd.dataStart + 8; // version/flags(4) + entry_count(4)
    const sampleEntries = iterBoxes(view, entryStart, stsd.end);
    const avcEntry = sampleEntries.find((b) => b.type === "avc1" || b.type === "avc3");
    if (!avcEntry || avcEntry.dataStart + 78 > avcEntry.end) {
      throw new Error("Video track is not H.264/AVC (avc1/avc3)");
    }

    // VisualSampleEntry has 78 bytes before child boxes (after 8-byte header)
    const width = view.getUint16(avcEntry.dataStart + 24);
    const height = view.getUint16(avcEntry.dataStart + 26);
    if (width === 0 || height === 0) throw new Error("MP4 video track has zero dimensions");
    const avcC = findBox(view, avcEntry.dataStart + 78, avcEntry.end, "avcC");
    if (!avcC || avcC.dataStart + 4 > avcC.end) throw new Error("H.264 entry missing avcC");

    const description = bytes.slice(avcC.dataStart, avcC.end);
    const profile = description[1].toString(16).padStart(2, "0");
    const compat = description[2].toString(16).padStart(2, "0");
    const level = description[3].toString(16).padStart(2, "0");
    const codec = `${avcEntry.type}.${profile}${compat}${level}`;

    // stsz: sample sizes
    const stsz = findBox(view, stbl.dataStart, stbl.end, "stsz");
    if (!stsz || stsz.dataStart + 12 > stsz.end) throw new Error("Video track missing stsz");
    const uniformSize = view.getUint32(stsz.dataStart + 4);
    const sampleCount = view.getUint32(stsz.dataStart + 8);
    if (sampleCount === 0) {
      throw new Error("Fragmented or empty MP4 (sampleCount=0); falling back to Tier-2 <video>");
    }
    const sizes = new Uint32Array(sampleCount);
    if (uniformSize > 0) {
      sizes.fill(uniformSize);
    } else {
      if (stsz.dataStart + 12 + sampleCount * 4 > stsz.end) {
        throw new Error("Truncated stsz sample table");
      }
      for (let i = 0; i < sampleCount; i++) {
        sizes[i] = view.getUint32(stsz.dataStart + 12 + i * 4);
      }
    }

    // stts: sample durations
    const stts = findBox(view, stbl.dataStart, stbl.end, "stts");
    const durations = new Uint32Array(sampleCount);
    if (stts && stts.dataStart + 8 <= stts.end) {
      const entryCount = view.getUint32(stts.dataStart + 4);
      if (stts.dataStart + 8 + entryCount * 8 > stts.end) {
        throw new Error("Truncated stts table");
      }
      let sIdx = 0;
      for (let i = 0; i < entryCount; i++) {
        const cnt = view.getUint32(stts.dataStart + 8 + i * 8);
        const delta = view.getUint32(stts.dataStart + 12 + i * 8);
        for (let k = 0; k < cnt && sIdx < sampleCount; k++) {
          durations[sIdx++] = delta;
        }
      }
    }

    // stco or co64: chunk offsets
    const stco = findBox(view, stbl.dataStart, stbl.end, "stco");
    const co64 = findBox(view, stbl.dataStart, stbl.end, "co64");
    const chunkOffsets: number[] = [];
    if (stco) {
      if (stco.dataStart + 8 > stco.end) throw new Error("Truncated stco box");
      const cnt = view.getUint32(stco.dataStart + 4);
      if (stco.dataStart + 8 + cnt * 4 > stco.end) throw new Error("Truncated stco offsets");
      for (let i = 0; i < cnt; i++) {
        chunkOffsets.push(view.getUint32(stco.dataStart + 8 + i * 4));
      }
    } else if (co64) {
      if (co64.dataStart + 8 > co64.end) throw new Error("Truncated co64 box");
      const cnt = view.getUint32(co64.dataStart + 4);
      if (co64.dataStart + 8 + cnt * 8 > co64.end) throw new Error("Truncated co64 offsets");
      for (let i = 0; i < cnt; i++) {
        const hi = view.getUint32(co64.dataStart + 8 + i * 8);
        const lo = view.getUint32(co64.dataStart + 12 + i * 8);
        chunkOffsets.push(hi * 4294967296 + lo);
      }
    } else {
      throw new Error("Video track missing stco/co64");
    }

    // stsc: sample-to-chunk runs
    const stsc = findBox(view, stbl.dataStart, stbl.end, "stsc");
    if (!stsc || stsc.dataStart + 8 > stsc.end) throw new Error("Video track missing stsc");
    const stscCount = view.getUint32(stsc.dataStart + 4);
    if (stscCount === 0 || stsc.dataStart + 8 + stscCount * 12 > stsc.end) {
      throw new Error("Invalid or empty stsc table");
    }
    const stscEntries: Array<{ firstChunk: number; samplesPerChunk: number }> = [];
    for (let i = 0; i < stscCount; i++) {
      stscEntries.push({
        firstChunk: view.getUint32(stsc.dataStart + 8 + i * 12),
        samplesPerChunk: view.getUint32(stsc.dataStart + 12 + i * 12),
      });
    }
    if (stscEntries[0].firstChunk > 1) {
      throw new Error("Invalid stsc: firstChunk > 1");
    }

    // stss: sync samples (1-based indices). If absent, all samples are keyframes.
    const stss = findBox(view, stbl.dataStart, stbl.end, "stss");
    const keySet = new Set<number>();
    if (stss) {
      if (stss.dataStart + 8 > stss.end) throw new Error("Truncated stss box");
      const cnt = view.getUint32(stss.dataStart + 4);
      if (stss.dataStart + 8 + cnt * 4 > stss.end) throw new Error("Truncated stss entries");
      for (let i = 0; i < cnt; i++) {
        const oneBased = view.getUint32(stss.dataStart + 8 + i * 4);
        if (oneBased >= 1 && oneBased <= sampleCount) {
          keySet.add(oneBased - 1);
        }
      }
    } else {
      for (let i = 0; i < sampleCount; i++) keySet.add(i);
    }

    // Resolve sample byte offsets across chunks in O(C + E)
    const sampleOffsets = new Float64Array(sampleCount);
    let sampleIdx = 0;
    let stscIdx = 0;
    for (let c = 0; c < chunkOffsets.length && sampleIdx < sampleCount; c++) {
      const chunkOneBased = c + 1;
      while (stscIdx + 1 < stscEntries.length && stscEntries[stscIdx + 1].firstChunk <= chunkOneBased) {
        stscIdx++;
      }
      const spc = stscEntries[stscIdx].samplesPerChunk;
      if (spc === 0) throw new Error("Invalid stsc: samplesPerChunk=0");
      let curOff = chunkOffsets[c];
      for (let k = 0; k < spc && sampleIdx < sampleCount; k++) {
        const sz = sizes[sampleIdx];
        if (curOff < 0 || curOff + sz > totalLen) {
          throw new Error(`Sample ${sampleIdx} byte range exceeds MP4 buffer length`);
        }
        sampleOffsets[sampleIdx] = curOff;
        curOff += sz;
        sampleIdx++;
      }
    }
    if (sampleIdx !== sampleCount) {
      throw new Error(`Incomplete MP4 chunk table: resolved ${sampleIdx}/${sampleCount} samples`);
    }

    const samples: Mp4Sample[] = [];
    const keyframeIndices: number[] = [];
    let accTicks = 0;
    for (let i = 0; i < sampleCount; i++) {
      const dur = durations[i] || 1;
      const isKey = keySet.has(i);
      if (isKey) keyframeIndices.push(i);
      samples.push({
        index: i,
        offset: sampleOffsets[i],
        size: sizes[i],
        timestampUs: Math.round((accTicks * 1_000_000) / timescale),
        durationUs: Math.round((dur * 1_000_000) / timescale),
        isKey,
      });
      accTicks += dur;
    }

    if (keyframeIndices.length === 0 || !samples[0].isKey) {
      throw new Error("MP4 stream lacks valid keyframe at sample 0; falling back to Tier-2 <video>");
    }

    const totalSec = accTicks / timescale;
    const fps = totalSec > 0 ? sampleCount / totalSec : 30;

    return { codec, width, height, timescale, fps, description, samples, keyframeIndices };
  }
  throw new Error("MP4 contains no video track");
}
