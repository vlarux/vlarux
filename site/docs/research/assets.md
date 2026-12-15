# Public sample provenance

The Apache-2.0 license in this repository applies to VLARUX code. Third-party inputs retain their own terms. The hero and supporting illustrations are design assets, not evidence of robot performance. Legacy design files are outside the release sample list.

## Current website

The cover is generated concept art. The rotating sphere uses [Solar System Scope](https://www.solarsystemscope.com/textures/) day, cloud and night textures under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), adapted with a custom lighting shader. A static image remains available without GPU rendering.

### Mobile ALOHA recording 66

The case, replay, chart, offline report and downloadable inputs all use [LeRobot ALOHA Mobile Cabinet](https://huggingface.co/datasets/lerobot/aloha_mobile_cabinet), Apache-2.0. The operator makes two reaches for the same pot in one recording. Both windows were selected manually. They have no assigned success labels or random seeds and are not a policy comparison.

| Event | Local frame at 50 Hz | First reach in source | Second reach in source |
| --- | --- | --- | --- |
| Window start | 0 | 500 (10.00 s) | 730 (14.60 s) |
| VLARUX marker | 120 | 620 (12.40 s) | 850 (17.00 s) |
| Wrist detail | 130 | 630 (12.60 s) | 860 (17.20 s) |
| Lift detail | 190 | 690 (13.80 s) | 920 (18.40 s) |
| Last frame | 229 | 729 (14.58 s) | 959 (19.18 s) |

Each excerpt has 230 frames. All three 640 × 480 views are H.264 transcodes of the original streams at their per-camera offsets. The state inputs are the two measured gripper openings from `observation.state`. VLARUX computed the first sustained motion difference using those two channels. The chart shows only the right channel rounded to four decimals. The report viewer labels the comparison as index-only. The original video and sensor readings show the missed handle, but cannot establish a cause on their own.

Download [the two traces](../../public/examples/pot-66.zip) and extract them. In that directory, use VLARUX 0.2.0 and FFmpeg to regenerate [the report](../../public/examples/pot-66.html).

```sh
vlarux bundle reach-1.vlarux reach-2.vlarux --label-a "First reach" --label-b "Second reach" --max-width 640 --crf 20 -o report.html
```

To rebuild the website excerpts and chart from the LeRobot dataset, run `python site/scripts/pot_example.py PATH_TO_DATASET` in the project environment. Pass `--high PATH_TO_FILE` if the front camera's `file-001.mp4` is stored separately. Its SHA-256 is `0c09c76072802293960c5f2d5ea2116cca1192000c3fc0b433aa9904cb23e90f`. Capture the report preview separately at 1440 × 936 with the right wrist camera selected and playback paused at frame 120. The downloadable ZIP retains the source URL, excerpt details and license.

## Legacy downloadable reports

| Published report | Source and treatment |
| --- | --- |
| SO100 | Project MuJoCo simulation with deliberately changed settings and outcomes. 12 evaluated pairs, 6 embedded replays. |
| Unitree G1 | [G1 ToastedBread](https://huggingface.co/datasets/unitreerobotics/G1_ToastedBread_Dataset), one recorded episode. |
| Mobile ALOHA | [LeRobot ALOHA Mobile Cabinet](https://huggingface.co/datasets/lerobot/aloha_mobile_cabinet), one recorded episode. |
| GR00T | [NVIDIA Isaac-GR00T demo data](https://github.com/NVIDIA/Isaac-GR00T/tree/main/demo_data), cube_to_bowl_5. No model weights distributed. |
| LIBERO | [HuggingFaceVLA LIBERO](https://huggingface.co/datasets/HuggingFaceVLA/libero), one recorded simulator episode. |

Public dataset excerpts have been selected, converted to local replay media and packaged with metadata. Each upstream example shows the same unscored episode on both sides. No affiliation, endorsement or model benchmark is implied. Consult the upstream cards and notices before reuse. The AgiBot excerpt was removed pending clarification of upstream and conversion terms.

After building the local viewer, run `python scripts/refresh_reports.py` from the repository root to refresh these static files from their embedded evidence. Regenerate the legacy series with `node site/scripts/check-figures.mjs --write`. The website build compares the published numbers and camera references with every embedded report.
