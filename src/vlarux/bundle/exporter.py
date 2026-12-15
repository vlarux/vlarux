from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vlarux.adapters.base import sanitize_json_value
from vlarux.ir.models import ComparisonReport, EpisodePairSummary, EpisodeRecord, EpisodeTelemetry
from vlarux.media.proxy import MediaProxyManager


@dataclass(frozen=True)
class BundleResult:
    output_path: Path
    size_bytes: int
    episodes_included: int
    videos_embedded: int
    warnings: list[str]


def _static_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "static"


def _escape_script_json(raw_json: str) -> str:
    """Prevent accidental `</script>` or `<!--` sequences inside inline HTML <script> payloads."""
    return raw_json.replace("</", "<\\/").replace("<!--", "<\\!--")


def _escape_inline_js(js: str) -> str:
    """Escape case-insensitive `</script` and HTML comment openers inside inline `<script>`."""
    return re.sub(r"(?i)</script", r"<\\/script", js).replace("<!--", "<\\!--")


def _escape_inline_css(css: str) -> str:
    """Escape case-insensitive `</style` inside inline `<style>`."""
    return re.sub(r"(?i)</style", r"<\\/style", css)


def _extract_attr(tag: str, name: str) -> str | None:
    m = re.search(rf'\b{name}\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', tag, flags=re.IGNORECASE)
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


def _resolve_static_asset(static_root: Path, raw_ref: str) -> Path | None:
    cleaned = raw_ref.strip()
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")
    if not cleaned or "://" in cleaned or cleaned.startswith("data:"):
        return None
    root = static_root.resolve()
    cand = (root / cleaned).resolve()
    if cand.is_relative_to(root) and cand.is_file():
        return cand
    return None


