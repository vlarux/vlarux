"""Build the downloadable offline example from pinned ArmnetBench records and original frames."""

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from vlarux.acceptance.commands import export_review
from vlarux.acceptance.engine import screen
from vlarux.acceptance.lerobot import Selection, from_lerobot
from vlarux.acceptance.models import Protocol, Trial
from vlarux.acceptance.signals import Grip

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
LAB = ROOT / "fixtures_real/screening_lab"
ARM = LAB / "armnetbench_v01_lerobot_so101"
PUBLIC = SITE / "public"
OUT = PUBLIC / "examples"
STUDY = ROOT / "docs/screening-study"
CACHE = LAB / "basket-media"
SOURCE = "https://huggingface.co/datasets/armnet/armnetbench_v01_lerobot_so101/tree/1db69c82b589c7172ee31a6b8f7ef58d1fc2c663"


def clip(t: Trial) -> None:
    assert t.video
    source = ARM / t.video
    name = "eye-" + t.uid + ".mp4"
    dest = CACHE / name
    if not dest.exists():
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-threads",
                "2",
                "-ss",
                str(t.offset_s),
                "-i",
                str(source),
                "-frames:v",
                str(t.frames),
                "-vf",
                "scale=480:270",
                "-threads",
                "2",
                "-an",
                "-c:v",
                "libx264",
                "-crf",
                "25",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-n",
                str(dest),
            ],
            check=True,
        )
    frames = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_frames",
            "-of",
            "default=nw=1:nk=1",
            str(dest),
        ]
    )
    assert int(frames) == t.frames, (t.uid, frames, t.frames)
    t.video = name
    t.offset_s = 0


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    tags = json.loads((STUDY / "basket-review.json").read_text())
    ids = sorted(tags["visible"] + tags["uncertain"] + tags["not_observed"])
    task = "Put the eye drops into the basket"
    setup = Selection(
        batch="ArmnetBench-100",
        version="ArmnetBench v0.1 · mixed policies",
        protocol=Protocol(
            station="ArmnetBench SO-101",
            task="把眼药水放进篮子",
            procedure="查看离开台架时夹爪里是否有盒子，记录重新抓取和空跑",
            grip=Grip(closed=4, opened=8),
            mode="signals",
        ),
        task_name=task,
        episodes=ids,
        condition="公开样本 · 不同摆位",
        source_namespace="armnet/so101/v0.1",
        camera="wrist",
    )
    data = from_lerobot(ARM, setup)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(clip, data.trials))
    report = screen(data)
    selected = [x for x in report.records if x.lane == "priority"]
    assert (
        len(selected) == 25 and len(set(int(x.uid) for x in selected) & set(tags["visible"])) == 21
    )
    assert next(x for x in selected if x.uid == "1743").events == [60]
    assert next(x for x in selected if x.uid == "1743").signal_rank == 17
    assert round(sum(x.seconds for x in selected)) == 343
    assert round(sum(x.seconds for x in report.records)) == 895
    web_rows = [
        dict(
            id=x.uid,
            duration=x.seconds,
            signal=x.signal_rank,
            time=x.duration_rank,
            event=x.events[0] / x.fps if x.events else None,
            review="retry"
            if int(x.uid) in tags["visible"]
            else "unclear"
            if int(x.uid) in tags["uncertain"]
            else "not_seen",
        )
        for x in report.records
    ]
    (SITE / "src/data/basket.json").write_text(
        json.dumps(web_rows, indent=1) + chr(10), encoding="utf8"
    )
    assets = PUBLIC / "assets/runs"
    for frame in [60, 94, 188, 228]:
        name = f"basket-1743-{frame}.jpg"
        shutil.copyfile(STUDY / "stills" / name, assets / name)
    front = assets / "basket-1743.mp4"
    if not front.exists():
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-ss",
                "336.15",
                "-i",
                str(ARM / "videos/observation.images.front/chunk-000/file-084.mp4"),
                "-frames:v",
                "237",
                "-an",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "19",
                "-movflags",
                "+faststart",
                "-n",
                str(front),
            ],
            check=True,
        )
    shutil.copyfile(ROOT / "LICENSE", OUT / "armnet-license.txt")
    base = "https://vlarux.com"
    plan = (STUDY / "retest-1743.zh.md").read_text(encoding="utf8")
    plan = (
        plan.replace("(stills/", "(" + base + "/assets/runs/")
        .replace("(basket.csv)", "(" + base + "/examples/basket-queue.csv)")
        .replace("(../../LICENSE)", "(" + base + "/examples/armnet-license.txt)")
    )
    (OUT / "retest-1743.md").write_text(plan, encoding="utf8")
    with ZipFile(OUT / "rankings.zip", "w", ZIP_DEFLATED) as results:
        for f in sorted(STUDY.glob("ranking-*.csv")):
            results.write(f, f.name)
        results.write(STUDY / "transfer.zh.md", "README.zh.md")
        results.write(ROOT / "LICENSE", "LICENSE")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / "review"
        export_review(report, folder)
        shutil.copyfile(folder / "review.html", OUT / "basket-review.html")
        shutil.copyfile(folder / "queue.csv", OUT / "basket-queue.csv")
        with ZipFile(OUT / "basket-100.zip", "w", ZIP_DEFLATED) as z:
            for path in folder.iterdir():
                z.write(path, path.name)
            for x in report.records:
                assert x.video
                z.write(CACHE / x.video, x.video)
            z.write(front, front.name)
            z.write(ROOT / "LICENSE", "LICENSE")
            z.write(STUDY / "basket-review.json", "study-labels.json")
            for still in sorted((STUDY / "stills").glob("basket-1743-*.jpg")):
                z.write(still, "stills/" + still.name)
            z.writestr(
                "retest-1743.md",
                (STUDY / "retest-1743.zh.md")
                .read_text(encoding="utf8")
                .replace("(basket.csv)", "(queue.csv)")
                .replace("(../../LICENSE)", "(LICENSE)"),
            )
            z.writestr("batch.json", data.model_dump_json())
            z.writestr("selection.json", setup.model_dump_json(indent=2))
            z.writestr(
                "README.txt",
                f"""VLARUX · ArmnetBench / armnet · Apache 2.0
{SOURCE}
100 policy successes from the eye drops basket task, not a random sample of all attempts.
Original wrist footage trimmed per episode, resized to 480x270 and transcoded to H.264.
Front camera also included for 1743. 20 fps. No frames synthesized.
打开 review.html，搜索 1743，选择本文件夹中的 eye-1743.mp4。正面原片为 basket-1743.mp4。
每人独立导出意见。由第三人切换至负责人裁决，同时选择两份意见，处理分歧并导出 panel.json。
Open review.html locally and select the matching eye-ID.mp4 when reviewing each trial.
Study labels come from one AI inspection of sampled frames. They do not train or drive the ranking.
With a local build that includes the screen command, run
vlarux screen batch.json -o rerun
vlarux decide report.json panel.json -o reviewed
""",
            )
    print(
        "batch",
        len(report.records),
        "queue",
        len(selected),
        "seconds",
        sum(r.seconds for r in selected),
    )


if __name__ == "__main__":
    main()
