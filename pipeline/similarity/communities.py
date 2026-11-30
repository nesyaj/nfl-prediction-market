"""Package 4: co-participation communities on the wallet participation graph (notebook 08, D-032).

    from pipeline.similarity import communities as cm
    s = cm.settings(cfg)                                   # config `communities` section, checked
    inc = incidence.build_incidence(wm, "all", s["min_degree"])
    proj = cm.project(inc, s["graph"]["min_shared"], s["graph"]["block_rows"])   # edges, in memory only
    g = cm.to_graph(proj)
    labels, q = cm.leiden_partition(g, proj, seed, s["algorithm"])

Inputs are ONLY the wallet x market incidence (pipeline/similarity/incidence.py). Nothing in this
module reads behavioural features, cluster labels, or experiment lists, and nothing here imports the
feature dataset (catalog 4.5; checked by tests/test_package4.py).

Graph (Q1). Nodes are cohort wallets of one window. An undirected edge joins two wallets that share
at least `min_shared` (3) markets; its weight is their Jaccard J_ij = s_ij / (d_i + d_j - s_ij),
computed in float64 from integers exactly as in Phase C. Edges are built from X @ X.T in row blocks
(only the upper triangle is kept) and exist only in memory: no wallet pair is ever written to disk.

Communities (Q2, Q9). Leiden (Traag et al. 2019) maximising modularity at resolution 1 (igraph
community_leiden), iterated until the partition stops improving. Louvain (igraph community_multilevel)
on the same graph is a cross-check. igraph draws random numbers from Python's `random` module, so a
seed set with random.seed() makes a run reproducible on every machine; the module's previous state
is restored afterwards.

Labels. Wallets with no edge (isolated) get -1: they are not in any community. Communities are
numbered 0, 1, ... from largest to smallest (ties: the community holding the earliest wallet in sort
order). Numbers carry no other meaning.

Significance (Q3). The SAME procedure (projection, graph, one Leiden run) is applied to null
incidence matrices from pipeline/similarity/nulls.py (N2 primary, N1 secondary). Null draw r uses
the Phase C seed and multiplier, so its matrix is exactly Phase C null draw r. Observed modularity
is compared with the null distribution; p = (1 + #{Q_null >= Q_obs}) / (R + 1).

Stability. Seeds: pairwise ARI between Leiden runs with different seeds and, per community, the
mean best-match Jaccard against the reference seed. Halves (Q4): the graph is rebuilt on odd weeks
and on even weeks, and partitions are compared on shared wallets.
"""

import hashlib
import json
import random
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import igraph as ig
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

from pipeline.similarity import empirical, incidence, nulls

COMMUNITIES_VERSION = "1.0.0"
ISOLATED = -1
NOTEBOOK = "08_graph_communities"

ig.set_random_number_generator(random)        # explicit: igraph uses Python's random module


class CommunityError(Exception):
    pass


# --------------------------------------------------------------------------------------------- config

def settings(cfg):
    """The `communities` section of the analysis config, with basic checks."""
    s = (cfg.raw if hasattr(cfg, "raw") else cfg).get("communities")
    if not s:
        raise CommunityError("config has no `communities` section (Package 4)")
    if set(s["windows"]) - set(incidence.WINDOWS):
        raise CommunityError(f"unknown windows {s['windows']}")
    if s["graph"]["weight"] != "jaccard":
        raise CommunityError("graph.weight must be jaccard (Q1)")
    a = s["algorithm"]
    if a["method"] != "leiden" or a["objective"] != "modularity":
        raise CommunityError("algorithm must be Leiden with the modularity objective (Q2)")
    if float(a["resolution"]) != 1.0:
        raise CommunityError("resolution must be 1 (Q9)")
    n = s["nulls"]
    if n["primary"] not in nulls.NULLS or n["secondary"] not in nulls.NULLS:
        raise CommunityError("unknown null model")
    if not (int(n["min_draws"]) <= int(n["draws"]) <= int(n["target_draws"])):
        raise CommunityError("nulls.draws must lie between min_draws and target_draws (pilot rule)")
    c = s["criteria"]
    if not c["community_weak_jaccard"] <= c["community_stable_jaccard"]:
        raise CommunityError("community_weak_jaccard must not exceed community_stable_jaccard")
    if set(s["halves"]["odd"]) & set(s["halves"]["even"]):
        raise CommunityError("halves overlap")
    return s


