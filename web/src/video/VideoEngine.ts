/**
 * 3-Tier Zero-Black-Frame, Zero-Taint Video Frame Engine for `vlarux`:
 *
 * - Tier 1 (`webcodecs`): Reusable WebCodecs `VideoDecoder` + zero-dep ISOBMFF `stbl`/`avcC`
 *   parser + reference-counted 32-frame `ImageBitmap` LRU cache (`LeasedFrame`) so active
 *   callers NEVER encounter detached/closed `ImageBitmap`s or leaked `VideoFrame` GPU surfaces.
 * - Tier 2 (`video_blob`): Automatic fallback on plain LAN HTTP (`isSecureContext === false`),
 *   unsupported codec configs, or Safari/Firefox edge cases. Mounts an offscreen `<video>`
 *   backed by a `Blob` URL (zero `file://` Canvas2D taint!), seeks with `rVFC` + timeout, and
 *   captures via scratch `<canvas>` -> `createImageBitmap` for WebKit reliability.
 * - Tier 3 (`pyav_webp`): Server-side `/api/videos/{id}/frame/{idx}.webp` safety net.
 */

import type { VideoEngineTier } from "../types";
import { parseMp4AvcTrack, type ParsedMp4VideoTrack } from "./isobmff";

const LRU_MAX_FRAMES = 32;
const MAX_POOL_SOURCES = 12;

export interface LeasedFrame {
  bmp: ImageBitmap;
  release: () => void;
}

interface CacheEntry {
  bmp: ImageBitmap;
  leases: number;
  evicted: boolean;
}

// Fast lookup table for chunked base64 decoding without holding intermediate full-file binary strings
const B64_LOOKUP = new Uint8Array(128).fill(255);
{
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  for (let i = 0; i < chars.length; i++) {
    B64_LOOKUP[chars.charCodeAt(i)] = i;
  }
}

async function base64ToUint8ArrayAsync(b64: string): Promise<Uint8Array> {
  // Use native Uint8Array.fromBase64 when available (modern Chromium/Safari/Firefox)
  const nativeFromB64 = (Uint8Array as unknown as { fromBase64?: (s: string) => Uint8Array })
    .fromBase64;
  if (typeof nativeFromB64 === "function") {
    return nativeFromB64(b64);
  }
  const len = b64.length;
  let pad = 0;
  if (len >= 2 && b64.charCodeAt(len - 1) === 61) pad++;
  if (len >= 2 && b64.charCodeAt(len - 2) === 61) pad++;
  const outLen = Math.max(0, ((len * 3) >> 2) - pad);
  const out = new Uint8Array(outLen);

  let o = 0;
  const CHUNK_CHARS = 262144; // 256 KB per tick to keep UI responsive on large bundles
  for (let start = 0; start < len; start += CHUNK_CHARS) {
    const end = Math.min(len, start + CHUNK_CHARS);
    for (let i = start; i < end; i += 4) {
      const a = B64_LOOKUP[b64.charCodeAt(i) & 127];
      const b = B64_LOOKUP[b64.charCodeAt(i + 1) & 127];
      const c = i + 2 < len ? B64_LOOKUP[b64.charCodeAt(i + 2) & 127] : 255;
      const d = i + 3 < len ? B64_LOOKUP[b64.charCodeAt(i + 3) & 127] : 255;
      if (o < outLen) out[o++] = (a << 2) | (b >> 4);
      if (c !== 255 && o < outLen) out[o++] = ((b & 15) << 4) | (c >> 2);
      if (d !== 255 && o < outLen) out[o++] = ((c & 3) << 6) | d;
    }
    if (end < len) {
      await new Promise<void>((r) => setTimeout(r, 0));
    }
  }
  return out;
}

export class VideoFrameSource {
  readonly videoId: string;
  private tier: VideoEngineTier = "webcodecs";
  private readyPromise: Promise<void> | null = null;
  private rawBytes: Uint8Array | null = null;
  private parsed: ParsedMp4VideoTrack | null = null;
  private decoder: VideoDecoder | null = null;
  private pendingFrames: Array<{ tsUs: number; frame: VideoFrame }> = [];
  private decodeErr: Error | null = null;
  private activeKeepRange: [number, number] | null = null;
  private activeTsToIndex: Map<number, number> = new Map();

