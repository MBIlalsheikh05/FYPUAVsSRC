"""Agent 3 evaluation: Monte Carlo jamming experiment on the 915 MHz link.

Geometry: GCS at the origin, UAV holding at distance D (5 / 10 / 20 km), a
jammer zone (radius 3 km) centred 1.5 km beyond the UAV. The jammer is on for
120 s (t = 20..140). Each cell is run with three strategies on identical
seeds:
  static    - no mitigation (fixed radio settings)
  afh_only  - ablation: adaptive frequency hopping only
  agent     - Agent 3 full recovery ladder

Metrics during jamming: packet delivery ratio (PDR), service availability
(share of seconds with PDR >= 90 %), time to restore (first time PDR >= 90 %
holds for 3 s), throughput, and the mitigations Agent 3 used.

Outputs (new folder): results/communication/
  comm_runs.csv      one row per run
  comm_summary.csv   mean / percentile per jammer mode x distance x strategy

Run from the repository root:
    venv\\Scripts\\python.exe scripts\\evaluate_comm_recovery.py [--seeds 50]
"""

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.simulation.comm_harness import jammer, run_comm  # noqa: E402

OUTPUT_DIR = ROOT / "results" / "communication"
MODES = ["partial", "random_hop", "follower", "barrage"]
DISTANCES_KM = [5, 10, 20]
STRATEGIES = ["static", "afh_only", "agent"]
JAM_START, JAM_END, DURATION = 20, 140, 160


def time_to_restore(pdr):
    window = pdr[JAM_START:JAM_END]
    ok = window >= 0.9
    for i in range(len(ok) - 2):
        if ok[i] and ok[i + 1] and ok[i + 2]:
            return float(i)
    return np.nan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=50)
    args = parser.parse_args()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    rows = []
    start = time.time()
    jam_on = lambda t: JAM_START <= t < JAM_END  # noqa: E731
    for mode in MODES:
        for dist in DISTANCES_KM:
            pos = lambda t, d=dist: (float(d), 0.0)  # noqa: E731
            for seed in range(args.seeds):
                for strategy in STRATEGIES:
                    r = run_comm(pos, DURATION, [jammer(mode, x_km=dist + 1.5)], jam_on,
                                 seed=5000 + seed, strategy=strategy)
                    window = slice(JAM_START, JAM_END)
                    actions = sorted({a.split(":")[0].split(" →")[0] for a in r["action"][window]
                                      if a not in ("-", "Monitoring", "Mitigation exhausted", "Step-down rolled back")})
                    rows.append({
                        "mode": mode, "distance_km": dist, "strategy": strategy, "seed": seed,
                        "pdr": float(r["pdr"][window].mean()),
                        "availability": float((r["pdr"][window] >= 0.9).mean()),
                        "time_to_restore_s": time_to_restore(r["pdr"]),
                        "throughput_kbps": float(r["throughput_kbps"][window].mean()),
                        "pdr_after": float(r["pdr"][JAM_END + 5:].mean()),
                        "lost_s": int((r["state"][window] == "LOST").sum()),
                        "actions": "; ".join(actions),
                    })
            print(f"  {mode:10s} {dist:2d} km: done ({time.time() - start:.0f}s)", flush=True)

    runs = pd.DataFrame(rows)
    runs.to_csv(OUTPUT_DIR / "comm_runs.csv", index=False)

    summary = runs.groupby(["mode", "distance_km", "strategy"]).agg(
        runs=("seed", "count"),
        pdr_mean=("pdr", "mean"),
        pdr_p10=("pdr", lambda s: float(np.percentile(s, 10))),
        availability=("availability", "mean"),
        restored_share=("time_to_restore_s", lambda s: float(s.notna().mean())),
        time_to_restore_median_s=("time_to_restore_s", "median"),
        throughput_kbps=("throughput_kbps", "mean"),
        lost_s_mean=("lost_s", "mean"),
        pdr_after=("pdr_after", "mean"),
    ).reset_index()
    summary["strategy"] = pd.Categorical(summary["strategy"], STRATEGIES)
    summary = summary.sort_values(["mode", "distance_km", "strategy"])
    summary.to_csv(OUTPUT_DIR / "comm_summary.csv", index=False)

    pd.set_option("display.width", 220)
    print("\n========== AGENT 3 — 915 MHz LINK UNDER JAMMING (120 s exposure) ==========")
    print(summary.round(3).to_string(index=False))

    agent_actions = runs[runs.strategy == "agent"].groupby("mode")["actions"].agg(
        lambda s: pd.Series("; ".join(s).split("; ")).value_counts().head(5).to_dict())
    print("\nMost used Agent 3 mitigations per jammer mode:")
    for mode, counts in agent_actions.items():
        print(f"  {mode:10s} {counts}")
    print(f"\nSaved: {OUTPUT_DIR / 'comm_runs.csv'} and comm_summary.csv")


if __name__ == "__main__":
    main()