def seed_for(base, *keys):
    """Deterministic child seed from a base seed and text keys. Same formula as
    pipeline.features.clustering.seed_for (checked by a test), repeated here so this module does not
    import the behavioural clustering code."""
    words = [int(base)] + [zlib.crc32(str(k).encode()) for k in keys]
    return int(np.random.SeedSequence(words).generate_state(1)[0])


# ----------------------------------------------------------------------------------------- projection

@dataclass
class Projection:
    """Weighted threshold graph of one window, in memory only. src < dst (upper triangle)."""
    window: str
    wallets: np.ndarray
    src: np.ndarray            # int32
    dst: np.ndarray            # int32
    shared: np.ndarray         # int16 shared-market counts s_ij
    weight: np.ndarray         # float64 Jaccard
    min_shared: int

    @property
    def n(self):
        return len(self.wallets)

    @property
    def m(self):
        return int(len(self.src))

    @property
    def nbytes(self):
        return int(self.src.nbytes + self.dst.nbytes + self.shared.nbytes + self.weight.nbytes)

    def degree(self):
        return np.bincount(self.src, minlength=self.n) + np.bincount(self.dst, minlength=self.n)

    def isolated(self):
        return self.degree() == 0


def project(inc, min_shared=3, block_rows=1024):
    """Edges with s_ij >= min_shared and Jaccard weights, from X @ X.T in row blocks.

    Memory per block is block_rows x n x 4 bytes for the shared counts (about 30 MB at 1,024 x 7,367);
    only the qualifying upper-triangle entries leave the block."""
    if min_shared < 1:
        raise CommunityError("min_shared must be at least 1")
    if block_rows < 1:
        raise CommunityError("block_rows must be at least 1")
    X = inc.X
    XT = X.T.tocsc()
    d = inc.degree.astype(np.int64)
    parts = []
    for start in range(0, inc.n, block_rows):
        stop = min(inc.n, start + block_rows)
        S = (X[start:stop] @ XT).toarray()
        r, c = np.nonzero(S >= min_shared)
        rg = r + start
        keep = c > rg                                 # upper triangle; drops self-pairs
        r, rg, c = r[keep], rg[keep], c[keep]
        s = S[r, c].astype(np.int64)
        w = s / (d[rg] + d[c] - s)                    # float64 from integers (correctly rounded)
        parts.append((rg.astype(np.int32), c.astype(np.int32), s.astype(np.int16), w))
        del S
    if parts:
        src, dst, sh, w = (np.concatenate(p) for p in zip(*parts))
    else:
        src = dst = np.zeros(0, np.int32)
        sh, w = np.zeros(0, np.int16), np.zeros(0)
    return Projection(inc.window, inc.wallets, src, dst, sh, w, int(min_shared))


def to_graph(proj):
    """igraph Graph with the Jaccard weight as edge attribute `weight`."""
    g = ig.Graph(n=proj.n, edges=np.column_stack([proj.src, proj.dst]) if proj.m else [], directed=False)
    g.es["weight"] = proj.weight.tolist() if proj.m else []
    return g


def graph_summary(proj):
    """Size, isolated wallets, connected components, degree and weight distribution."""
    deg = proj.degree()
    iso = deg == 0
    A = sparse.coo_matrix((np.ones(proj.m, dtype=np.int8), (proj.src, proj.dst)), shape=(proj.n, proj.n))
    n_comp, comp = connected_components(A, directed=False)
    sizes = np.bincount(comp[~iso]) if (~iso).any() else np.array([0])
    sizes = sizes[sizes > 0]
    possible = proj.n * (proj.n - 1) / 2
    q = (lambda a, p: float(np.percentile(a, p)) if len(a) else None)
    return {
        "window": proj.window, "wallets": int(proj.n), "edges": proj.m,
        "density": float(proj.m / possible) if possible else 0.0,
        "isolated_wallets": int(iso.sum()), "isolated_share": float(iso.mean()) if proj.n else 0.0,
        "components_excluding_isolated": int(len(sizes)),
        "largest_component_wallets": int(sizes.max()) if len(sizes) else 0,
        "largest_component_share": float(sizes.max() / proj.n) if len(sizes) else 0.0,
        "degree_median": q(deg, 50), "degree_p05": q(deg, 5), "degree_p95": q(deg, 95), "degree_max": int(deg.max()),
        "weight_mean": float(proj.weight.mean()) if proj.m else None,
        "weight_median": q(proj.weight, 50), "weight_p95": q(proj.weight, 95),
        "edge_memory_mb": round(proj.nbytes / 2**20, 1),
    }


