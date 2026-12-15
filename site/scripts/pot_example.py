"""Reproduce the two reaches in Mobile ALOHA episode 66. No assigned outcomes or seeds."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

SITE = Path(__file__).resolve().parents[1]
PUBLIC = SITE / "public"
MEDIA = PUBLIC / "assets/runs"
EXAMPLES = PUBLIC / "examples"
SOURCE = "https://huggingface.co/datasets/lerobot/aloha_mobile_cabinet"
EPISODE, FPS, COUNT = 66, 50, 230
STARTS = (500, 730)
CAMERAS = ("high", "left_wrist", "right_wrist")
GRIPPERS = ("left_gripper", "right_gripper")


def ffmpeg(video: Path, start: float, dest: Path, *args: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(start), "-i", str(video),
                    "-an", *args, str(dest)], check=True)


def generate(source: Path, root: Path, high: Path | None) -> None:
    info = json.loads((source / "meta/info.json").read_text(encoding="utf8"))
    episodes = pq.read_table(source / "meta/episodes/chunk-000/file-000.parquet")
    assert info["fps"] == FPS and episodes["episode_index"][EPISODE].as_py() == EPISODE
    data = pq.read_table(source / "data/chunk-000/file-000.parquet")
    episode = data.filter(pa.compute.equal(data["episode_index"], EPISODE))
    assert episode["frame_index"].to_pylist() == list(range(1500))
    names = info["features"]["observation.state"]["names"]["motors"]
    both = np.stack(episode["observation.state"].to_numpy())[:, [names.index(k) for k in GRIPPERS]]
    inputs: list[Path] = []
    for i, offset in enumerate(STARTS):
        trace = root / ("reach-" + str(i + 1) + ".vlarux")
        folder = trace / "episodes/ep_0066"
        folder.mkdir(parents=True)
        row = dict(dir="episodes/ep_0066", episode_index=EPISODE, task_name="Lift the pot",
                   num_steps=COUNT, state_dim=len(GRIPPERS), action_dim=0,
                   cameras={key: key + ".mp4" for key in CAMERAS})
        manifest = dict(schema_version="1.0", producer="lerobot/aloha_mobile_cabinet", codec="native",
                        fps=FPS, control_hz=FPS, state_names=GRIPPERS, episodes=[row])
        manifest_file = trace / "vlarux_manifest.json"
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf8")
        steps = pa.table({"step_index": np.arange(COUNT, dtype=np.int64),
                          "timestamp_s": np.arange(COUNT) / FPS,
                          "state": pa.array(both[offset:offset + COUNT].tolist(), type=pa.list_(pa.float32()))})
        pq.write_table(steps, folder / "steps.parquet")
        inputs.extend([manifest_file, folder / "steps.parquet"])
        for key in CAMERAS:
            stream = "observation.images.cam_" + key
            prefix = "videos/" + stream + "/"
            file_no = episodes[prefix + "file_index"][EPISODE].as_py()
            origin = episodes[prefix + "from_timestamp"][EPISODE].as_py()
            video = source / "videos" / stream / "chunk-000" / f"file-{file_no:03d}.mp4"
            if high is not None and key == "high":
                video = high
            clip = folder / (key + ".mp4")
            ffmpeg(video, origin + offset / FPS, clip, "-frames:v", str(COUNT), "-c:v", "libx264",
                   "-pix_fmt", "yuv420p", "-crf", "17", "-g", "15", "-movflags", "+faststart")
            inputs.append(clip)

    report = root / "pot-66.html"
    subprocess.run([sys.executable, "-m", "vlarux.cli", "bundle", "reach-1.vlarux", "reach-2.vlarux",
                    "--label-a", "First reach", "--label-b", "Second reach",
                    "--max-width", "640", "--crf", "20", "-o", report.name], cwd=root, check=True)
    payload = json.loads(report.read_text(encoding="utf8").split("window.__VLARUX_BUNDLE__=")[1].split(";</script>")[0])
    pair, = payload["report"]["pairs"]
    assert payload["report"]["stats"]["n_paired"] == 0
    assert len(payload["videos_b64"]) == 6 and pair["divergence_source"] == "kinematic"
    marker = pair["first_divergence_frame"]
    assert marker == 120, f"Review the report before changing the text, marker is {marker}"
    right = []
    for side in ("episode_a", "episode_b"):
        trace_data = payload["telemetry"][pair[side]["episode_uid"]]
        channel = trace_data["state_names"].index("right_gripper")
        right.append([round(state[channel], 4) for state in trace_data["states"]])
    record = dict(fps=FPS, frames=COUNT, starts=STARTS, marker=marker, contact=130, lift=190,
                  episode=EPISODE, source=SOURCE, channels=CAMERAS, right=right)
    (SITE / "src/data/pot.json").write_text(json.dumps(record) + "\n", encoding="utf8")
    for i in range(2):
        for key in CAMERAS:
            clip = root / f"reach-{i+1}.vlarux/episodes/ep_0066/{key}.mp4"
            name = f"pot-{key}-{i}"
            shutil.copyfile(clip, MEDIA / (name + ".mp4"))
            ffmpeg(clip, marker / FPS, MEDIA / (name + ".jpg"), "-frames:v", "1", "-pix_fmt", "yuvj420p", "-q:v", "2")
            if key in ("high", "right_wrist"):
                frame = record["lift"] if key == "high" else record["contact"]
                ffmpeg(clip, frame / FPS, MEDIA / ("detail-" + name + ".jpg"),
                       "-frames:v", "1", "-pix_fmt", "yuvj420p", "-q:v", "2")
    shutil.copyfile(report, EXAMPLES / report.name)
    with zipfile.ZipFile(EXAMPLES / "pot-66.zip", "w") as archive:
        for path in inputs:
            archive.write(path, path.relative_to(root))
        archive.write(SITE.parent / "LICENSE", "LICENSE")
        archive.writestr("README.txt", f"""Mobile ALOHA / episode 66
{SOURCE}
Apache License 2.0. Excerpts converted to H.264. See LICENSE.
Two manually selected reaches in one recording, sampled at 50 Hz.
Reach 1 uses original frames 500-729. Reach 2 uses 730-959.
Each starts at local time zero. The original left and right gripper states are unchanged.
Camera streams use their respective episode offsets. No success labels were added.
To reproduce: vlarux bundle reach-1.vlarux reach-2.vlarux -o review.html
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--high", type=Path, help="Optional separate path to cam_high file-001.mp4")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        generate(args.source, Path(temp), args.high)
