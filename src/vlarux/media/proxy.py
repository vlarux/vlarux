from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
from PIL import Image

_VIDEO_ID_RE = re.compile(r"^[0-9a-f]{20}$")


@dataclass(frozen=True)
class VideoProbe:
    path: str
    codec: str
    width: int
    height: int
    fps: float
    frame_count: int
    duration_s: float
    pixel_format: str


@dataclass(frozen=True)
class VisualDiffAnalysis:
    frame_count: int
    visual_divergence_curve: list[float]  # [0..1] composite L1 + (1 - SSIM)
    motion_energy_a: list[float]
    motion_energy_b: list[float]
    frozen_ranges_a: list[tuple[int, int]]
    frozen_ranges_b: list[tuple[int, int]]
    rgb_bgr_swap_score: float  # >0.25 strongly suggests R<->B swap between A and B


def probe_video(video_path: str | Path) -> VideoProbe:
    """Inspect video metadata using PyAV (av) — zero Win11 torchcodec DLL crashes."""
    path = Path(video_path)
    if not path.exists():
        raise FileNotFoundError(f"Video file not found: {path}")

    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError(f"No video stream found in {path}")
        stream = container.streams.video[0]
        codec = str(stream.codec_context.name or "unknown")
        width = int(stream.width or 0)
        height = int(stream.height or 0)
        pix_fmt = str(stream.format.name if stream.format else "unknown")
        fps_rate = stream.average_rate or stream.guessed_rate
        fps = float(fps_rate) if fps_rate and float(fps_rate) > 0 else 30.0
        frame_count = int(stream.frames or 0)
        if stream.duration and stream.time_base:
            duration_s = float(stream.duration * stream.time_base)
        elif container.duration:
            duration_s = float(container.duration) / float(av.time_base)
        else:
            duration_s = (frame_count / fps) if frame_count > 0 else 0.0
        if frame_count <= 0:
            # Count packets cheaply without decoding frames
            count = 0
            for packet in container.demux(stream):
                if packet.dts is not None:
                    count += 1
            frame_count = max(count, int(round(duration_s * fps)))
        if duration_s <= 0.0 and frame_count > 0:
            duration_s = frame_count / fps

    return VideoProbe(
        path=str(path),
        codec=codec,
        width=width,
        height=height,
        fps=fps,
        frame_count=frame_count,
        duration_s=duration_s,
        pixel_format=pix_fmt,
    )


def _find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def _unique_tmp_mp4(dst_path: Path) -> Path:
    return dst_path.with_name(
        f"{dst_path.stem}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp.mp4"
    )


