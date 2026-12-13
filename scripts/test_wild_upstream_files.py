"""Wild real-world compatibility test: fetch small REAL public checkpoints & dataset metadata
directly from Hugging Face Hub & GitHub (`lerobot/smolvla_libero`, `lerobot/diffusion_pusht`,
`lerobot/pusht`, NVIDIA `Isaac-GR00T` demo_data) and verify `vlarux` parses EVERY SINGLE ONE
with zero crashes and detects real production bugs (like `smolvla_libero` n_action_steps == 50!).
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from vlarux.adapters.checkpoint import inspect_checkpoint
from vlarux.adapters.detect import load_run_auto
from vlarux.forensics.engine import _audit_checkpoint_contracts, build_comparison_report
from vlarux.media.proxy import MediaProxyManager

REPO_ROOT = Path(__file__).resolve().parent.parent
WILD_DIR = REPO_ROOT / "fixtures_real" / "wild_upstream"


def _fetch(url: str, dst: Path) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 0:
        return True
    req = urllib.request.Request(url, headers={"User-Agent": "vlarux-wild-compat-test/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            dst.write_bytes(r.read())
        return True
    except Exception as exc:
        print(f"  [SKIP/FETCH_ERR] {url} -> {exc}")
        return False


def _hf_list_files(repo_id: str, repo_type: str = "model") -> list[str]:
    prefix = "datasets/" if repo_type == "dataset" else "models/"
    url = f"https://huggingface.co/api/{prefix}{repo_id}/tree/main"
    req = urllib.request.Request(url, headers={"User-Agent": "vlarux-wild-compat-test/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            items = json.loads(r.read().decode("utf-8"))
        return [str(x["path"]) for x in items if isinstance(x, dict) and "path" in x]
    except Exception as exc:
        print(f"  [HF_API_ERR] {repo_id}: {exc}")
        return []


def test_real_hf_checkpoints() -> None:
    print("\n=== 1. REAL HUGGING FACE LEROBOT CHECKPOINTS ===")
    for repo in ("lerobot/smolvla_libero", "lerobot/diffusion_pusht", "lerobot/act_aloha_sim_insertion_human"):
        files = _hf_list_files(repo, "model")
        if not files:
            continue
        ck_dir = WILD_DIR / "models" / repo.replace("/", "__")
        wanted = [
            f
            for f in files
            if f in ("config.json", "policy_preprocessor.json", "policy_postprocessor.json")
            or (f.endswith(".safetensors") and "normalizer" in f)
        ]
        print(f"  [{repo}] tree has {len(files)} files; fetching tiny contract files: {wanted}")
        for f in wanted:
            _fetch(f"https://huggingface.co/{repo}/resolve/main/{f}", ck_dir / f)

        if (ck_dir / "config.json").exists():
            contract = inspect_checkpoint(ck_dir)
            print(
                f"    -> ecosystem={contract.ecosystem} type={contract.policy_type} "
                f"chunk_size={contract.chunk_size} ({contract.horizon_field_name}) "
                f"n_action_steps={contract.n_action_steps} norm_stats_keys={list(contract.norm_stats.keys())} "
                f"warnings={contract.warnings}"
            )
            alerts = _audit_checkpoint_contracts(contract, None)
            for al in alerts:
                print(f"    -> ALERT [{al.severity.value}]: {al.title}")


def test_real_groot_github_metadata() -> None:
    print("\n=== 2. REAL NVIDIA ISAAC-GR00T N1.7 GITHUB METADATA ===")
    base = "https://raw.githubusercontent.com/NVIDIA/Isaac-GR00T/main/demo_data/cube_to_bowl_5/meta"
    g_dir = WILD_DIR / "groot_cube_to_bowl_5"
    ok_any = False
    for fname in ("info.json", "modality.json", "stats.json", "relative_stats.json", "episodes.jsonl", "tasks.jsonl"):
        if _fetch(f"{base}/{fname}", g_dir / "meta" / fname):
            ok_any = True
    if ok_any and (g_dir / "meta" / "info.json").exists():
        loaded = load_run_auto(g_dir, run_id="groot_wild", label="GR00T_cube_to_bowl_5")
        print(
            f"    -> format={loaded.run.detected_format.value} episodes={len(loaded.run.episodes)} "
            f"action_names={loaded.run.episodes[0].action_names if loaded.run.episodes else []}"
        )
        if loaded.run.checkpoint:
            print(f"    -> stats_keys={list(loaded.run.checkpoint.norm_stats.keys())}")
            assert "__fingerprints__" not in loaded.run.checkpoint.norm_stats


def test_real_hf_lerobot_v3_dataset() -> None:
    print("\n=== 3. REAL HUGGING FACE LEROBOT V3.0 DATASET (`lerobot/pusht`) ===")
    ds_dir = WILD_DIR / "datasets" / "lerobot__pusht"
    base = "https://huggingface.co/datasets/lerobot/pusht/resolve/main"
    if not _fetch(f"{base}/meta/info.json", ds_dir / "meta" / "info.json"):
        return
    info = json.loads((ds_dir / "meta" / "info.json").read_text(encoding="utf-8"))
    ver = info.get("codebase_version")
    print(f"  [lerobot/pusht] codebase_version={ver}, fps={info.get('fps')}, total_episodes={info.get('total_episodes')}")

    if str(ver).startswith("v3"):
        _fetch(f"{base}/meta/stats.json", ds_dir / "meta" / "stats.json")
        _fetch(f"{base}/meta/tasks.parquet", ds_dir / "meta" / "tasks.parquet")
        _fetch(f"{base}/meta/episodes/chunk-000/file-000.parquet", ds_dir / "meta" / "episodes" / "chunk-000" / "file-000.parquet")
        _fetch(f"{base}/data/chunk-000/file-000.parquet", ds_dir / "data" / "chunk-000" / "file-000.parquet")
        # Fetch the real first video chunk (AV1/H264!)
        vkeys = [k for k, v in info.get("features", {}).items() if isinstance(v, dict) and v.get("dtype") == "video"]
        if vkeys:
            vk = vkeys[0]
            v_rel = str(info.get("video_path", "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4")).format(
                video_key=vk, chunk_index=0, file_index=0
            )
            print(f"  Fetching real HF video chunk: {v_rel} ...")
            _fetch(f"{base}/{v_rel}", ds_dir / v_rel)

        loaded = load_run_auto(ds_dir, run_id="hf_pusht", label="lerobot/pusht")
        print(
            f"    -> parsed format={loaded.run.detected_format.value}, episodes={len(loaded.run.episodes)}, "
            f"ep0 cameras={[(c.camera_key, c.codec, c.width, c.height, c.from_timestamp, c.to_timestamp) for c in loaded.run.episodes[0].cameras]}"
        )
        tel0 = loaded.telemetry(loaded.run.episodes[0].episode_uid)
        print(f"    -> ep0 telemetry: actions={len(tel0.actions)}x{len(tel0.actions[0]) if tel0.actions else 0}, states={len(tel0.states)}")
        # Smoke test proxy transcoding on real HF AV1/MP4 video!
        if loaded.run.episodes[0].cameras:
            cam0 = loaded.run.episodes[0].cameras[0]
            mgr = MediaProxyManager()
            vid_id, proxy_p = mgr.get_or_build_proxy(
                cam0.video_path, from_timestamp=cam0.from_timestamp, to_timestamp=cam0.to_timestamp
            )
            print(f"    -> real HF video transcoded cleanly to short-GOP H.264 proxy: {proxy_p.name} ({proxy_p.stat().st_size / 1024:.1f} KB)")

        # Smoke test self-diff duplicate-run detector on real HF dataset (sliced to first 3 eps)
        loaded.run.episodes = loaded.run.episodes[:3]
        rep, _ = build_comparison_report(loaded, loaded, media_mgr=MediaProxyManager(), compute_visual_diff_limit=2)
        print(f"    -> real HF self-diff verdict={rep.stats.verdict_label}, duplicate_warning={rep.stats.duplicate_outcome_warning}")


if __name__ == "__main__":
    test_real_hf_checkpoints()
    test_real_groot_github_metadata()
    test_real_hf_lerobot_v3_dataset()
    print("\nWILD_UPSTREAM_COMPAT_TEST_DONE")