# ----------------------------------------------------------------------------------------- detection

def _seeded(seed, fn):
    state = random.getstate()
    random.seed(int(seed))
    try:
        return fn()
    finally:
        random.setstate(state)


def run_leiden(g, seed, alg):
    return _seeded(seed, lambda: g.community_leiden(
        objective_function="modularity", weights="weight", resolution=float(alg["resolution"]),
        beta=float(alg.get("beta", 0.01)), n_iterations=int(alg.get("n_iterations", -1))).membership)


def run_louvain(g, seed, alg):
    return _seeded(seed, lambda: g.community_multilevel(weights="weight",
                                                        resolution=float(alg["resolution"])).membership)


def modularity(g, membership, resolution=1.0):
    """Weighted Newman-Girvan modularity of a membership (isolated wallets contribute nothing)."""
    if g.ecount() == 0:
        return 0.0
    return float(g.modularity(list(membership), weights="weight", resolution=float(resolution)))


def canonical_labels(membership, isolated):
    """Isolated wallets -> -1; communities renumbered by size (largest 0), ties by earliest wallet."""
    m = np.asarray(membership, dtype=np.int64)
    out = np.full(len(m), ISOLATED, dtype=np.int64)
    keep = ~np.asarray(isolated, dtype=bool)
    if not keep.any():
        return out
    ids, first, counts = np.unique(m[keep], return_index=True, return_counts=True)
    order = np.lexsort((first, -counts))
    mapping = np.full(int(ids.max()) + 1, -1, dtype=np.int64)
    mapping[ids[order]] = np.arange(len(ids))
    out[keep] = mapping[m[keep]]
    return out


def leiden_partition(g, proj, seed, alg):
    """(canonical labels, modularity) for one seeded Leiden run."""
    mem = run_leiden(g, seed, alg)
    return canonical_labels(mem, proj.isolated()), modularity(g, mem, alg["resolution"])


def louvain_partition(g, proj, seed, alg):
    mem = run_louvain(g, seed, alg)
    return canonical_labels(mem, proj.isolated()), modularity(g, mem, alg["resolution"])


def split_communities(proj, labels):
    """Number of communities whose wallets are NOT connected using only edges inside the community.
    Leiden guarantees 0; Louvain can produce disconnected communities (Traag et al. 2019)."""
    labels = np.asarray(labels)
    same = (labels[proj.src] == labels[proj.dst]) & (labels[proj.src] != ISOLATED)
    A = sparse.coo_matrix((np.ones(int(same.sum()), dtype=np.int8), (proj.src[same], proj.dst[same])),
                          shape=(proj.n, proj.n))
    _, comp = connected_components(A, directed=False)
    inside = labels != ISOLATED
    t = pd.DataFrame({"c": labels[inside], "k": comp[inside]})
    return int((t.groupby("c").k.nunique() > 1).sum())


def partition_summary(labels, min_share):
    """Counts used in tables: communities, small communities, coverage."""
    labels = np.asarray(labels)
    n = len(labels)
    inside = labels != ISOLATED
    sizes = np.bincount(labels[inside]) if inside.any() else np.array([], dtype=int)
    large = sizes >= min_share * n
    return {"wallets": int(n), "isolated": int((~inside).sum()), "communities": int(len(sizes)),
            "large_communities": int(large.sum()), "small_communities": int((~large).sum()),
            "share_in_large": float(sizes[large].sum() / n) if n else 0.0,
            "share_in_small": float(sizes[~large].sum() / n) if n else 0.0,
            "largest_share": float(sizes.max() / n) if len(sizes) else 0.0,
            "singleton_communities": int((sizes == 1).sum())}