def _transcode_via_pyav(
    src_path: Path,
    dst_path: Path,
    from_timestamp: float = 0.0,
    to_timestamp: float | None = None,
    max_width: int | None = None,
    crf: int = 23,
) -> None:
    """Fallback short-GOP H.264 encoder using PyAV when system ffmpeg binary is absent."""
    tmp_path = _unique_tmp_mp4(dst_path)
    try:
        with av.open(str(src_path)) as in_container:
            if not in_container.streams.video:
                raise ValueError(f"No video stream found in {src_path}")
            in_stream = in_container.streams.video[0]
            fps = float(in_stream.average_rate or 30.0)
            start_s = float((in_stream.start_time or 0) * in_stream.time_base) if in_stream.time_base else 0.0
            out_w = max(2, int(in_stream.width) & ~1)
            out_h = max(2, int(in_stream.height) & ~1)
            if max_width and out_w > max_width:
                scale = max_width / float(out_w)
                out_w = max(2, int(round(out_w * scale)) & ~1)
                out_h = max(2, int(round(out_h * scale)) & ~1)
            encoded_frames = 0
            with av.open(str(tmp_path), mode="w", options={"movflags": "+faststart"}) as out_container:
                out_stream = out_container.add_stream("libx264", rate=max(1, int(round(fps))))
                out_stream.width = out_w
                out_stream.height = out_h
                out_stream.pix_fmt = "yuv420p"
                out_stream.options = {
                    "profile": "baseline",
                    "preset": "fast",
                    "crf": str(int(crf)),
                    "g": "10",
                    "keyint_min": "10",
                    "sc_threshold": "0",
                    "bf": "0",
                }
                for frame in in_container.decode(video=0):
                    t = max(0.0, float(frame.time) - start_s) if frame.time is not None else 0.0
                    if from_timestamp > 0.0 and t < from_timestamp - 1e-4:
                        continue
                    if to_timestamp is not None and t > to_timestamp + 1e-4:
                        break
                    rgb = frame.reformat(width=out_w, height=out_h, format="yuv420p")
                    rgb.pts = None
                    encoded_frames += 1
                    for packet in out_stream.encode(rgb):
                        out_container.mux(packet)
                for packet in out_stream.encode():
                    out_container.mux(packet)
            if encoded_frames == 0 or not tmp_path.is_file():
                raise ValueError(
                    f"PyAV proxy transcode produced 0 frames for {src_path} "
                    f"[{from_timestamp}, {to_timestamp}]"
                )
        os.replace(tmp_path, dst_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


class MediaProxyManager:
    """Hash-cached short-GOP Baseline H.264 proxy normalizer & Tier-3 WebP frame server.

    Always outputs `-profile:v baseline -pix_fmt yuv420p -g 10 -bf 0 -movflags +faststart`
    via Python subprocess.run binary I/O (zero PowerShell pipe corruption) so WebCodecs,
    <video> Blob fallback, and single-file static HTML bundles all achieve 100% frame-accurate
    scrubbing with zero black frames and zero AV1 long-GOP freezes.
    """

    def __init__(self, cache_dir: Path | None = None, use_nvenc: bool = False) -> None:
        self.cache_dir = (cache_dir or (Path.home() / ".cache" / "vlarux" / "proxies")).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.use_nvenc = use_nvenc
        self._ffmpeg = _find_ffmpeg()
        self._lock = threading.Lock()
        self._build_locks: dict[str, threading.Lock] = {}
        self._id_to_path: dict[str, Path] = {}
        self._id_to_meta: dict[str, tuple[Path, float, float | None, int | None, int]] = {}

    def _get_key_lock(self, video_id: str) -> threading.Lock:
        with self._lock:
            return self._build_locks.setdefault(video_id, threading.Lock())

    def _cache_key(
        self,
        src_path: Path,
        from_timestamp: float,
        to_timestamp: float | None,
        max_width: int | None,
        crf: int,
    ) -> str:
        st = src_path.stat()
        sig = (
            f"v2|{src_path.resolve()}|{st.st_size}|{st.st_mtime_ns}|"
            f"{from_timestamp:.4f}|{to_timestamp}|{max_width}|{crf}"
        )
        return hashlib.sha256(sig.encode("utf-8")).hexdigest()[:20]

    def register_video(
        self,
        src_path: str | Path,
        from_timestamp: float = 0.0,
        to_timestamp: float | None = None,
        max_width: int | None = None,
        crf: int = 23,
    ) -> str:
        path = Path(src_path).resolve()
        video_id = self._cache_key(path, from_timestamp, to_timestamp, max_width, crf)
        proxy_path = self.cache_dir / f"{video_id}.mp4"
        with self._lock:
            self._id_to_meta[video_id] = (path, from_timestamp, to_timestamp, max_width, crf)
            if proxy_path.exists() and proxy_path.stat().st_size > 1024:
                self._id_to_path[video_id] = proxy_path
        return video_id

    def get_or_build_proxy(
        self,
        src_path: str | Path,
        from_timestamp: float = 0.0,
        to_timestamp: float | None = None,
        max_width: int | None = None,
        crf: int = 23,
    ) -> tuple[str, Path]:
        path = Path(src_path).resolve()
        video_id = self._cache_key(path, from_timestamp, to_timestamp, max_width, crf)
        proxy_path = self.cache_dir / f"{video_id}.mp4"
        with self._lock:
            self._id_to_meta[video_id] = (path, from_timestamp, to_timestamp, max_width, crf)
            if proxy_path.exists() and proxy_path.stat().st_size > 1024:
                self._id_to_path[video_id] = proxy_path
                return video_id, proxy_path

        # Serialize concurrent transcodes for the same video_id so parallel HTTP requests never collide
        with self._get_key_lock(video_id):
            if proxy_path.exists() and proxy_path.stat().st_size > 1024:
                with self._lock:
                    self._id_to_path[video_id] = proxy_path
                return video_id, proxy_path
            self._transcode_proxy(
                src_path=path,
                dst_path=proxy_path,
                from_timestamp=from_timestamp,
                to_timestamp=to_timestamp,
                max_width=max_width,
                crf=crf,
            )
            with self._lock:
                self._id_to_path[video_id] = proxy_path
        return video_id, proxy_path

    def resolve_proxy_path(self, video_id: str) -> Path:
        if not _VIDEO_ID_RE.fullmatch(video_id):
            raise FileNotFoundError(f"Invalid video proxy id: {video_id}")
        with self._lock:
            existing = self._id_to_path.get(video_id)
            if existing is not None and existing.exists():
                return existing
            meta = self._id_to_meta.get(video_id)
        if meta is not None:
            src, fts, tts, mw, crf = meta
            _, built = self.get_or_build_proxy(
                src,
                from_timestamp=fts,
                to_timestamp=tts,
                max_width=mw,
                crf=crf,
            )
            return built
        # Restrict resolution strictly to video_ids registered in this session (prevents cross-session probing)
        raise FileNotFoundError(f"Unknown video proxy id: {video_id}")

    def _transcode_proxy(
        self,
        src_path: Path,
        dst_path: Path,
        from_timestamp: float = 0.0,
        to_timestamp: float | None = None,
        max_width: int | None = None,
        crf: int = 23,
    ) -> None:
        if not self._ffmpeg:
            _transcode_via_pyav(src_path, dst_path, from_timestamp, to_timestamp, max_width, crf=crf)
            return

        tmp_path = _unique_tmp_mp4(dst_path)
        cmd: list[str] = [self._ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        if from_timestamp > 0.0:
            cmd.extend(["-ss", f"{from_timestamp:.6f}"])
        cmd.extend(["-i", str(src_path)])
        if to_timestamp is not None and to_timestamp > from_timestamp:
            cmd.extend(["-t", f"{to_timestamp - from_timestamp:.6f}"])

        vf_parts: list[str] = []
        if max_width is not None:
            vf_parts.append(f"scale='min({max_width},iw)':-2")
        else:
            vf_parts.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
        cmd.extend(["-vf", ",".join(vf_parts)])
        cmd.extend(["-an"])  # Robotics eval cameras have no audio track

        with self._lock:
            use_nvenc = self.use_nvenc

        if use_nvenc:
            cmd.extend(
                [
                    "-c:v",
                    "h264_nvenc",
                    "-profile:v",
                    "baseline",
                    "-preset",
                    "p4",
                    "-cq",
                    str(crf),
                    "-pix_fmt",
                    "yuv420p",
                    "-g",
                    "10",
                    "-bf",
                    "0",
                    "-no-scenecut",
                    "1",
                    "-movflags",
                    "+faststart",
                    str(tmp_path),
                ]
            )
        else:
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-profile:v",
                    "baseline",
                    "-level",
                    "3.0",
                    "-preset",
                    "fast",
                    "-crf",
                    str(crf),
                    "-pix_fmt",
                    "yuv420p",
                    "-g",
                    "10",
                    "-keyint_min",
                    "10",
                    "-sc_threshold",
                    "0",
                    "-bf",
                    "0",
                    "-movflags",
                    "+faststart",
                    str(tmp_path),
                ]
            )

        try:
            res = subprocess.run(cmd, capture_output=True, check=False)
            if res.returncode != 0:
                tmp_path.unlink(missing_ok=True)
                if use_nvenc:
                    # Retry safely on libx264 if NVENC unavailable
                    with self._lock:
                        self.use_nvenc = False
                    self._transcode_proxy(src_path, dst_path, from_timestamp, to_timestamp, max_width, crf)
                    return
                stderr = res.stderr.decode("utf-8", errors="replace")
                raise RuntimeError(f"FFmpeg proxy transcode failed for {src_path}: {stderr}")
            os.replace(tmp_path, dst_path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise


def extract_frame_webp(video_path: Path, frame_index: int, quality: int = 82) -> bytes:
    """Tier-3 universal fallback: decode exact frame_index via PyAV and encode as WebP."""
    if frame_index < 0 or frame_index > 10_000_000:
        raise ValueError(f"Frame index out of valid range: {frame_index}")
    target = frame_index
    with av.open(str(video_path)) as container:
        if not container.streams.video:
            raise ValueError(f"No video stream found in {video_path}")
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 30.0)
        start_ts = int(stream.start_time or 0)
        start_s = float(start_ts * stream.time_base) if stream.time_base else 0.0
        # Clamp seek target within stream duration when known to prevent int64/FFmpeg seek errors
        seeked = False
        if target > 12 and stream.time_base:
            rel_seek_s = max(0.0, (target - 12) / fps)
            if stream.duration is not None and stream.duration > 0:
                dur_s = float(stream.duration * stream.time_base)
                rel_seek_s = min(rel_seek_s, max(0.0, dur_s - 0.05))
            seek_ts = start_ts + int(rel_seek_s / float(stream.time_base))
            try:
                container.seek(seek_ts, stream=stream, backward=True, any_frame=False)
                seeked = True
            except av.FFmpegError:
                seeked = False

        best_arr: np.ndarray | None = None
        fallback_from_zero = False
        for decoded_idx, frame in enumerate(container.decode(video=0)):
            if frame.time is not None:
                est_idx = int(round(max(0.0, float(frame.time) - start_s) * fps))
            elif seeked:
                # Missing PTS after seek: fall back cleanly to sequential decode from frame 0
                fallback_from_zero = True
                break
            else:
                est_idx = decoded_idx
            best_arr = frame.to_ndarray(format="rgb24")
            if est_idx >= target:
                break

        if fallback_from_zero:
            container.seek(start_ts, stream=stream, backward=True, any_frame=False)
            for decoded_idx, frame in enumerate(container.decode(video=0)):
                best_arr = frame.to_ndarray(format="rgb24")
                if decoded_idx >= target:
                    break

    if best_arr is None:
        raise ValueError(f"Could not decode frame {frame_index} from {video_path}")

    buf = io.BytesIO()
    Image.fromarray(best_arr).save(buf, format="WEBP", quality=quality)
    return buf.getvalue()