  private blobUrl: string | null = null;
  private videoEl: HTMLVideoElement | null = null;
  private captureCanvas: HTMLCanvasElement | null = null;
  private fpsFallback: number;
  private frameCountFallback: number;
  private readonly baseApiUrl: string | null;
  private embeddedB64: string | null;

  // Reference-counted 32-frame ImageBitmap LRU cache
  private readonly cache = new Map<number, CacheEntry>();
  private decodeChain: Promise<void> = Promise.resolve();
  private initialized = false;
  private disposed = false;

  constructor(opts: {
    videoId: string;
    fps: number;
    frameCount: number;
    baseApiUrl?: string | null;
    embeddedB64?: string | null;
  }) {
    this.videoId = opts.videoId;
    this.fpsFallback = opts.fps || 30;
    this.frameCountFallback = Math.max(1, opts.frameCount || 1);
    this.baseApiUrl = opts.baseApiUrl ?? null;
    this.embeddedB64 = opts.embeddedB64 ?? null;
  }

  get activeTier(): VideoEngineTier {
    return this.tier;
  }

  get frameCount(): number {
    return this.parsed ? this.parsed.samples.length : this.frameCountFallback;
  }

  get fps(): number {
    return this.parsed ? this.parsed.fps : this.fpsFallback;
  }

  async ensureReady(): Promise<void> {
    if (this.disposed) return;
    if (!this.readyPromise) {
      this.readyPromise = this.initialize().catch((err) => {
        // Reset cached rejection so transient errors can recover cleanly
        this.readyPromise = null;
        throw err;
      });
    }
    return this.readyPromise;
  }

  private closeDecoder(): void {
    if (this.decoder && this.decoder.state !== "closed") {
      try {
        this.decoder.close();
      } catch {
        // ignore close errors
      }
    }
    this.decoder = null;
  }

  private async initialize(): Promise<void> {
    try {
      if (!this.rawBytes) {
        if (this.embeddedB64) {
          const b64 = this.embeddedB64;
          const decoded = await base64ToUint8ArrayAsync(b64);
          if (this.disposed) return;
          this.rawBytes = decoded;
          // Release retained base64 string immediately to cut offline bundle RAM footprint
          this.embeddedB64 = null;
        } else if (this.baseApiUrl !== null) {
          const resp = await fetch(`${this.baseApiUrl}/api/videos/${this.videoId}.mp4`);
          if (!resp.ok) throw new Error(`HTTP ${resp.status} loading video ${this.videoId}`);
          const buf = new Uint8Array(await resp.arrayBuffer());
          if (this.disposed) return;
          this.rawBytes = buf;
        } else {
          throw new Error(`No video source configured for ${this.videoId}`);
        }
      }

      // Attempt Tier 1: WebCodecs VideoDecoder (requires SecureContext + H.264 support)
      const canWebCodecs =
        typeof window !== "undefined" &&
        window.isSecureContext &&
        typeof window.VideoDecoder !== "undefined" &&
        typeof window.EncodedVideoChunk !== "undefined";

      if (canWebCodecs && this.rawBytes) {
        try {
          const track = parseMp4AvcTrack(this.rawBytes);
          const cfg: VideoDecoderConfig = {
            codec: track.codec,
            codedWidth: track.width,
            codedHeight: track.height,
            description: track.description,
            optimizeForLatency: true,
          };
          const support = await VideoDecoder.isConfigSupported(cfg);
          if (this.disposed) return;
          if (support.supported) {
            this.parsed = track;
            this.tier = "webcodecs";
            this.initialized = true;
            return;
          }
        } catch {
          // Fall through seamlessly to Tier 2 Blob <video>
        }
      }

      // Attempt Tier 2: Blob URL + attached offscreen <video> + rVFC
      await this.initBlobVideo();
      if (this.disposed) return;
      this.tier = "video_blob";
      this.initialized = true;
    } catch {
      if (this.disposed) return;
      // Ultimate Tier 3: Server-side PyAV WebP frame endpoint
      if (this.baseApiUrl !== null) {
        this.tier = "pyav_webp";
        this.initialized = true;
      } else {
        throw new Error(`All video playback tiers failed for ${this.videoId}`);
      }
    }
  }