def display_labels(labels, small_ids):
    """Presentation only: "isolated" for -1, "small" for communities in small_ids, else the ID as text.
    Analytical outputs always keep every community ID. small_ids must come from the community table
    (size relative to the full window cohort), not from a subset of wallets."""
    small = {int(v) for v in small_ids}
    return np.array(["isolated" if int(v) == ISOLATED else ("small" if int(v) in small else str(int(v)))
                     for v in np.asarray(labels)], dtype=object)


def within_community_share(proj, labels):
    """Share of each wallet's total edge weight that goes to wallets in its own community (NaN if isolated)."""
    labels = np.asarray(labels)
    w = proj.weight
    tot = np.bincount(proj.src, w, proj.n) + np.bincount(proj.dst, w, proj.n)
    same = labels[proj.src] == labels[proj.dst]
    ins = np.bincount(proj.src[same], w[same], proj.n) + np.bincount(proj.dst[same], w[same], proj.n)
    out = np.full(proj.n, np.nan)
    np.divide(ins, tot, out=out, where=tot > 0)
    return out


# ----------------------------------------------------------------------------------------- agreement

def ari(a, b):
    return float(adjusted_rand_score(np.asarray(a), np.asarray(b)))


def nmi(a, b):
    return float(normalized_mutual_info_score(np.asarray(a), np.asarray(b)))


def best_match_fast(ref, other):
    """Same result as pipeline.features.clustering.best_match (checked by a test), computed from the
    contingency counts so it scales to many small communities.

    For each `ref` community c: the `other` community d with the highest Jaccard |c & d| / |c | d|
    on the same wallets; -1 is not a community on either side; ties go to the smallest d."""
    ref, other = np.asarray(ref), np.asarray(other)
    cols = ["cluster", "size", "best_match", "jaccard"]
    ref_ids, ref_sizes = np.unique(ref[ref != ISOLATED], return_counts=True)
    if len(ref_ids) == 0:
        return pd.DataFrame(columns=cols)
    oth_ids, oth_sizes = np.unique(other[other != ISOLATED], return_counts=True)
    both = (ref != ISOLATED) & (other != ISOLATED)
    t = pd.DataFrame({"c": ref[both], "d": other[both]}).value_counts().rename("n").reset_index()
    t["size_c"] = pd.Series(ref_sizes, index=ref_ids).reindex(t.c).to_numpy()
    t["size_d"] = pd.Series(oth_sizes, index=oth_ids).reindex(t.d).to_numpy()
    t["j"] = t.n / (t.size_c + t.size_d - t.n)
    best = t.sort_values(["c", "j", "d"], ascending=[True, False, True]).drop_duplicates("c").set_index("c")
    out = pd.DataFrame({"cluster": ref_ids.astype(int), "size": ref_sizes.astype(int)})
    out["best_match"] = best.d.reindex(ref_ids).to_numpy()
    out["jaccard"] = best.j.reindex(ref_ids).fillna(0.0).to_numpy()
    out["best_match"] = out["best_match"].astype("Int64")
    return out[cols]


def pairwise_ari(label_runs, mask=None):
    """ARI for every pair of runs (rows of label_runs), optionally restricted to wallets in mask."""
    L = np.asarray(label_runs)
    if mask is not None:
        L = L[:, np.asarray(mask, dtype=bool)]
    rows = []
    for i in range(len(L)):
        for j in range(i + 1, len(L)):
            rows.append({"seed_a": i, "seed_b": j, "ari": ari(L[i], L[j])})
    return pd.DataFrame(rows, columns=["seed_a", "seed_b", "ari"])


def seed_stability(label_runs, ref_index=0):
    """Per community of the reference run: mean and min best-match Jaccard over the other runs."""
    L = np.asarray(label_runs)
    ref = L[ref_index]
    parts = []
    for i in range(len(L)):
        if i == ref_index:
            continue
        parts.append(best_match_fast(ref, L[i]).assign(run=i))
    if not parts:
        return pd.DataFrame(columns=["community", "size", "mean_seed_jaccard", "min_seed_jaccard"])
    t = pd.concat(parts, ignore_index=True)
    g = t.groupby("cluster")
    return pd.DataFrame({"community": g.size().index.astype(int), "size": g["size"].first().to_numpy(),
                         "mean_seed_jaccard": g.jaccard.mean().to_numpy(),
                         "min_seed_jaccard": g.jaccard.min().to_numpy()})