def _decode_thumbnails(
    video_path: Path,
    from_timestamp: float = 0.0,
    to_timestamp: float | None = None,
    size: tuple[int, int] = (96, 72),
    max_frames: int = 1200,
) -> np.ndarray:
    """Decode lightweight RGB thumbnails [T, H, W, 3] float32 in [0, 1] via PyAV."""
    frames: list[np.ndarray] = []
    with av.open(str(video_path)) as container:
        if not container.streams.video:
            raise ValueError(f"No video stream found in {video_path}")
        stream = container.streams.video[0]
        start_ts = int(stream.start_time or 0)
        start_s = float(start_ts * stream.time_base) if stream.time_base else 0.0
        if from_timestamp > 0.0 and stream.time_base:
            seek_ts = start_ts + int(from_timestamp / float(stream.time_base))
            container.seek(seek_ts, stream=stream, backward=True, any_frame=False)
        for frame in container.decode(video=0):
            t = max(0.0, float(frame.time) - start_s) if frame.time is not None else 0.0
            if from_timestamp > 0.0 and t < from_timestamp - 1e-3:
                continue
            if to_timestamp is not None and t > to_timestamp + 1e-3:
                break
            small = frame.reformat(width=size[0], height=size[1], format="rgb24")
            frames.append(small.to_ndarray())
            if len(frames) >= max_frames:
                break
    if not frames:
        return np.zeros((0, size[1], size[0], 3), dtype=np.float32)
    return np.stack(frames, axis=0).astype(np.float32) / 255.0