  private cleanupVideoElement(v: HTMLVideoElement | null, url: string | null): void {
    if (v) {
      try {
        v.pause();
        v.removeAttribute("src");
        v.load();
      } catch {
        // ignore teardown errors
      }
      if (v.parentNode) {
        v.parentNode.removeChild(v);
      }
    }
    if (url) {
      URL.revokeObjectURL(url);
    }
  }

  private async initBlobVideo(): Promise<void> {
    if (!this.rawBytes || this.disposed) throw new Error("Missing bytes for Blob video");
    // Pass rawBytes directly without redundant full-buffer copy
    const blob = new Blob([this.rawBytes as BlobPart], { type: "video/mp4" });
    const url = URL.createObjectURL(blob);
    const v = document.createElement("video");
    v.muted = true;
    v.playsInline = true;
    v.preload = "auto";
    // Attach offscreen in DOM so Safari/WebKit never stalls detached media elements
    v.style.position = "fixed";
    v.style.left = "-9999px";
    v.style.top = "-9999px";
    v.style.width = "1px";
    v.style.height = "1px";
    v.style.opacity = "0";
    v.style.pointerEvents = "none";
    v.setAttribute("aria-hidden", "true");
    document.body.appendChild(v);
    v.src = url;

    try {
      await new Promise<void>((resolve, reject) => {
        let done = false;
        const timer = window.setTimeout(() => {
          if (done) return;
          done = true;
          cleanupListeners();
          reject(new Error("Timed out loading Blob MP4 in HTMLVideoElement"));
        }, 5000);
        const cleanupListeners = () => {
          window.clearTimeout(timer);
          v.removeEventListener("loadeddata", onReady);
          v.removeEventListener("canplay", onReady);
          v.removeEventListener("error", onErr);
        };
        const onReady = () => {
          if (done) return;
          done = true;
          cleanupListeners();
          resolve();
        };
        const onErr = () => {
          if (done) return;
          done = true;
          cleanupListeners();
          reject(new Error("HTMLVideoElement failed to load Blob MP4"));
        };
        v.addEventListener("loadeddata", onReady);
        v.addEventListener("canplay", onReady);
        v.addEventListener("error", onErr);
        v.load();
      });
    } catch (err) {
      this.cleanupVideoElement(v, url);
      throw err;
    }

    if (this.disposed) {
      this.cleanupVideoElement(v, url);
      return;
    }
    this.cleanupVideoElement(this.videoEl, this.blobUrl);
    this.blobUrl = url;
    this.videoEl = v;
  }

  private evictEntry(entry: CacheEntry): void {
    entry.evicted = true;
    if (entry.leases <= 0) {
      entry.bmp.close();
    }
  }

  private putCache(idx: number, bmp: ImageBitmap): void {
    if (this.disposed) {
      bmp.close();
      return;
    }
    const existing = this.cache.get(idx);
    if (existing) {
      this.cache.delete(idx);
      this.evictEntry(existing);
    }
    this.cache.set(idx, { bmp, leases: 0, evicted: false });
    while (this.cache.size > LRU_MAX_FRAMES) {
      const oldestKey = this.cache.keys().next().value;
      if (oldestKey === undefined) break;
      const oldEntry = this.cache.get(oldestKey);
      this.cache.delete(oldestKey);
      if (oldEntry) this.evictEntry(oldEntry);
    }
  }

