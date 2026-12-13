# G2 Visual Asset Provenance & License Inventory

All assets in `site/public/` are empirically verified on disk and cleared for commercial and open-source use under Apache-2.0.

## 1. Bespoke Hardware & Laboratory Still Plates (`site/public/assets/`)

Generated with zero people, zero neon glass prisms, and zero baked-in AI text slop via `image-generator` (inspected pixel-for-pixel before staging):

| File | Resolution | Size | Intended Direction / Usage | License / Provenance |
| :--- | :--- | :--- | :--- | :--- |
| `hero_arm_obsidian.png` | `1344×756` | 1,188.1 KB | D1 (*Nocturne Mercury*) Screen 2 hardware depth plate | Generated bespoke for VLARUX (Apache-2.0) |
| `bench_titanium_macro.png` | `1344×756` | 1,045.9 KB | Hardware macro detail plate | Generated bespoke for VLARUX (Apache-2.0) |
| `lab_swiss_daylight.png` | `1344×756` | 1,031.0 KB | Laboratory calibration plate | Generated bespoke for VLARUX (Apache-2.0) |
| `gallery_sculpture_daylight.png` | `1344×756` | 1,181.9 KB | D2 (*Atelier Lumière*) Screen 2 Tadao Ando museum plate | Generated bespoke for VLARUX (Apache-2.0) |
| `avant_kinetic_cobalt.png` | `1344×756` | 1,131.3 KB | D3 prototype wrist plate | Generated bespoke for VLARUX (Apache-2.0) |
| `klein_embodied_study.png` | `1344×756` | 1,131.0 KB | Production Site Act 2 grounded robotic hand & ultramarine plinth exhibit | Generated bespoke for VLARUX (Apache-2.0) |
| `klein_optical_bench.png` | `1344×756` | 955.0 KB | Production Site Act 4 & `/standard` dual-arm gallery study | Generated bespoke for VLARUX (Apache-2.0) |
| `hero_klein_cinema.png` | `1344×756` | 856.0 KB | Production Site Act 1 Dark Optical Klein cinema hero photograph | Generated bespoke for VLARUX (Apache-2.0) |
| `hero_klein_depth.png` | `1344×756` | 53.8 KB | Companion smooth Gaussian depth map for WebGL2 3D parallax | Derived from `hero_klein_cinema.png` (Apache-2.0) |
| `previews/*.jpg` (6 files) | `480×270` | 6.3–19.2 KB | Real vendor dataset preview frames for OpticalViewfinder & Archive hover | Extracted via `ffmpeg` from upstream datasets |

## 2. Live Offline Interactive Vendor Oscilloscope Bundles (`site/public/demos/`)

Generated directly from real upstream policy rollouts & Hugging Face / GitHub datasets via `vlarux bundle` (zero mock data, all verified `file://` WebCodecs 60fps with redacted workspace paths):

| File | Size | Source Ecosystem / Dataset | Verified Specs |
| :--- | :--- | :--- | :--- |
| `vlarux_so100_demo.html` | 3.30 MB | Real MuJoCo SO-ARM100 6-episode regression suite | 6 episodes, 24 videos, PASS→FAIL + Latency Waterfall + Contract Drift |
| `nvidia_groot_n17.html` | 1.32 MB | `NVIDIA/Isaac-GR00T` (`demo_data/cube_to_bowl_5`) | LeRobot v2.1 + `modality.json`, 6-DoF, dual cam |
| `unitree_g1_humanoid.html` | 2.35 MB | `unitreerobotics/G1_ToastedBread_Dataset` | LeRobot v3.0, 28-DoF dexterous humanoid, dual cam |
| `stanford_mobile_aloha.html` | 3.35 MB | `lerobot/aloha_mobile_cabinet` | LeRobot v3.0, 50 Hz, 14-DoF bimanual, 3 cameras |
| `agibot_world_v30.html` | 3.72 MB | `cadene/agibot_alpha_v30` | LeRobot v3.0, 22-DoF, dual cam |
| `hf_libero.html` | 0.99 MB | `HuggingFaceVLA/libero` | LeRobot v3.0 embedded Parquet PNG extraction, 7-DoF |
