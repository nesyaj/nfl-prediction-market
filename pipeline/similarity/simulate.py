"""Run null draws: generate, check margins, summarize, and cache (docs/analytics/similarity.md 4.2).

A draw is identified by (window, null, multiplier, draw index). Its seed comes from those values,
so the result does not depend on the number of workers, the order of execution, or the machine.

Each draw keeps only:
    topk   per-wallet top-k mean Jaccard (needed for lift, percentile, p-value)
    stats  population statistics (band means, identical-wallet count, neighbour pairs, perturbation)
No pair and no null matrix is kept.

Cache: data/local/similarity/cache/<key>/ holds one small .npz per draw. The key covers the
cache format, the incidence content, the similarity parameters, and the base seed, so a changed input or
definition never reuses old draws. Use --no-cache to recompute everything.
"""

import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from pipeline.similarity import metrics, nulls

CACHE_FORMAT = 2           # bump when nulls.py or the draw statistics change
BANDS = ((3, 3), (4, 5), (6, 10), (11, 20), (21, None))


def band_label(lo, hi):
    return f"{lo}" if lo == hi else (f"{lo}+" if hi is None else f"{lo}-{hi}")


def band_masks(degree):
    out = {}
    for lo, hi in BANDS:
        out[band_label(lo, hi)] = (degree >= lo) & (degree <= (hi if hi is not None else np.iinfo(np.int64).max))
    return out


def population_stats(summ, degree):
    """Population statistics from wallet_summaries output (cohort rows)."""
    topk = summ["topk_jaccard"].to_numpy()
    stats = {"mean_topk": float(topk.mean()) if len(topk) else float("nan"),
             "mean_max_jaccard": float(summ["max_jaccard"].mean()) if len(topk) else float("nan"),
             "identical_wallets": int((summ["n_identical"] > 0).sum()),
             "neighbour_pairs": int(summ["n_neighbours"].sum() // 2),
             "wallets_with_neighbour": int((summ["n_neighbours"] > 0).sum())}
    for label, mask in band_masks(degree).items():
        if mask.any():                       # empty bands are omitted (degree is fixed across draws)
            stats[f"mean_topk_deg_{label}"] = float(topk[mask].mean())
    return stats


def evaluate(inc, rows, null, sim, block_rows):
    """Summaries for one null draw (margins checked first, VC6)."""
    null_inc = nulls.to_incidence(inc, rows)
    nulls.check_margins(inc, null_inc, null)
    summ = metrics.wallet_summaries(null_inc, sim["k"], sim["tau"], sim["min_shared"], block_rows)
    stats = population_stats(summ, inc.degree)
    stats["perturbation"] = nulls.perturbation(inc, null_inc)
    return summ["topk_jaccard"].to_numpy(), stats


# ------------------------------------------------------------------ cache

def cache_key(incidence_sha256, sim, seed):
    """Draw results depend on the incidence, the similarity parameters, and the base seed (and on the
    null definitions, which change only with a cache-format version bump)."""
    text = json.dumps({"cache_format": CACHE_FORMAT, "incidence": incidence_sha256, "seed": seed,
                       "sim": {k: sim[k] for k in ("min_degree", "min_shared", "k", "tau")}}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def _cache_file(cache_dir, job):
    window, null, mult, r = job
    return Path(cache_dir) / f"{window}_{null}_c{mult}_r{r:04d}.npz"


def _read_cache(path):
    with np.load(path, allow_pickle=False) as z:
        return z["topk"].copy(), json.loads(str(z["stats"]))


def _write_cache(path, topk, stats):
    tmp = path.with_suffix(".tmp.npz")
    np.savez(tmp, topk=topk, stats=np.array(json.dumps(stats)))
    os.replace(tmp, path)


# ------------------------------------------------------------------ workers

_STATE = {}


def _init(incs, sim, block_rows, base_seed):
    _STATE.update(incs=incs, sim=sim, block_rows=block_rows, base_seed=base_seed)


def _run_job(job):
    window, null, mult, r = job
    inc = _STATE["incs"][window]
    seed = nulls.draw_seed(_STATE["base_seed"], window, null, mult, r)
    rows = nulls.generate(inc, null, mult, seed)
    return job, evaluate(inc, rows, null, _STATE["sim"], _STATE["block_rows"])


def run_draws(incs, jobs, sim, block_rows, base_seed, workers=1, cache_dir=None, log=None):
    """{job: (topk, stats)} for every job (window, null, multiplier, draw)."""
    results, todo = {}, []
    if cache_dir is not None:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
    for job in jobs:
        path = _cache_file(cache_dir, job) if cache_dir is not None else None
        if path is not None and path.exists():
            results[job] = _read_cache(path)
        else:
            todo.append(job)
    if log and jobs:
        log.info(f"null draws: {len(jobs) - len(todo):,} cached, {len(todo):,} to compute with {workers} worker(s)")

    def keep(job, out):
        results[job] = out
        if cache_dir is not None:
            _write_cache(_cache_file(cache_dir, job), *out)

    if workers <= 1 or len(todo) <= 1:
        _init(incs, sim, block_rows, base_seed)
        for i, job in enumerate(todo, 1):
            keep(*_run_job(job))
            if log and i % 100 == 0:
                log.info(f"  {i:,}/{len(todo):,} draws")
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init,
                                 initargs=(incs, sim, block_rows, base_seed)) as pool:
            for i, (job, out) in enumerate(pool.map(_run_job, todo, chunksize=4), 1):
                keep(job, out)
                if log and i % 100 == 0:
                    log.info(f"  {i:,}/{len(todo):,} draws")
    return results


def stack(results, window, null, mult, draws):
    """(R x n) topk matrix and list of stats dicts, in draw order."""
    topk = np.vstack([results[(window, null, mult, r)][0] for r in range(draws)])
    stats = [results[(window, null, mult, r)][1] for r in range(draws)]
    return topk, stats