  private acquireCached(idx: number): LeasedFrame | null {
    const entry = this.cache.get(idx);
    if (!entry || entry.evicted) return null;
    // Touch LRU order
    this.cache.delete(idx);
    this.cache.set(idx, entry);
    entry.leases += 1;
    let released = false;
    return {
      bmp: entry.bmp,
      release: () => {
        if (released) return;
        released = true;
        entry.leases = Math.max(0, entry.leases - 1);
        if (entry.evicted && entry.leases === 0) {
          entry.bmp.close();
        }
      },
    };
  }

  async getFrame(rawIndex: number, signal?: AbortSignal): Promise<LeasedFrame | null> {
    if (this.disposed || signal?.aborted) return null;

    if (this.initialized) {
      const fastMax = Math.max(0, this.frameCount - 1);
      const fastIdx = Math.max(0, Math.min(fastMax, Math.round(rawIndex)));
      const fastHit = this.acquireCached(fastIdx);
      if (fastHit) return fastHit;
    }

    await this.ensureReady();
    if (this.disposed || signal?.aborted) return null;

    const maxIdx = Math.max(0, this.frameCount - 1);
    const idx = Math.max(0, Math.min(maxIdx, Math.round(rawIndex)));

    const hit = this.acquireCached(idx);
    if (hit) return hit;

    const outcome: { lease: LeasedFrame | null; err: Error | null } = { lease: null, err: null };
    const run = async () => {
      // Coalesce aborted scrub requests immediately without decoding obsolete GOPs,
      // while allowing concurrent callers sharing the same source (self-diff / asymmetric cams).
      if (this.disposed || signal?.aborted) return;
      const hitAfterWait = this.acquireCached(idx);
      if (hitAfterWait) {
        outcome.lease = hitAfterWait;
        return;
      }
      if (this.tier === "webcodecs") {
        try {
          outcome.lease = await this.decodeGopWebCodecs(idx);
          return;
        } catch {
          if (this.disposed) return;
          // Release broken WebCodecs decoder before degrading Tier 1 -> Tier 2 -> Tier 3
          this.closeDecoder();
          if (!this.videoEl && this.rawBytes) {
            try {
              await this.initBlobVideo();
            } catch {
              // Fall through to Tier 3 if available
            }
          }
          if (this.disposed) return;
          if (this.videoEl) {
            this.tier = "video_blob";
          } else if (this.baseApiUrl !== null) {
            this.tier = "pyav_webp";
          } else {
            outcome.err = new Error(`Video decode failed for ${this.videoId}`);
            return;
          }
        }
      }
      if (this.tier === "video_blob") {
        try {
          outcome.lease = await this.decodeFrameVideoBlob(idx);
          return;
        } catch (err) {
          if (this.disposed) return;
          if (this.baseApiUrl !== null) {
            this.cleanupVideoElement(this.videoEl, this.blobUrl);
            this.videoEl = null;
            this.blobUrl = null;
            this.tier = "pyav_webp";
          } else {
            outcome.err = err instanceof Error ? err : new Error(String(err));
            return;
          }
        }
      }
      if (this.tier === "pyav_webp" && this.baseApiUrl !== null) {
        outcome.lease = await this.decodeFramePyavWebp(idx);
      }
    };

    const next = this.decodeChain.then(run, run);
    this.decodeChain = next;
    await next;
    if (this.disposed || signal?.aborted) {
      outcome.lease?.release();
      return null;
    }
    if (outcome.err) throw outcome.err;
    return outcome.lease;
  }

  private ensureDecoder(): VideoDecoder {
    if (!this.decoder || this.decoder.state === "closed") {
      this.decoder = new VideoDecoder({
        output: (frame) => {
          if (this.disposed) {
            frame.close();
            return;
          }
          // For long GOPs (>16 frames), discard frames far outside the target window immediately
          if (this.activeKeepRange) {
            const idx = this.activeTsToIndex.get(frame.timestamp);
            if (idx !== undefined && (idx < this.activeKeepRange[0] || idx > this.activeKeepRange[1])) {
              frame.close();
              return;
            }
          }
          this.pendingFrames.push({ tsUs: frame.timestamp, frame });
        },
        error: (err) => {
          this.decodeErr = err;
        },
      });
    }
    return this.decoder;
  }

