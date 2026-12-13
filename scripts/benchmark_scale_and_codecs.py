"""500-Episode Multi-Task LIBERO-Scale (10 tasks x 50 seeds x 100 steps x 14 DoF) Stress Benchmark.

Measures real end-to-end ingestion, 10-task BH-FDR statistics, DTW/First-Divergence,
Top-14 DoF ranking, and inline forensics wall-clock time on native Windows 11.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from pathlib import Path

import numpy as np

from vlarux.adapters.detect import load_run_auto
from vlarux.forensics.engine import build_comparison_report
from vlarux.media.proxy import MediaProxyManager


def _create_500_ep_allenai_db(root: Path, fail_tasks: set[int], seed_offset: int = 0) -> None:
    root.mkdir(parents=True, exist_ok=True)
    db = root / "recording-libero500.sqlite"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE episode_results (
            sid TEXT, eid TEXT, eval_id TEXT, task_name TEXT, episode_id INTEGER,
            status TEXT, metrics TEXT, steps INTEGER, elapsed_sec REAL,
            context TEXT, jsonl_path TEXT, failure_reason TEXT, failure_detail TEXT,
            PRIMARY KEY (sid, eid)
        );
        CREATE TABLE step_rows (sid TEXT, eid TEXT, step_id INTEGER, fields TEXT, PRIMARY KEY (sid, eid, step_id));
        """
    )
    rng = np.random.default_rng(100 + seed_offset)
    ep_rows = []
    step_rows = []
    for t_idx in range(10):
        t_name = f"libero_spatial_task_{t_idx:02d}"
        for ep in range(50):
            if t_idx in fail_tasks:
                succ = bool(ep >= 28)  # Heavy regression on targeted tasks!
            else:
                succ = bool(ep >= 8)  # 84% baseline SR
            eid = f"t{t_idx}_e{ep}"
            ep_rows.append(
                (
                    "s0",
                    eid,
                    "libero500",
                    t_name,
                    ep,
                    "success" if succ else "fail",
                    json.dumps({"success": succ}),
                    80,
                    4.0,
                    json.dumps({"task_idx": t_idx, "seed": t_idx * 1000 + ep}),
                    None,
                    None,
                    None,
                )
            )
            # 80 steps x 14-DoF bimanual actions
            t_axis = np.linspace(0.0, 1.0, 80)
            base_act = np.sin(t_axis[:, None] * np.linspace(1.0, 3.0, 14)[None, :]) * 0.4
            if not succ and t_idx in fail_tasks:
                base_act[35:, 2] += 0.75  # Diverges sharply at step 35 on DoF 2
            noise = rng.normal(0.0, 0.01, size=base_act.shape)
            acts = np.round(base_act + noise, 4).tolist()
            for s in range(80):
                step_rows.append(
                    ("s0", eid, s, json.dumps({"reward": 1.0 if (succ and s == 79) else 0.0, "done": s == 79, "action": acts[s]}))
                )
    conn.executemany("INSERT INTO episode_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", ep_rows)
    conn.executemany("INSERT INTO step_rows VALUES (?,?,?,?)", step_rows)
    conn.commit()
    conn.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="vlarux_500_") as td:
        root = Path(td)
        t_gen = time.perf_counter()
        _create_500_ep_allenai_db(root / "libero_a", fail_tasks=set(), seed_offset=0)
        _create_500_ep_allenai_db(root / "libero_b", fail_tasks={1, 4, 7}, seed_offset=1)
        print(f"Generated 2 x 500-episode (80,000 step rows x 14-DoF) SQLite DBs in {time.perf_counter() - t_gen:.2f}s")

        t0 = time.perf_counter()
        la = load_run_auto(root / "libero_a", run_id="a", label="libero_ckpt_30k")
        lb = load_run_auto(root / "libero_b", run_id="b", label="libero_ckpt_50k")
        t_load = time.perf_counter() - t0

        t1 = time.perf_counter()
        rep, _ = build_comparison_report(la, lb, media_mgr=MediaProxyManager(cache_dir=root / "c"))
        t_diff = time.perf_counter() - t1

        st = rep.stats
        print(
            f"500-EPISODE BENCHMARK RESULTS:\n"
            f"  Ingest time : {t_load:.2f}s\n"
            f"  Diff+DTW    : {t_diff:.2f}s\n"
            f"  Total       : {t_load + t_diff:.2f}s\n"
            f"  Paired eps  : {st.n_paired} (A✓B✗={st.a_pass_b_fail}, A✗B✓={st.a_fail_b_pass})\n"
            f"  SR A vs B   : {st.run_a.success_rate * 100:.1f}% vs {st.run_b.success_rate * 100:.1f}% ({st.delta_pp:+.1f}pp)\n"
            f"  McNemar p   : {st.mcnemar_exact_p:.3e} | Stratified p: {st.stratified_hypergeom_p:.3e}\n"
            f"  Verdict     : {st.verdict_label}\n"
            f"  Top-3 BH-FDR regressed tasks:"
        )
        for row in st.per_task[:3]:
            print(f"    {row.task_name}: Δ={row.delta_pp:+.1f}pp, A✓B✗={row.a_pass_b_fail}, p={row.mcnemar_p:.3e}, FDR q={row.fdr_q:.3e}")

        assert st.n_paired == 500
        assert st.verdict_label == "SIGNIFICANT REGRESSION"
        assert st.per_task[0].fdr_q < 0.01
        assert (t_load + t_diff) < 15.0, f"500-episode pipeline too slow: {t_load + t_diff:.2f}s"
        print("BENCHMARK_500_EPISODES_PASSED")


if __name__ == "__main__":
    main()