def _compute_motion_energy(frames: np.ndarray) -> tuple[list[float], list[tuple[int, int]]]:
    if len(frames) == 0:
        return [], []
    if len(frames) == 1:
        return [0.0], []
    diffs = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2, 3))
    energy = [0.0] + [float(x) for x in diffs]

    # Detect frozen camera runs (>= 15 consecutive frames with near-zero pixel delta)
    frozen: list[tuple[int, int]] = []
    start: int | None = None
    for idx, val in enumerate(energy):
        if idx > 0 and val < 1e-4:
            if start is None:
                start = idx
        else:
            if start is not None and idx - start >= 15:
                frozen.append((start, idx - 1))
            start = None
    if start is not None and len(energy) - start >= 15:
        frozen.append((start, len(energy) - 1))
    return energy, frozen


def _frame_ssim_dissimilarity(a: np.ndarray, b: np.ndarray) -> float:
    """Fast global-luma + chroma structural dissimilarity (1 - SSIM) in [0, 1]."""
    c1 = 0.01**2
    c2 = 0.03**2
    mu_a = float(np.mean(a))
    mu_b = float(np.mean(b))
    var_a = float(np.var(a))
    var_b = float(np.var(b))
    cov_ab = float(np.mean((a - mu_a) * (b - mu_b)))
    num = (2.0 * mu_a * mu_b + c1) * (2.0 * cov_ab + c2)
    den = (mu_a * mu_a + mu_b * mu_b + c1) * (var_a + var_b + c2)
    ssim = num / den if den > 1e-12 else 1.0
    return float(max(0.0, min(1.0, (1.0 - ssim) * 0.5)))