  private async decodeGopWebCodecs(targetIdx: number): Promise<LeasedFrame | null> {
    if (!this.parsed || !this.rawBytes || this.disposed) return null;
    const { samples, keyframeIndices, codec, width, height, description } = this.parsed;

    // Locate preceding sync/keyframe sample (at most 10 frames back on our -g 10 proxy!)
    let keyIdx = 0;
    for (let i = keyframeIndices.length - 1; i >= 0; i--) {
      if (keyframeIndices[i] <= targetIdx) {
        keyIdx = keyframeIndices[i];
        break;
      }
    }
    let nextKeyIdx = samples.length;
    for (let i = 0; i < keyframeIndices.length; i++) {
      if (keyframeIndices[i] > keyIdx) {
        nextKeyIdx = keyframeIndices[i];
        break;
      }
    }
    const endIdx = Math.min(samples.length - 1, Math.max(targetIdx, Math.min(nextKeyIdx - 1, keyIdx + 9)));

    const dec = this.ensureDecoder();
    this.pendingFrames = [];
    this.decodeErr = null;
    this.activeTsToIndex = new Map();
    const gopLen = endIdx - keyIdx + 1;
    this.activeKeepRange =
      gopLen > 16 ? [Math.max(keyIdx, targetIdx - 4), Math.min(endIdx, targetIdx + 4)] : null;

    try {
      if (dec.state === "configured") {
        dec.reset();
      }
      dec.configure({
        codec,
        codedWidth: width,
        codedHeight: height,
        description,
        optimizeForLatency: true,
      });

      for (let i = keyIdx; i <= endIdx; i++) {
        const s = samples[i];
        this.activeTsToIndex.set(s.timestampUs, i);
        const chunkData = this.rawBytes.subarray(s.offset, s.offset + s.size);
        dec.decode(
          new EncodedVideoChunk({
            type: s.isKey ? "key" : "delta",
            timestamp: s.timestampUs,
            duration: s.durationUs,
            data: chunkData,
          }),
        );
      }

      await dec.flush();
      if (this.decodeErr) {
        throw this.decodeErr;
      }

      // Convert decoded VideoFrames into cached ImageBitmaps; skip frames already in cache!
      for (let j = 0; j < this.pendingFrames.length; j++) {
        const item = this.pendingFrames[j];
        const mappedIdx = this.activeTsToIndex.get(item.tsUs) ?? keyIdx + j;
        if (this.disposed) continue;
        if (this.cache.has(mappedIdx)) {
          // Already cached: touch LRU order without replacing/closing an in-use ImageBitmap!
          const existing = this.cache.get(mappedIdx);
          if (existing && !existing.evicted) {
            this.cache.delete(mappedIdx);
            this.cache.set(mappedIdx, existing);
          }
          continue;
        }
        const bmp = await createImageBitmap(item.frame);
        this.putCache(mappedIdx, bmp);
      }
    } finally {
      // Unconditionally close EVERY decoded VideoFrame even if flush() or createImageBitmap() threw!
      for (const item of this.pendingFrames) {
        try {
          item.frame.close();
        } catch {
          // ignore already-closed frames
        }
      }
      this.pendingFrames = [];
      this.activeKeepRange = null;
    }

    return this.acquireCached(targetIdx);
  }

