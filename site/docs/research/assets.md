# Public sample provenance

The Apache-2.0 license in this repository applies to VLARUX code. Third-party inputs retain their own terms. The hero and supporting illustrations are design assets, not evidence of robot performance. Legacy design files are outside the release sample list.

| Published report | Source and treatment |
| --- | --- |
| SO100 | Project MuJoCo simulation with deliberately changed settings and outcomes. 12 evaluated pairs, 6 embedded replays. |
| Unitree G1 | [G1 ToastedBread](https://huggingface.co/datasets/unitreerobotics/G1_ToastedBread_Dataset), one recorded episode. |
| Mobile ALOHA | [LeRobot ALOHA Mobile Cabinet](https://huggingface.co/datasets/lerobot/aloha_mobile_cabinet), one recorded episode. |
| GR00T | [NVIDIA Isaac-GR00T demo data](https://github.com/NVIDIA/Isaac-GR00T/tree/main/demo_data), cube_to_bowl_5. No model weights distributed. |
| LIBERO | [HuggingFaceVLA LIBERO](https://huggingface.co/datasets/HuggingFaceVLA/libero), one recorded simulator episode. |

Public dataset excerpts have been selected, converted to local replay media and packaged with metadata. Each upstream example shows the same unscored episode on both sides. No affiliation, endorsement or model benchmark is implied. Consult the upstream cards and notices before reuse. The AgiBot excerpt was removed pending clarification of upstream and conversion terms.

After building the local viewer, run `python scripts/refresh_reports.py` from the repository root to refresh these static files from their embedded evidence. Regenerate the homepage series with `node site/scripts/check-figures.mjs --write`. The website build compares the published numbers and camera references with every embedded report.