def _inline_spa_html(bundle_payload: dict[str, Any]) -> str:
    """Inline compiled Vite SPA assets + `window.__VLARUX_BUNDLE__` into one portable HTML file.

    Guarantees:
    - Attribute-order-agnostic `<link>` and `<script>` rewriting (works across Vite 5/6/7).
    - Strips `<link rel="modulepreload">` tags so `file://` never triggers CORS errors.
    - Injects `window.__VLARUX_BUNDLE__` in `<head>` strictly BEFORE any inlined app scripts,
      and places inlined app scripts right before `</body>`.
    - Escapes `</script`, `</style`, and `<!--` safely for HTML5 raw-text parsing.
    """
    static_root = _static_dir()
    index_path = static_root / "index.html"
    strict_json = json.dumps(
        sanitize_json_value(bundle_payload),
        separators=(",", ":"),
        allow_nan=False,
    )
    payload_script = f"<script>window.__VLARUX_BUNDLE__={_escape_script_json(strict_json)};</script>"

    if not index_path.exists():
        return (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>vlarux bundle</title>{payload_script}</head><body>"
            "<h1>vlarux Static Bundle</h1><p>Compiled SPA not found in package static/.</p>"
            "</body></html>"
        )

    html = index_path.read_text(encoding="utf-8")

    # 1. Rewrite `<link ...>` tags (attribute-order agnostic: inline stylesheet, strip modulepreload)
    def _rewrite_link(match: re.Match[str]) -> str:
        tag = match.group(0)
        rel = (_extract_attr(tag, "rel") or "").lower()
        href = _extract_attr(tag, "href") or ""
        if rel == "modulepreload":
            return ""
        if rel == "stylesheet" and href:
            asset = _resolve_static_asset(static_root, href)
            if asset is not None:
                css = _escape_inline_css(asset.read_text(encoding="utf-8"))
                return f"<style>{css}</style>"
        return tag

    html = re.sub(r"<link\b[^>]*>", _rewrite_link, html, flags=re.IGNORECASE)

    # 2. Extract and inline `<script ... src="..."></script>` tags, relocating them before `</body>`
    inlined_app_scripts: list[str] = []

    def _rewrite_script(match: re.Match[str]) -> str:
        tag = match.group(0)
        src = _extract_attr(tag, "src")
        if not src:
            return tag
        asset = _resolve_static_asset(static_root, src)
        if asset is None:
            return tag
        js_safe = _escape_inline_js(asset.read_text(encoding="utf-8"))
        stype = _extract_attr(tag, "type")
        type_attr = f' type="{stype}"' if stype else ""
        inlined_app_scripts.append(f"<script{type_attr}>{js_safe}</script>")
        return ""

    html = re.sub(
        r"<script\b[^>]*\bsrc\s*=[^>]*>\s*</script>",
        _rewrite_script,
        html,
        flags=re.IGNORECASE,
    )

    # 3. Inject bundle payload inside `<head>` strictly before any app scripts
    if re.search(r"</head>", html, flags=re.IGNORECASE):
        html = re.sub(r"</head>", lambda _: f"{payload_script}</head>", html, count=1, flags=re.IGNORECASE)
    else:
        html = payload_script + html

    # 4. Append inlined app scripts right before `</body>`
    if inlined_app_scripts:
        joined_scripts = "\n".join(inlined_app_scripts)
        if re.search(r"</body>", html, flags=re.IGNORECASE):
            html = re.sub(
                r"</body>",
                lambda _: f"{joined_scripts}</body>",
                html,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            html = html + joined_scripts

    return html


def _redact_label_path(raw_path: str, fallback: str) -> str:
    if not raw_path:
        return fallback
    # Strip Windows drive letters & local directory trees to safe basename only
    norm = raw_path.replace("\\", "/").rstrip("/")
    base = norm.rsplit("/", 1)[-1]
    return base or fallback


def _redact_episode_paths(ep: EpisodeRecord | None) -> None:
    if ep is None:
        return
    for cam in ep.cameras:
        cam.video_path = _redact_label_path(cam.video_path, f"{cam.camera_key}.mp4")


def export_static_html_bundle(
    report: ComparisonReport,
    telemetry_cache: dict[str, EpisodeTelemetry],
    media_mgr: MediaProxyManager,
    output_path: Path,
    pair_ids: list[str] | None = None,
    max_episodes: int = 6,
    max_width: int = 480,
    crf: int = 26,
    max_size_mb: float = 25.0,
    redact_paths: bool = True,
) -> BundleResult:
    """Export a zero-install single-file interactive HTML bundle safe on `file://` (zero CORS/taint).

    Embeds compact short-GOP Baseline H.264 proxy MP4s as base64 -> decoded once in browser
    to `Uint8Array` / `Blob` URLs so WebCodecs, `<video>`, and Canvas2D Pixel-Diff all work
    identically on `file://`, GitHub Pages, Slack, or PR artifacts!

    By default (`redact_paths=True`), strips local machine paths (`source_path`, `video_path`,
    `checkpoint.path`) to safe basenames so shareable HTML bundles never leak user directories.
    """
    warnings: list[str] = []
    if pair_ids is not None:
        by_id = {p.pair_id: p for p in report.pairs}
        selected_pairs = [by_id[key] for key in dict.fromkeys(pair_ids) if key in by_id][:max_episodes]
    else:
        selected_pairs = list(report.pairs[:max_episodes])

    max_bytes = int(max_size_mb * 1024 * 1024)
    embedded_videos: dict[str, str] = {}
    included_pairs: list[EpisodePairSummary] = []
    included_telemetry: dict[str, dict[str, Any]] = {}
    est_bytes = 250_000  # Base SPA + JSON overhead

    for pair in selected_pairs:
        pair_copy = pair.model_copy(deep=True)
        pair_video_b64: dict[str, str] = {}
        pair_extra_bytes = 0
        for ep in (pair_copy.episode_a, pair_copy.episode_b):
            if ep is None:
                continue
            for cam in ep.cameras:
                try:
                    vid_id = cam.proxy_video_id or media_mgr.register_video(
                        cam.video_path,
                        from_timestamp=cam.from_timestamp,
                        to_timestamp=cam.to_timestamp,
                    )
                    cam.proxy_video_id = vid_id
                    if vid_id in embedded_videos or vid_id in pair_video_b64:
                        continue
                    _, compact_path = media_mgr.get_or_build_proxy(
                        cam.video_path,
                        from_timestamp=cam.from_timestamp,
                        to_timestamp=cam.to_timestamp,
                        max_width=max_width,
                        crf=crf,
                    )
                    raw = compact_path.read_bytes()
                    b64 = base64.b64encode(raw).decode("ascii")
                    pair_video_b64[vid_id] = b64
                    pair_extra_bytes += len(b64)
                except Exception as exc:
                    warnings.append(
                        f"Skipped unreadable video '{_redact_label_path(cam.video_path, cam.camera_key)}' "
                        f"in {pair_copy.pair_id}: {exc}"
                    )

        pair_tel_map: dict[str, dict[str, Any]] = {}
        for ep in (pair_copy.episode_a, pair_copy.episode_b):
            if ep is not None and ep.episode_uid in telemetry_cache:
                tel_json = telemetry_cache[ep.episode_uid].model_dump_json()
                pair_tel_map[ep.episode_uid] = json.loads(tel_json)
                pair_extra_bytes += len(tel_json)

        if included_pairs and (est_bytes + pair_extra_bytes) > max_bytes:
            warnings.append(
                f"Reached {max_size_mb:.1f} MB single-file guardrail after {len(included_pairs)} episodes; "
                f"omitted remaining {len(selected_pairs) - len(included_pairs)} episodes. "
                "Raise `--max-mb` or lower `--max-width` to include more."
            )
            break

        embedded_videos.update(pair_video_b64)
        included_telemetry.update(pair_tel_map)
        est_bytes += pair_extra_bytes
        if redact_paths:
            _redact_episode_paths(pair_copy.episode_a)
            _redact_episode_paths(pair_copy.episode_b)
        included_pairs.append(pair_copy)

    run_a_copy = report.run_a.model_copy(deep=True)
    run_b_copy = report.run_b.model_copy(deep=True)
    if redact_paths:
        for run_copy, fallback in ((run_a_copy, "run_a"), (run_b_copy, "run_b")):
            run_copy.source_path = _redact_label_path(run_copy.source_path, fallback)
            if run_copy.checkpoint is not None:
                run_copy.checkpoint.path = _redact_label_path(run_copy.checkpoint.path, f"{fallback}_ckpt")
            for ep in run_copy.episodes:
                _redact_episode_paths(ep)

    trimmed_report = report.model_copy(
        update={
            "run_a": run_a_copy,
            "run_b": run_b_copy,
            "pairs": included_pairs,
            "default_pair_id": included_pairs[0].pair_id if included_pairs else None,
        }
    )

    payload = {
        "bundle_version": "vlarux.bundle.v1",
        "report": json.loads(trimmed_report.model_dump_json()),
        "telemetry": included_telemetry,
        "videos_b64": embedded_videos,
    }

    html = _inline_spa_html(payload)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")

    return BundleResult(
        output_path=output_path,
        size_bytes=output_path.stat().st_size,
        episodes_included=len(included_pairs),
        videos_embedded=len(embedded_videos),
        warnings=warnings,
    )