def jaccard_class(j, crit):
    if j >= crit["community_stable_jaccard"]:
        return "stable"
    if j >= crit["community_weak_jaccard"]:
        return "indicative"
    return "unstable"


# ----------------------------------------------------------------------------------------- halves

def half_incidence(wm, window, weeks, min_degree):
    """Incidence on the markets of the given weeks only; cohort = 3+ markets within those weeks."""
    sub = wm[wm["week"].isin(set(int(w) for w in weeks))]
    if sub.empty:
        raise CommunityError(f"no markets in weeks {weeks}")
    return incidence.build_incidence(sub, window, min_degree)


def compare_on_shared(labels_a, wallets_a, labels_b, wallets_b):
    """(ARI on wallets in both and non-isolated in both, best_match of a's communities in b, n shared)."""
    a = pd.Series(np.asarray(labels_a), index=pd.Index(wallets_a))
    b = pd.Series(np.asarray(labels_b), index=pd.Index(wallets_b))
    shared = a.index.intersection(b.index)
    av, bv = a.loc[shared].to_numpy(), b.loc[shared].to_numpy()
    both = (av != ISOLATED) & (bv != ISOLATED)
    value = ari(av[both], bv[both]) if both.sum() >= 2 else float("nan")
    return value, best_match_fast(av, bv), int(len(shared)), int(both.sum())


def half_stability(full_labels, full_wallets, halves, crit):
    """halves: {"odd": (labels, wallets), "even": (labels, wallets)}.

    Returns (per-community table for the full partition, partition-level dict). The full partition
    contains both halves, so full-vs-half agreement is not independent; odd vs even is."""
    per = None
    part = {}
    for name, (lab, wal) in halves.items():
        a, bm, n_shared, n_both = compare_on_shared(full_labels, full_wallets, lab, wal)
        part[f"ari_full_vs_{name}"] = a
        part[f"shared_full_{name}"] = n_shared
        t = bm.rename(columns={"cluster": "community", "best_match": f"{name}_match",
                               "jaccard": f"{name}_jaccard"}).drop(columns="size")
        per = t if per is None else per.merge(t, on="community", how="outer")
    (lo, wo), (le, we) = halves["odd"], halves["even"]
    a, oe, n_shared, n_both = compare_on_shared(lo, wo, le, we)
    part.update(ari_odd_vs_even=a, shared_odd_even=n_shared, shared_odd_even_non_isolated=n_both,
                odd_vs_even_best_match=[{"odd_community": int(r.cluster), "odd_size_shared": int(r.size),
                                         "even_match": None if pd.isna(r.best_match) else int(r.best_match),
                                         "jaccard": float(r.jaccard),
                                         "matched": bool(r.jaccard >= crit["half_match_jaccard"])}
                                        for r in oe.itertuples(index=False)])
    jcols = [f"{h}_jaccard" for h in halves]
    per["half_matched"] = (per[jcols].fillna(0) >= crit["half_match_jaccard"]).all(axis=1)
    return per, part


# ----------------------------------------------------------------------------------------- nulls

