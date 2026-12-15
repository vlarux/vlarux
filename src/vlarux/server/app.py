from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import av
from fastapi import FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from vlarux import __version__
from vlarux.adapters.base import sanitize_json_value
from vlarux.bundle.exporter import export_static_html_bundle
from vlarux.ir.models import ComparisonReport, DaggerSlice, EpisodeTelemetry
from vlarux.media.proxy import MediaProxyManager, extract_frame_webp


@dataclass
class ComparisonSession:
    report: ComparisonReport
    telemetry_cache: dict[str, EpisodeTelemetry]
    media_mgr: MediaProxyManager


class SliceExportRequest(BaseModel):
    slices: list[DaggerSlice] = Field(default_factory=list)


_DIGITS_RE = re.compile(r"^[0-9]+$")


class BundleRequest(BaseModel):
    pair_ids: list[str] | None = Field(default=None, max_length=100)
    max_episodes: int = Field(default=6, ge=1, le=100)
    max_width: int = Field(default=480, ge=64, le=1920)
    crf: int = Field(default=26, ge=0, le=51)
    max_size_mb: float = Field(default=25.0, ge=0.5, le=200.0)


def _range_file_response(file_path: Path, request: Request, media_type: str = "video/mp4") -> Response:
    """HTTP Range-request streaming (`206 Partial Content`) required for smooth video seeking."""
    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")

    if not range_header:
        return FileResponse(
            file_path,
            media_type=media_type,
            headers={
                "Accept-Ranges": "bytes",
                "Cache-Control": "public, max-age=3600",
            },
        )

    range_416_headers = {"Content-Range": f"bytes */{file_size}"}
    try:
        units, rng = range_header.split("=", 1)
        if units.strip().lower() != "bytes":
            raise ValueError("Unsupported range unit")
        first_spec = rng.split(",", 1)[0].strip()
        start_s, end_s = first_spec.split("-", 1)
        if not start_s and not end_s:
            raise ValueError("Empty range")
        if not start_s:
            # RFC 9110 suffix-byte-range-spec: bytes=-N -> last N bytes
            if not _DIGITS_RE.fullmatch(end_s):
                raise ValueError("Invalid suffix length")
            suffix_len = int(end_s)
            if suffix_len <= 0:
                raise ValueError("Invalid suffix length")
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        else:
            if not _DIGITS_RE.fullmatch(start_s):
                raise ValueError("Invalid range start")
            start = int(start_s)
            if end_s:
                if not _DIGITS_RE.fullmatch(end_s):
                    raise ValueError("Invalid range end")
                end = int(end_s)
            else:
                end = file_size - 1
    except ValueError as exc:
        raise HTTPException(status_code=416, detail="Invalid Range header", headers=range_416_headers) from exc

    if file_size == 0 or start >= file_size or end < start:
        raise HTTPException(
            status_code=416,
            detail="Requested range not satisfiable",
            headers=range_416_headers,
        )
    end = min(end, file_size - 1)
    chunk_len = end - start + 1

    def _iter_bytes() -> Iterator[bytes]:
        with file_path.open("rb") as fh:
            fh.seek(start)
            remaining = chunk_len
            while remaining > 0:
                buf = fh.read(min(65536, remaining))
                if not buf:
                    break
                remaining -= len(buf)
                yield buf

    return StreamingResponse(
        _iter_bytes(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
            "Cache-Control": "public, max-age=3600",
        },
    )


