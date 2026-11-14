"""Agent 2 evaluation: Monte Carlo GPS-outage experiment.

For each path type (straight, turning) and outage length (30/60/120/180 s),
runs N seeds of: 100 s with GPS -> outage -> 60 s with GPS. Compares at the
end of the outage:
  * Agent 2 (GPS/INS EKF, INS-only during the outage)
  * naive dead reckoning (INS integration, no bias estimation)
  * last-fix hold (position frozen at the last GPS fix)
and records the 95 % error bound, position NEES (filter consistency) and the
time to return within 10 m after GPS comes back.

Outputs (new folder): results/navigation/
  outage_runs.csv      one row per run
  outage_summary.csv   mean / 95th percentile per path x outage length

Run from the repository root:
    venv\\Scripts\\python.exe scripts\\evaluate_navigation.py [--seeds 50]
"""

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.simulation.nav_harness import run_navigation  # noqa: E402
from src.simulation.path import RoutePath  # noqa: E402

OUTPUT_DIR = ROOT / "results" / "navigation"
OUTAGES = [30, 60, 120, 180]
GPS_BEFORE, GPS_AFTER = 100, 60
SPEED_KMH = 120
PATHS = {
    "straight": RoutePath([(1, 10), (29, 10)], SPEED_KMH),
    # zig-zag with a turn roughly every 85 s, so every outage contains turns
    "turning": RoutePath([(1, 9), (3, 11), (5, 9), (7, 11), (9, 9), (11, 11), (13, 9),
                          (15, 11), (17, 9), (19, 11), (21, 9), (23, 11)], SPEED_KMH),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=50)
    args = parser.parse_args()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    rows = []
    start = time.time()
    for path_name, path in PATHS.items():
        for outage in OUTAGES:
            t0, t1 = GPS_BEFORE, GPS_BEFORE + outage
            for seed in range(args.seeds):
                r = run_navigation(path, t1 + GPS_AFTER, outages=[(t0, t1)], seed=1000 + seed)
                end = t1 - 1
                after = r["error_m"][t1:]
                within = np.nonzero(after < 10.0)[0]
                rows.append({
                    "path": path_name, "outage_s": outage, "seed": seed,
                    "ekf_error_m": r["error_m"][end],
                    "naive_dr_error_m": r["naive_error_m"][end],
                    "last_fix_hold_error_m": r["hold_error_m"][end],
                    "a95_bound_m": r["a95_m"][end],
                    "within_95_bound": bool(r["error_m"][end] <= r["a95_m"][end]),
                    "nees": r["nees"][end],
                    "recovery_s": float(within[0]) if len(within) else np.nan,
                    "gps_error_mean_m": float(np.mean(r["error_m"][1:t0])),
                })
            print(f"  {path_name:8s} outage {outage:3d} s: {args.seeds} runs done ({time.time() - start:.0f}s)", flush=True)

    runs = pd.DataFrame(rows)
    runs.to_csv(OUTPUT_DIR / "outage_runs.csv", index=False)

    def p95(s):
        return float(np.percentile(s, 95))

    summary = runs.groupby(["path", "outage_s"]).agg(
        runs=("seed", "count"),
        ekf_mean_m=("ekf_error_m", "mean"), ekf_p95_m=("ekf_error_m", p95),
        naive_dr_mean_m=("naive_dr_error_m", "mean"), naive_dr_p95_m=("naive_dr_error_m", p95),
        hold_mean_m=("last_fix_hold_error_m", "mean"),
        a95_bound_mean_m=("a95_bound_m", "mean"),
        within_95_bound=("within_95_bound", "mean"),
        mean_nees=("nees", "mean"),
        recovery_mean_s=("recovery_s", "mean"), recovery_max_s=("recovery_s", "max"),
        gps_phase_error_mean_m=("gps_error_mean_m", "mean"),
    ).reset_index()
    summary.to_csv(OUTPUT_DIR / "outage_summary.csv", index=False)

    pd.set_option("display.width", 220)
    print("\n========== AGENT 2 OUTAGE EVALUATION (end-of-outage horizontal error) ==========")
    print(summary.round(2).to_string(index=False))
    print(f"\nSaved: {OUTPUT_DIR / 'outage_runs.csv'} and outage_summary.csv")
    print("Ideal mean NEES = 2.0 (2-dof); 'within_95_bound' ideally ~0.95.")


if __name__ == "__main__":
    main()