def null_cache_key(inc_sha, window, null, multiplier, base_seed, leiden_base, s):
    text = json.dumps({"v": COMMUNITIES_VERSION, "igraph": ig.__version__, "inc": inc_sha, "w": window, "null": null, "mult": multiplier,
                       "base_seed": base_seed, "leiden_base": leiden_base, "graph": s["graph"]["min_shared"],
                       "alg": {k: s["algorithm"][k] for k in ("resolution", "n_iterations", "beta")},
                       "min_degree": s["min_degree"]}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def null_draw(inc, null, multiplier, draw, base_seed, leiden_seed, s):
    """One null graph through the SAME procedure as the observed graph. Returns a small dict
    (no labels, no pairs). The projection and graph are released before returning."""
    t0 = time.perf_counter()
    rows = nulls.generate(inc, null, multiplier, nulls.draw_seed(base_seed, inc.window, null, multiplier, draw))
    ninc = nulls.to_incidence(inc, rows)
    nulls.check_margins(inc, ninc, null)                      # VC6, as in Phase C
    t1 = time.perf_counter()
    proj = project(ninc, s["graph"]["min_shared"], s["graph"]["block_rows"])
    g = to_graph(proj)
    t2 = time.perf_counter()
    labels, q = leiden_partition(g, proj, leiden_seed, s["algorithm"])
    t3 = time.perf_counter()
    summ = partition_summary(labels, s["criteria"]["min_community_share"])
    out = {"draw": int(draw), "null": null, "window": inc.window, "modularity": q, "edges": proj.m,
           "isolated": summ["isolated"], "communities": summ["communities"],
           "large_communities": summ["large_communities"], "largest_share": summ["largest_share"],
           "seconds_null_matrix": round(t1 - t0, 3), "seconds_projection": round(t2 - t1, 3),
           "seconds_leiden": round(t3 - t2, 3), "seconds": round(t3 - t0, 3)}
    del g, proj, ninc, rows
    return out


def null_distribution(inc, null, s, draws, inc_sha, leiden_base, cache_dir=None, first_draw=0, log=None):
    """Draw-level results for draws first_draw .. first_draw + draws - 1, one at a time (one null graph
    in memory at a time). Cached per draw as a small JSON file when cache_dir is given."""
    base_seed = int(s["nulls"]["base_seed"])
    mult = int(s["nulls"]["multipliers"][null]) if null != "n0" else 0
    cdir = None
    if cache_dir is not None:
        cdir = Path(cache_dir) / null_cache_key(inc_sha, inc.window, null, mult, base_seed, leiden_base, s)
        cdir.mkdir(parents=True, exist_ok=True)
    rows = []
    t0 = time.perf_counter()
    for r in range(first_draw, first_draw + draws):
        path = cdir / f"{inc.window}_{null}_r{r:05d}.json" if cdir else None
        if path is not None and path.exists():
            rows.append(json.loads(path.read_text()))
            continue
        out = null_draw(inc, null, mult, r, base_seed, seed_for(leiden_base, "leiden-null", inc.window, null, r), s)
        rows.append(out)
        if path is not None:
            path.write_text(json.dumps(out))
        if log is not None and (len(rows) % 10 == 0):
            log(f"{inc.window} {null}: {len(rows)}/{draws} draws, {time.perf_counter() - t0:.0f} s")
    return pd.DataFrame(rows)


def significance(observed_q, null_q):
    """Population test of the observed modularity against the null draws (finite-simulation p)."""
    v = np.asarray(null_q, dtype=float)
    t = empirical.population_test(float(observed_q), v)
    t["beats_every_draw"] = bool(float(observed_q) > v.max())
    t["null_max"] = float(v.max())
    return t


def recommended_draws(seconds_per_draw_total, nulls_cfg):
    """Pilot rule (config communities.nulls, fixed in advance).

    seconds_per_draw_total: wall seconds for ONE draw of every null and window combined.
    Returns (draws or None if even min_draws does not fit, projected minutes at that R, reason)."""
    target, low, budget = int(nulls_cfg["target_draws"]), int(nulls_cfg["min_draws"]), float(nulls_cfg["budget_minutes"])
    proj = target * seconds_per_draw_total / 60
    if proj <= budget:
        return target, proj, f"target {target} fits: projected {proj:.1f} of {budget:.0f} min"
    fit = int(budget * 60 / seconds_per_draw_total // 10 * 10)
    if fit >= low:
        return fit, fit * seconds_per_draw_total / 60, f"target does not fit ({proj:.1f} min); largest multiple of 10 that fits"
    return None, proj, f"even min_draws {low} does not fit the budget; stop and report"


# ----------------------------------------------------------------------------------------- tables

def partition_criteria(sig_primary, seed_ari, crit, primary="n2"):
    """P1 and P2 for one window, plus wording that does not overstate a failure of P1."""
    med = float(np.median(seed_ari)) if len(seed_ari) else float("nan")
    p1 = bool(sig_primary["beats_every_draw"])
    p2 = bool(med >= crit["solution_min_median_ari"])
    if p1:
        reading = (f"Observed modularity is above every {primary.upper()} draw (p = {sig_primary['p_upper']:.4f}, "
                   f"the smallest attainable with R = {sig_primary['draws']}): statistically significant under the "
                   f"{primary.upper()} null model. This is not certainty and does not identify what produces the "
                   f"structure.")
    else:
        reading = (f"Insufficient evidence against {primary.upper()}: observed modularity is not above every "
                   f"{primary.upper()} draw (p = {sig_primary['p_upper']:.4f}). This does not show that week "
                   f"timing explains all community structure; it shows that this test cannot separate the "
                   f"observed partition from timing-preserving random graphs.")
    return {"P1_beats_every_primary_null": p1, "P1_p_upper": sig_primary["p_upper"],
            "P1_standardized_difference": sig_primary["standardized_difference"],
            "P2_median_pairwise_ari": med, "P2_pass": p2, "reading": reading}


def community_table(labels, seed_stab, halves_per, crit):
    """One row per community of the reference partition (small communities kept)."""
    labels = np.asarray(labels)
    n = len(labels)
    ids, sizes = np.unique(labels[labels != ISOLATED], return_counts=True)
    t = pd.DataFrame({"community": ids.astype(int), "size": sizes.astype(int)})
    t["share"] = t["size"] / n
    t["small"] = t.share < crit["min_community_share"]
    t = t.merge(seed_stab.drop(columns="size"), on="community", how="left")
    if halves_per is not None:
        t = t.merge(halves_per, on="community", how="left")
    if "half_matched" in t.columns:
        t["half_matched"] = t["half_matched"].astype("boolean").fillna(False).astype(bool)   # absent from a half
    t["seed_class"] = [jaccard_class(j, crit) if pd.notna(j) else None for j in t.mean_seed_jaccard]
    t["status"] = np.where(t.small, "small", t.seed_class)
    return t


@dataclass
class WindowResult:
    window: str
    wallets: np.ndarray
    labels: np.ndarray
    within_share: np.ndarray
    table: pd.DataFrame
    extras: dict = field(default_factory=dict)


def wallet_frame(results, all_wallets):
    """Per-wallet output: one row per wallet in the `all` cohort (the pre cohort is a subset).
    No pair, no edge, no neighbour list."""
    df = pd.DataFrame({"proxy_wallet": np.asarray(all_wallets, dtype=object)})
    for w, res in results.items():
        status = res.table.set_index("community")["status"]
        size = res.table.set_index("community")["size"]
        part = pd.DataFrame({"proxy_wallet": res.wallets, f"community_id_{w}": res.labels,
                             f"within_community_share_{w}": res.within_share})
        lab = part[f"community_id_{w}"]
        part[f"community_size_{w}"] = lab.map(size).astype("Int64")
        part[f"community_status_{w}"] = lab.map(status).where(lab != ISOLATED, "isolated")
        df = df.merge(part, on="proxy_wallet", how="left")
        df[f"in_sim_cohort_{w}"] = df[f"community_id_{w}"].notna().astype("int64")
        df[f"community_id_{w}"] = df[f"community_id_{w}"].astype("Int64")
    lead = ["proxy_wallet"] + [f"in_sim_cohort_{w}" for w in results]
    return df[lead + [c for c in df.columns if c not in lead]]


# ----------------------------------------------------------------------------------------- loading

def load_communities(cfg, feature_run_id):
    """Per-wallet community labels written by 08 (refuses an incomplete or modified run)."""
    out = cfg.analysis_root / NOTEBOOK / feature_run_id
    man = out / "manifest.json"
    if not man.exists():
        raise CommunityError(f"{out} has no manifest: run {NOTEBOOK}.ipynb first (or it did not finish)")
    manifest = json.loads(man.read_text())
    for name in ("communities.parquet",):
        if name not in manifest.get("files", {}):
            raise CommunityError(f"{name} is not listed in the 08 manifest")
        if hashlib.sha256((out / name).read_bytes()).hexdigest() != manifest["files"][name]:
            raise CommunityError(f"{name} does not match its manifest hash")
    pinned = cfg.raw["communities"]["pinned_incidence_sha256"]
    if manifest.get("snapshot", {}).get("incidence_content_sha256") != pinned:
        raise CommunityError("08 outputs were built from a different incidence than the pinned one")
    return pd.read_parquet(out / "communities.parquet"), manifest
