"""Recompute the public examples from the embedded records, without fetching videos.

Run after building web/. Scores cover all recorded episodes. Replays, telemetry and
visual checks cover only the selected episodes already included in the file.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from vlarux.adapters.detect import LoadedRun
from vlarux.bundle.exporter import _inline_spa_html
from vlarux.forensics.engine import build_comparison_report
from vlarux.ir.models import EpisodeTelemetry, RunRecord
from vlarux.media.proxy import MediaProxyManager

ROOT = Path(__file__).resolve().parents[1]
MARKER = "window.__VLARUX_BUNDLE__="


def refresh(path: Path, work: Path) -> None:
    doc, _ = json.JSONDecoder().raw_decode(path.read_text(encoding="utf-8").split(MARKER, 1)[1])
    doc["bundle_version"] = "vlarux.bundle.v1"
    record = doc["report"]
    media: dict[str, Path] = {}
    for index, (key, encoded) in enumerate(doc["videos_b64"].items()):
        video = work / f"clip_{index}.mp4"
        video.write_bytes(base64.b64decode(encoded, validate=True))
        media[key] = video

    replays = {pair["episode_a"]["episode_uid"] for pair in record["pairs"]}

    def load(uid: str) -> EpisodeTelemetry:
        if uid not in doc["telemetry"]:
            return EpisodeTelemetry(episode_uid=uid)
        return EpisodeTelemetry.model_validate(doc["telemetry"][uid])

    for side in ("run_a", "run_b"):
        if record[side]["detected_format"] == "vlarx_tap":
            record[side]["detected_format"] = "vlarux_tap"
        ck = record[side].get("checkpoint")
        if ck:
            ck["warnings"] = [
                w for w in ck["warnings"] if "open-loop full-chunk execution risks" not in w
            ]
    runs = [RunRecord.model_validate(record[k]) for k in ("run_a", "run_b")]
    original = {}
    for run in runs:
        for ep in run.episodes:
            original[ep.episode_uid] = ep.cameras
            ep.cameras = [
                c.model_copy(
                    update={
                        "video_path": str(media[c.proxy_video_id]),
                        "from_timestamp": 0.0,
                        "to_timestamp": None,
                    }
                )
                for c in ep.cameras
                if c.proxy_video_id in media
            ]
            if ep.episode_uid in doc["telemetry"] and len(ep.cameras) != len(
                original[ep.episode_uid]
            ):
                raise ValueError(f"Incomplete embedded media for {ep.episode_uid}")
    report, _ = build_comparison_report(
        LoadedRun(runs[0], load), LoadedRun(runs[1], load), MediaProxyManager(work / "cache")
    )
    report.generated_at_iso = record["generated_at_iso"]  # Retain original example date.
    report.pairs = [p for p in report.pairs if p.episode_a and p.episode_a.episode_uid in replays]
    assert len(report.pairs) == len(replays)
    report.default_pair_id = report.pairs[0].pair_id
    for ep in report.run_a.episodes + report.run_b.episodes:
        ep.cameras = original[ep.episode_uid]
    for pair in report.pairs:
        assert pair.episode_a and pair.episode_b
        for ep in (pair.episode_a, pair.episode_b):
            ep.cameras = original[ep.episode_uid]
        assert not any("Video Decode Error" in a.title for a in pair.alerts)
    if len(replays) > 1:
        assert (
            report.stats.n_paired,
            report.stats.a_pass_b_fail,
            report.stats.mcnemar_exact_p,
        ) == (12, 5, 0.0625)
        assert any(
            "configured 8 steps, recorded 4" in a.title for p in report.pairs for a in p.alerts
        )
        print([(p.seed, p.first_divergence_frame) for p in report.pairs])
    else:
        assert not report.stats.n_paired and report.stats.evidence_gaps
    doc["report"] = report.model_dump(mode="json")
    html = _inline_spa_html(doc)
    assert str(work) not in html and "vlarux.comparison.v2" in html
    path.write_text(html, encoding="utf-8", newline="\n")
    print(path.name, round(path.stat().st_size / 2**20, 2), report.stats.verdict_label)
    if path.name == "vlarux_so100_demo.html":
        (ROOT / "demo" / path.name).write_bytes(path.read_bytes())


if __name__ == "__main__":
    for example in sorted((ROOT / "site/public/demos").glob("*.html")):
        with TemporaryDirectory() as tmp:
            refresh(example, Path(tmp))
