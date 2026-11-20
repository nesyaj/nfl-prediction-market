"""Package 4 timing pilot and runtime / memory benchmark for community detection (Q3, D-032).

    python -m pipeline.similarity.community_pilot                 # snapshot from the config (auto: Gold, else local)
    python -m pipeline.similarity.community_pilot --source local

For each window it times the observed projection, graph build, one Leiden run, one Louvain run, and
`pilot_draws` complete null draws per null model (N2 and N1). Pilot draws use separate draw indices
(100000 and up) and are discarded; they never enter a significance test. Observed and null
modularity values are NOT recorded here, so the draw count is chosen without seeing any result.

The pre-specified rule in config communities.nulls (target_draws, min_draws, budget_minutes) turns
the timings into a recommended draw count. The config value `draws` is set from that before 08 is run.

Writes <snapshot_root>/community_pilot_<run_id>.json: timings per stage, peak resident memory after
each window, edge counts, projected wall time for the whole notebook, and the recommended R. One
process, one graph in memory at a time (the same memory pattern as notebook 08).
"""

import argparse
import gc
import json
import platform
import time
from pathlib import Path

import numpy as np

from pipeline.similarity import communities as cm
from pipeline.similarity import incidence, provenance, snapshot

PILOT_DRAW_OFFSET = 100000


def time_window(wm, window, s, inc_sha, leiden_base, pilot_draws):
    out = {"window": window}
    t = time.perf_counter()
    inc = incidence.build_incidence(wm, window, s["min_degree"])
    out["cohort"] = int(inc.n)
    out["seconds_incidence"] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    proj = cm.project(inc, s["graph"]["min_shared"], s["graph"]["block_rows"])
    out["seconds_projection"] = round(time.perf_counter() - t, 3)
    out["edges"] = proj.m
    out["edge_arrays_mb"] = round(proj.nbytes / 2**20, 1)
    t = time.perf_counter()
    g = cm.to_graph(proj)
    out["seconds_graph_build"] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    cm.run_leiden(g, cm.seed_for(leiden_base, "pilot", window), s["algorithm"])      # result discarded
    out["seconds_leiden"] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    cm.run_louvain(g, cm.seed_for(leiden_base, "pilot-louvain", window), s["algorithm"])
    out["seconds_louvain"] = round(time.perf_counter() - t, 3)
    out["peak_memory_mb_after_observed"] = provenance.peak_memory_mb()
    del g, proj
    gc.collect()
    for null in (s["nulls"]["primary"], s["nulls"]["secondary"]):
        d = cm.null_distribution(inc, null, s, pilot_draws, inc_sha, leiden_base, cache_dir=None,
                                 first_draw=PILOT_DRAW_OFFSET)
        out[f"null_{null}"] = {"draws_timed": int(len(d)),
                               "seconds_per_draw_mean": round(float(d.seconds.mean()), 3),
                               "seconds_per_draw_max": round(float(d.seconds.max()), 3),
                               "seconds_null_matrix_mean": round(float(d.seconds_null_matrix.mean()), 3),
                               "seconds_projection_mean": round(float(d.seconds_projection.mean()), 3),
                               "seconds_leiden_mean": round(float(d.seconds_leiden.mean()), 3),
                               "edges_mean": float(d.edges.mean())}
        gc.collect()
    out["peak_memory_mb_after_nulls"] = provenance.peak_memory_mb()
    return out


def projected_minutes(windows, s, draws):
    """Whole-notebook projection at R = draws: seeds + Louvain + nulls + halves (halves ~ observed cost)."""
    total = 0.0
    for w in windows:
        obs = w["seconds_projection"] + w["seconds_graph_build"]
        total += obs + int(s["seeds"]["n_seeds"]) * w["seconds_leiden"] + w["seconds_louvain"]
        total += 2 * (obs + w["seconds_leiden"])                      # odd and even halves (upper bound)
        for null in (s["nulls"]["primary"], s["nulls"]["secondary"]):
            total += draws * w[f"null_{null}"]["seconds_per_draw_mean"]
    return total / 60


def main(argv=None):
    from pipeline.common.run_context import new_run_id, utc_now_iso
    from pipeline.features.analysis_config import load_config

    parser = argparse.ArgumentParser(description="Timing pilot for Package 4 community detection")
    parser.add_argument("--source", choices=("auto", "gold", "local"), help="snapshot source (default: config)")
    parser.add_argument("--snapshot-root", help="default: communities.snapshot_root in the config")
    parser.add_argument("--out", help="output directory (default: the snapshot root)")
    args = parser.parse_args(argv)

    cfg = load_config()
    s = cm.settings(cfg)
    snap = snapshot.load_snapshot(cfg, root=Path(args.snapshot_root) if args.snapshot_root else None,
                                  source=args.source)
    inc_sha = snap.manifest["incidence_content_sha256"]
    run_id = new_run_id("community_pilot")
    started = utc_now_iso()
    t0 = time.perf_counter()
    windows = []
    for w in s["windows"]:
        print(f"[pilot] window {w} ...", flush=True)
        windows.append(time_window(snap.wm, w, s, inc_sha, cfg.seed, int(s["nulls"]["pilot_draws"])))
        print(f"[pilot] {json.dumps(windows[-1])}", flush=True)
    per_draw_all = sum(w[f"null_{n}"]["seconds_per_draw_mean"] for w in windows
                       for n in (s["nulls"]["primary"], s["nulls"]["secondary"]))
    rec, minutes, reason = cm.recommended_draws(per_draw_all, s["nulls"])
    import igraph
    import scipy
    report = {
        "run_id": run_id, "dataset": "community_timing_pilot", "decision": "D-032 (Q3)",
        "started_utc": started, "seconds_total": round(time.perf_counter() - t0, 1),
        "snapshot": {"path": str(snap.path), "source": snap.source, "incidence_content_sha256": inc_sha},
        "machine": {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
                    "processor": platform.processor(), "igraph": igraph.__version__, "numpy": np.__version__,
                    "scipy": scipy.__version__},
        **provenance.provenance(snapshot.REPO),
        "rule": {k: s["nulls"][k] for k in ("target_draws", "min_draws", "budget_minutes", "pilot_draws")},
        "windows": windows,
        "seconds_one_draw_all_nulls_and_windows": round(per_draw_all, 3),
        "recommended_draws": rec, "projected_null_minutes_at_recommended": round(minutes, 1), "reason": reason,
        "config_draws": int(s["nulls"]["draws"]),
        "projected_notebook_minutes_at_config_draws": round(projected_minutes(windows, s, int(s["nulls"]["draws"])), 1),
        "peak_memory_mb": provenance.peak_memory_mb(),
        "note": "Timings only. No observed or null modularity is recorded, so R is fixed before any comparison.",
    }
    out_dir = Path(args.out) if args.out else snap.path.parent
    path = out_dir / f"community_pilot_{run_id.removeprefix('community_pilot_')}.json"
    path.write_text(json.dumps(report, indent=2, default=str))
    print(f"[pilot] recommended R = {rec} ({reason}); config draws = {report['config_draws']}; "
          f"projected notebook time {report['projected_notebook_minutes_at_config_draws']} min; "
          f"peak memory {report['peak_memory_mb']} MB; wrote {path}")
    if rec is None:
        return 1
    if rec < int(s["nulls"]["draws"]):
        print("[pilot] WARNING: config draws exceeds this machine's recommendation; R stays as configured "
              "(changing it needs a decision entry before 08 is run).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