  private async decodeFrameVideoBlob(idx: number): Promise<LeasedFrame | null> {
    const v = this.videoEl;
    if (!v || this.disposed) return null;
    const rawTarget = (idx + 0.5) / Math.max(this.fps, 1);
    const targetSec = Number.isFinite(v.duration) && v.duration > 0
      ? Math.min(Math.max(0, v.duration - 0.001), rawTarget)
      : Math.max(0, rawTarget);

    await new Promise<void>((resolve) => {
      let settled = false;
      let rvfcTimer: number | null = null;
      let seekTimer: number | null = null;
      const done = () => {
        if (settled) return;
        settled = true;
        v.removeEventListener("seeked", onSeeked);
        if (rvfcTimer !== null) window.clearTimeout(rvfcTimer);
        if (seekTimer !== null) window.clearTimeout(seekTimer);
        resolve();
      };
      const onSeeked = () => {
        v.removeEventListener("seeked", onSeeked);
        const rVfc = (v as HTMLVideoElement & {
          requestVideoFrameCallback?: (cb: () => void) => number;
        }).requestVideoFrameCallback;
        if (typeof rVfc === "function") {
          rVfc.call(v, done);
          rvfcTimer = window.setTimeout(done, 60);
        } else {
          requestAnimationFrame(done);
        }
      };
      if (Math.abs(v.currentTime - targetSec) < 0.0005) {
        requestAnimationFrame(done);
        return;
      }
      v.addEventListener("seeked", onSeeked);
      v.currentTime = targetSec;
      seekTimer = window.setTimeout(done, 350);
    });

    if (this.disposed) return null;
    // Draw onto scratch <canvas> first for reliable Safari/WebKit ImageBitmap creation
    const vw = v.videoWidth || 320;
    const vh = v.videoHeight || 240;
    if (!this.captureCanvas) {
      this.captureCanvas = document.createElement("canvas");
    }
    if (this.captureCanvas.width !== vw || this.captureCanvas.height !== vh) {
      this.captureCanvas.width = vw;
      this.captureCanvas.height = vh;
    }
    const cctx = this.captureCanvas.getContext("2d");
    let bmp: ImageBitmap;
    if (cctx) {
      cctx.drawImage(v, 0, 0, vw, vh);
      bmp = await createImageBitmap(this.captureCanvas);
    } else {
      bmp = await createImageBitmap(v);
    }
    this.putCache(idx, bmp);
    return this.acquireCached(idx);
  }

  private async decodeFramePyavWebp(idx: number): Promise<LeasedFrame | null> {
    if (this.baseApiUrl === null || this.disposed) return null;
    const resp = await fetch(`${this.baseApiUrl}/api/videos/${this.videoId}/frame/${idx}.webp`);
    if (this.disposed) return null;
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status} loading frame ${idx} for ${this.videoId}`);
    }
    const blob = await resp.blob();
    if (this.disposed) return null;
    const bmp = await createImageBitmap(blob);
    this.putCache(idx, bmp);
    return this.acquireCached(idx);
  }

  dispose(): void {
    this.disposed = true;
    for (const entry of this.cache.values()) {
      this.evictEntry(entry);
    }
    this.cache.clear();
    for (const item of this.pendingFrames) {
      try {
        item.frame.close();
      } catch {
        // ignore
      }
    }
    this.pendingFrames = [];
    this.closeDecoder();
    this.cleanupVideoElement(this.videoEl, this.blobUrl);
    this.videoEl = null;
    this.blobUrl = null;
    this.captureCanvas = null;
    this.rawBytes = null;
    this.embeddedB64 = null;
  }
}

export class VideoPool {
  private readonly sources = new Map<string, VideoFrameSource>();

  getSource(opts: {
    videoId: string;
    fps: number;
    frameCount: number;
    baseApiUrl?: string | null;
    embeddedB64?: string | null;
  }): VideoFrameSource {
    const existing = this.sources.get(opts.videoId);
    if (existing) {
      // Touch LRU order
      this.sources.delete(opts.videoId);
      this.sources.set(opts.videoId, existing);
      return existing;
    }
    const src = new VideoFrameSource(opts);
    this.sources.set(opts.videoId, src);
    while (this.sources.size > MAX_POOL_SOURCES) {
      const oldestKey = this.sources.keys().next().value;
      if (oldestKey === undefined) break;
      const oldest = this.sources.get(oldestKey);
      this.sources.delete(oldestKey);
      oldest?.dispose();
    }
    return src;
  }

  disposeAll(): void {
    for (const src of this.sources.values()) {
      src.dispose();
    }
    this.sources.clear();
  }
}