def create_app(session: ComparisonSession) -> FastAPI:
    app = FastAPI(title="vlarux", version=__version__)
    # Restrict CORS strictly to localhost / loopback origins (never wildcard `*` on a local dev server)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$",
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    pair_lookup = {p.pair_id: p for p in session.report.pairs}

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "pairs": len(session.report.pairs),
            "tier": session.report.effective_tier,
        }

    @app.get("/api/comparison")
    def get_comparison() -> Response:
        return Response(
            content=session.report.model_dump_json(),
            media_type="application/json",
        )

    @app.get("/api/pairs/{pair_id}/telemetry")
    def get_pair_telemetry(pair_id: str) -> Response:
        pair = pair_lookup.get(pair_id)
        if pair is None:
            raise HTTPException(status_code=404, detail=f"Unknown pair_id: {pair_id}")
        tel_a = (
            session.telemetry_cache.get(pair.episode_a.episode_uid)
            if pair.episode_a
            else None
        )
        tel_b = (
            session.telemetry_cache.get(pair.episode_b.episode_uid)
            if pair.episode_b
            else None
        )
        payload = {
            "pair_id": pair_id,
            "a": json.loads(tel_a.model_dump_json()) if tel_a else None,
            "b": json.loads(tel_b.model_dump_json()) if tel_b else None,
        }
        return Response(
            content=json.dumps(sanitize_json_value(payload), allow_nan=False),
            media_type="application/json",
        )

    @app.get("/api/videos/{video_id}.mp4")
    def stream_proxy_video(video_id: str, request: Request) -> Response:
        try:
            proxy_path = session.media_mgr.resolve_proxy_path(video_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _range_file_response(proxy_path, request, media_type="video/mp4")

    @app.get("/api/videos/{video_id}/frame/{frame_idx}.webp")
    def get_video_frame_webp(
        video_id: str,
        frame_idx: Annotated[int, PathParam(ge=0, le=10_000_000)],
    ) -> Response:
        """Tier-3 universal fallback frame server (PyAV -> WebP)."""
        try:
            proxy_path = session.media_mgr.resolve_proxy_path(video_id)
            img_bytes = extract_frame_webp(proxy_path, frame_idx)
        except (FileNotFoundError, ValueError, OverflowError, av.FFmpegError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=img_bytes,
            media_type="image/webp",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.post("/api/slices/export-jsonl")
    def export_dagger_slices(req: SliceExportRequest) -> PlainTextResponse:
        lines = []
        for sl in req.slices:
            pair = pair_lookup.get(sl.pair_id)
            rec = sl.model_dump(mode="json")
            if pair is not None:
                rec["run_a_source"] = session.report.run_a.source_path
                rec["run_b_source"] = session.report.run_b.source_path
                rec["seed"] = pair.seed
                rec["lerobot_slice_window"] = {
                    "episode_index": sl.episode_index,
                    "from_frame": sl.start_frame,
                    "to_frame": sl.end_frame,
                    "from_timestamp": sl.start_time_s,
                    "to_timestamp": sl.end_time_s,
                }
            lines.append(json.dumps(sanitize_json_value(rec), allow_nan=False))
        return PlainTextResponse(
            content="\n".join(lines) + ("\n" if lines else ""),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="vlarux_dagger_slices.jsonl"'},
        )

    @app.post("/api/bundle")
    def generate_downloadable_bundle(req: BundleRequest) -> HTMLResponse:
        ids = req.pair_ids
        if ids is not None:
            if not ids or len(set(ids)) != len(ids) or not set(ids).issubset(pair_lookup):
                raise HTTPException(422, "Select distinct trials from this comparison.")
            if len(ids) > req.max_episodes:
                raise HTTPException(422, f"Select at most {req.max_episodes} trials for this export.")
        with tempfile.TemporaryDirectory(prefix="vlarux_bundle_") as td:
            out_file = Path(td) / "vlarux_regression_report.html"
            result = export_static_html_bundle(
                report=session.report,
                telemetry_cache=session.telemetry_cache,
                media_mgr=session.media_mgr,
                output_path=out_file,
                pair_ids=req.pair_ids,
                max_episodes=req.max_episodes,
                max_width=req.max_width,
                crf=req.crf,
                max_size_mb=req.max_size_mb,
            )
            if result.size_bytes > req.max_size_mb * 1024 * 1024 or (
                ids is not None and result.episodes_included != len(ids)
            ):
                raise HTTPException(413, "Report exceeds the size limit. Select fewer trials or smaller clips.")
            if result.warnings:
                raise HTTPException(422, "Incomplete evidence. Check the selected videos and report size.")
            html_content = out_file.read_text(encoding="utf-8")
        return HTMLResponse(
            content=html_content,
            headers={
                "Content-Disposition": 'attachment; filename="vlarux_regression_report.html"'
            },
        )

    static_root = (Path(__file__).resolve().parent.parent / "static").resolve()
    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", response_class=HTMLResponse)
    @app.get("/{full_path:path}", response_class=HTMLResponse)
    def serve_spa(full_path: str = "") -> Response:
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            # Reject null bytes, backslashes, absolute paths, and Windows drive prefixes before joining
            if "\x00" in full_path or "\\" in full_path:
                raise HTTPException(status_code=400, detail="Invalid path")
            if full_path.startswith("/") or (len(full_path) >= 2 and full_path[1] == ":"):
                raise HTTPException(status_code=400, detail="Invalid path")
            rel_p = Path(full_path)
            if rel_p.is_absolute():
                raise HTTPException(status_code=400, detail="Invalid path")
            candidate = (static_root / rel_p).resolve()
            if not candidate.is_relative_to(static_root):
                raise HTTPException(status_code=403, detail="Forbidden")
            if candidate.is_file():
                return FileResponse(candidate)
            raise HTTPException(status_code=404, detail="Static file not found")
        index_html = static_root / "index.html"
        if index_html.exists():
            return HTMLResponse(index_html.read_text(encoding="utf-8"))
        return HTMLResponse(
            "<html><body style='background:#0b0e14;color:#e2e8f0;font-family:monospace;padding:2rem'>"
            "<h2>vlarux API running</h2><p>Build web/ into src/vlarux/static/ to launch UI.</p>"
            "</body></html>"
        )

    return app
