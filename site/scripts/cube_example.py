"""Generate the website's 74-run local example and replay facts from pinned public files."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import av
import numpy as np
import pyarrow.parquet as pq

from vlarux.acceptance.adaptive import calibrate
from vlarux.acceptance.adaptive_cli import adaptive_screen, export_evidence
from vlarux.acceptance.commands import export_review
from vlarux.acceptance.marking import write_picker
from vlarux.acceptance.models import Batch, Protocol, Trial, digest
from vlarux.acceptance.tracking import Tracker
from vlarux.acceptance.visual import read_views

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
LAB = ROOT / "fixtures_real/tracking"
CACHE = LAB / "site-cube-21"
PUBLIC = SITE / "public"
OUT = PUBLIC / "examples"
ASSETS = PUBLIC / "assets/runs"
TASK = "so100_pick_cube_in_box_error"
FAC = "RoboFAC-dataset"
SO_REV = "8cadd4d36189de49d6aeddecf8c63bb3833a3ad6"
FAC_REV = "d18353ab36db82ff888ebc9e8485c9fa77e1b25b"
NOTICE = f"""VLARUX • Red block transfer / 红色方块入盒

Source recordings and measured aperture
https://huggingface.co/datasets/sixpigs1/{TASK}/tree/{SO_REV}
sixpigs1 · Apache License 2.0, see LICENSE
The rightfront recordings were transcoded from AV1 to H.264 for browser playback.
All recorded frames retained in order at the original 30 fps and 640 × 480 pixels.
Aperture is observation.state[-1]. File names, station labels and packaging are adapted.

Source outcome and stage annotations
https://huggingface.co/datasets/MINT-SJTU/RoboFAC-dataset/tree/{FAC_REV}
RoboFAC · Zewei Ye, Weifeng Lu, Minghao Ye, Tao Lin, Shuo Yang, Junchi Yan, Bo Zhao
https://arxiv.org/abs/2505.12224
The primary study used the above camera. This example uses the matching rightfront
camera on the same physical runs. The cross-repository recordings match by SHA-256.
No synthetic events or simulated clips are included. No affiliation is implied.

0, 60, 61, 62, 63 and 64 are reference inputs. The 74 remaining recordings are all
included, including known task failures. Outcome labels do not contribute to
motion scores. In comparison.csv graspIssue uses RoboFAC Failure identification
"Grasping error." exactly. The broader reachIssue uses Failure locating "Reach for..."
and includes errors in position. Only graspIssue is counted on the site. These are
task labels, not independent confirmation of accidental slips. Cues first orders
all fall warnings before other runs, longest first in each group. This exploratory
comparison is on known data, not an estimate of accuracy at other stations.
The release times are estimated from measured jaw opening, not command logs.
"""

README = """打开 review.html，点「掉落」，选第 27 条。页面自带六段掉落提示录像。
其余录像请在工作台选择对应的 cube-编号.mp4。可一次选择全部文件。
每位复核人使用独立副本。筛选不修改必查范围。请分别记录搬运、重试和依据。
要试用取框，打开 reference.html，在红色方块和一侧白色夹指上各画一次。保持侧面选项勾选。
若要复核自己的数据，请使用自己的工位标定。样例的 tracker.json 已经标好，可直接复跑。

Open review.html in a browser, select 掉落 (fall cues), then run 27. Six recordings
are embedded. Use the file picker for the remaining cube-ID.mp4 files.
Switch to English at the top of either HTML file. Review transfer and retries separately.
No installation or internet connection is required for playback.

To regenerate locally with a tracking-enabled VLARUX build, use a fresh output directory.
vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json -o rerun

For a new selection, open reference.html and drag boxes around the block and one finger.
Put boxes.json next to profile.json, then generate a different tracker for comparison.
vlarux target reference.json profile.json 0 0 --video-root . --boxes boxes.json -o alternate.json

To recreate the original settings exactly, use these reference coordinates.
vlarux calibrate reference.json --camera rightfront -o calibration.json
vlarux target reference.json calibration.json 0 0 --video-root . --object-box 184,124,19,18 --jaw-box 186,58,7,12 --side-view -o target.json