def analyze_video_pair_visual(
    video_a: Path,
    video_b: Path,
    from_ts_a: float = 0.0,
    to_ts_a: float | None = None,
    from_ts_b: float = 0.0,
    to_ts_b: float | None = None,
) -> VisualDiffAnalysis:
    """Compute Tier-0A Visual Divergence (L1 + 1-SSIM), Motion Energy, Frozen-Cam & RGB/BGR swap score."""
    frames_a = _decode_thumbnails(video_a, from_ts_a, to_ts_a)
    frames_b = _decode_thumbnails(video_b, from_ts_b, to_ts_b)

    energy_a, frozen_a = _compute_motion_energy(frames_a)
    energy_b, frozen_b = _compute_motion_energy(frames_b)

    n = min(len(frames_a), len(frames_b))
    if n == 0:
        return VisualDiffAnalysis(
            frame_count=max(len(frames_a), len(frames_b)),
            visual_divergence_curve=[],
            motion_energy_a=energy_a,
            motion_energy_b=energy_b,
            frozen_ranges_a=frozen_a,
            frozen_ranges_b=frozen_b,
            rgb_bgr_swap_score=0.0,
        )

    div_curve: list[float] = []
    for i in range(n):
        l1 = float(np.mean(np.abs(frames_a[i] - frames_b[i])))
        dssim = _frame_ssim_dissimilarity(frames_a[i], frames_b[i])
        div_curve.append(round(min(1.0, 0.65 * l1 * 3.0 + 0.35 * dssim * 2.0), 5))

    # RGB <-> BGR channel swap detector on first 10 frames:
    # Compare L1(A_rgb, B_rgb) vs L1(A_rgb, B_bgr). If swapping R<->B sharply drops error
    # AND chroma difference between R and B is non-trivial, flag potential BGR swap!
    sample_n = min(10, n)
    fa = frames_a[:sample_n]
    fb = frames_b[:sample_n]
    err_normal = float(np.mean(np.abs(fa - fb)))
    err_swapped = float(np.mean(np.abs(fa - fb[..., ::-1])))
    rb_chroma = float(np.mean(np.abs(fa[..., 0] - fa[..., 2])))
    if err_normal > 0.015 and rb_chroma > 0.015 and err_swapped < err_normal * 0.55:
        swap_score = min(1.0, (err_normal - err_swapped) / max(err_normal, 1e-6))
    else:
        swap_score = 0.0

    return VisualDiffAnalysis(
        frame_count=max(len(frames_a), len(frames_b)),
        visual_divergence_curve=div_curve,
        motion_energy_a=energy_a,
        motion_energy_b=energy_b,
        frozen_ranges_a=frozen_a,
        frozen_ranges_b=frozen_b,
        rgb_bgr_swap_score=round(swap_score, 4),
    )