Expected run 27 in transport.csv
start 3.367 s, first visible following motion 3.933 s, rapid descent 4.400 s.
The 74-run comparison is a research ranking across ALL runs. The operational review
desk always separates required checks from apparent successes. See comparison.csv.
Media re-encoding and different library builds may shift detections.
"""


def embed_clips(html: str, clips: dict[str, bytes]) -> str:
    """Only licensed public demos embed recordings. Local review exports have no previews."""
    first, rest = html.split('id="data">', 1)
    data, last = rest.split("</script>", 1)
    payload = json.loads(data)
    if not clips.keys() <= {row["uid"] for row in payload["report"]["records"]}:
        raise ValueError("A preview is missing its report row")
    payload["previews"] = {uid: base64.b64encode(raw).decode("ascii") for uid, raw in clips.items()}
    packed = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return first + 'id="data">' + packed + "</script>" + last


def source_hashes() -> dict[str, str]:
    manifest = json.loads((LAB / ("sixpigs1--" + TASK + ".json")).read_bytes())
    assert manifest["sha"] == SO_REV
    return {f["rfilename"]: f["lfs"]["sha256"] for f in manifest["siblings"] if "lfs" in f}


def outcomes() -> dict[int, tuple[bool, bool, bool]]:
    fac = json.loads((LAB / "MINT-SJTU--RoboFAC-dataset.json").read_bytes())
    assert fac["sha"] == FAC_REV
    records = {}
    for p in (LAB / FAC / "test_qa_realworld").glob("*.json"):
        for v in json.loads(p.read_bytes()).values():
            video = Path(v["video"])
            if video.parts[0] != TASK or video.parent.name != "observation.images.above":
                continue
            uid = int(video.stem[8:])
            a = v["annos"]
            success = a["Failure detection"][1]["value"]
            assert uid not in records and success in ("Yes.", "No.")
            records[uid] = (
                success == "Yes.",
                "Failure identification" in a
                and a["Failure identification"][1]["value"] == "Grasping error.",
                "Failure locating" in a
                and a["Failure locating"][1]["value"].startswith("Reach for"),
            )
    assert set(records) == set(range(80))
    return records


def trial(idx: int, hashes: dict[str, str], successful: bool) -> Trial:
    name = f"episode_{idx:06d}"
    video = f"videos/chunk-000/observation.images.rightfront/{name}.mp4"
    data = f"data/chunk-000/{name}.parquet"
    path = LAB / FAC / "realworld_data" / TASK / video
    table = LAB / TASK / data
    assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes[video]
    assert hashlib.sha256(table.read_bytes()).hexdigest() == hashes[data]
    reader = pq.read_table(table, columns=["episode_index", "frame_index", "observation.state"])
    assert set(reader["episode_index"].to_pylist()) == {idx}
    assert reader["frame_index"].to_pylist() == list(range(len(reader)))
    clip = CACHE / f"cube-{idx}.mp4"
    if not clip.is_file():
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-threads",
                "2",
                "-i",
                str(path),
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "21",
                "-movflags",
                "+faststart",
                "-preset",
                "medium",
                "-n",
                str(clip),
            ],
            check=True,
        )
    with av.open(str(clip)) as f:
        stream = f.streams.video[0]
        assert stream.frames == len(reader) and stream.average_rate == 30
        assert (stream.width, stream.height) == (640, 480)
    return Trial(
        uid=str(idx),
        source=hashes[video],
        condition="方块入盒",
        success=successful,
        fps=30,
        frames=len(reader),
        gripper=[row[-1] for row in reader["observation.state"].to_pylist()],
        video=clip.name,
    )


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    ASSETS.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    hashes = source_hashes()
    annotations = outcomes()
    with ThreadPoolExecutor(5) as pool:
        items = list(pool.map(lambda i: trial(i, hashes, annotations[i][0]), range(80)))

    def batch(ref: bool) -> Batch:
        return Batch(
            format="vlarux.batch/1",
            batch="reference" if ref else "cube-74",
            protocol=Protocol(
                task="红色方块入盒", station="SO-100", procedure="把红色方块放进盒子"
            ),
            trials=[t for i, t in enumerate(items) if (i in (0, 60, 61, 62, 63, 64)) == ref],
            version="RoboFAC",
        )

    reference, b = batch(True), batch(False)
    p = calibrate(reference, "rightfront")
    frame: dict[int, np.ndarray] = {}
    read_views(CACHE, [(reference.trials[0], {0})], consume=lambda _, imgs: frame.update(imgs))
    tracker = Tracker.build(digest(p), "0", 0, frame[0], (184, 124, 19, 18), (186, 58, 7, 12))
    tracker.format = "vlarux.side/1"
    r, e = adaptive_screen(b, p, CACHE, None, tracker)
    assert e.tracks and len(e.tracks) == 74
    drops = {uid: a.focus for uid, t in e.tracks.items() for a in t.events if a.state == "fall"}
    assert len(drops) == 6 and drops["27"] == 132
    assert e.tracks["27"].events[0].followed_at == 118
    duration = sorted(r.records, key=lambda row: (-row.seconds, int(row.uid)))
    signal = sorted(r.records, key=lambda row: (-row.score, -row.seconds, int(row.uid)))
    info = [
        {
            "id": int(t.uid),
            "seconds": t.seconds,
            "lengthRank": i + 1,
            "scoreRank": signal.index(t) + 1,
            "graspIssue": annotations[int(t.uid)][1],
            "reachIssue": annotations[int(t.uid)][2],
            "fallFrame": drops.get(t.uid),
            "unresolved": not any(a.state != "unknown" for a in e.tracks[t.uid].events),
        }
        for i, t in enumerate(duration)
    ]
    assert sum(x["graspIssue"] is True for x in info) == 20
    assert {row["id"] for row in info if row["graspIssue"]} == set(range(20, 40))
    stills = [101, 118, 130, 132, 140]
    shutil.copyfile(CACHE / "cube-27.mp4", ASSETS / "cube-27.mp4")
    with av.open(str(CACHE / "cube-27.mp4")) as stream:
        for i, v in enumerate(stream.decode(video=0)):
            if i in stills:
                v.to_image().save(ASSETS / f"cube-27-{i}.jpg", quality=96)
    with TemporaryDirectory() as tmp:
        dest = Path(tmp) / "desk"
        export_review(r, dest, e)
        export_evidence(e, r, dest)
        write_picker(dest / "reference.html", digest(p), "0", 0, frame[0], side_view=True)
        shutil.copyfile(dest / "reference.html", OUT / "cube-reference.html")
        for name, model in [
            ("batch", b),
            ("profile", p),
            ("tracker", tracker),
            ("reference", reference),
        ]:
            (dest / (name + ".json")).write_text(model.model_dump_json(indent=2), encoding="utf8")
        with (dest / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as table:
            writer = csv.DictWriter(table, list(info[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(info)
        html = (dest / "review.html").read_text(encoding="utf8")
        page = embed_clips(html, {uid: (CACHE / f"cube-{uid}.mp4").read_bytes() for uid in drops})
        (dest / "review.html").write_text(page, encoding="utf8")
        shutil.copyfile(dest / "review.html", OUT / "cube-review.html")
        (dest / "README.txt").write_text(README, encoding="utf8")
        shutil.copyfile(dest / "comparison.csv", OUT / "cube-comparison.csv")
        template = (SITE / "node_modules/react/LICENSE").read_text(encoding="utf8")
        notice = (
            NOTICE
            + "\nMIT License for RoboFAC annotations\n\nCopyright (c) RoboFAC contributors\n\nPermission is hereby"
            + template.split("Permission is hereby", 1)[1]
        )
        (dest / "NOTICE.txt").write_text(notice, encoding="utf8")
        shutil.copyfile(dest / "NOTICE.txt", OUT / "cube-sources.txt")
        shutil.copyfile(ROOT / "LICENSE", dest / "LICENSE")
        shutil.copyfile(OUT / "cube-retest.md", dest / "cube-retest.md")
        archive = OUT / "cube-74.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as z:

            def add(path: Path) -> None:
                # Do not encode machine-specific paths, times or permission bits.
                member = ZipInfo(path.name)
                member.create_system = 0
                z.writestr(member, path.read_bytes(), compress_type=ZIP_DEFLATED)

            for path in sorted(dest.iterdir()):
                add(path)
            for t in items:
                assert t.video
                add(CACHE / t.video)
    facts = {
        "fps": 30,
        "frames": items[27].frames,
        "record": 27,
        "stills": stills,
        "rows": info,
        "archiveBytes": archive.stat().st_size,
        "dataset": SO_REV,
        "annotations": FAC_REV,
        "reportHash": digest(r),
        "evidenceHash": digest(e),
    }
    (SITE / "src/data/cube.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf8")
    print("Website case", len(items), drops, archive.stat().st_size)


if __name__ == "__main__":
    main()
