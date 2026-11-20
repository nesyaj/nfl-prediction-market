"""Clustering, resampling stability, and candidate selection for notebooks 02_kmeans and 03_hdbscan.

    from pipeline.features import clustering as cl
    s = cl.settings(cfg)                                   # config clustering section, checked
    Z, info = cl.build_matrix(cohort, cols, cfg.preprocessing, "pca", s)
    labels, scan = cl.kmeans_scan(Z, s["kmeans"]["k_values"], s["kmeans"]["n_init"], seed)

Design and the pre-specified criteria: docs/analytics/persona_discovery.md. Nothing here names a
cluster or decides that one exists; it produces candidate labelings and the evidence needed to
judge them. Labels are integers 0..k-1; HDBSCAN noise is -1.

Candidate IDs: k-means "k4"; HDBSCAN "mcs100_ms10" (min_cluster_size 100, min_samples 10).
"""

import json
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import HDBSCAN, KMeans
from sklearn.metrics import adjusted_rand_score, davies_bouldin_score, silhouette_score

from pipeline.features.pca import components_for, fit_pca
from pipeline.features.preprocess import preprocess

METHOD_NOTEBOOK = {"kmeans": "02_kmeans", "hdbscan": "03_hdbscan"}
REPRESENTATIONS = ("scaled", "pca")
NOISE = -1


class ClusteringError(Exception):
    pass


# --------------------------------------------------------------------------------------------- config

def settings(cfg):
    """The `clustering` section of the analysis config, with basic checks."""
    s = cfg.raw.get("clustering")
    if not s:
        raise ClusteringError("config has no `clustering` section (Package 3)")
    reps = s["representations"]
    if set(reps) - set(REPRESENTATIONS):
        raise ClusteringError(f"unknown representations: {set(reps) - set(REPRESENTATIONS)}")
    if not 0 < float(reps.get("pca", {}).get("variance", 0.8)) <= 1:
        raise ClusteringError("representations.pca.variance must be in (0, 1]")
    st = s["stability"]
    if not 0 < float(st["fraction"]) < 1:
        raise ClusteringError("stability.fraction must be in (0, 1)")
    if not st["cluster_weak_jaccard"] <= st["cluster_stable_jaccard"]:
        raise ClusteringError("cluster_weak_jaccard must not exceed cluster_stable_jaccard")
    for e, spec in s["interpretation"].items():
        if e == "include_noise":
            continue
        if spec["method"] not in METHOD_NOTEBOOK or spec["representation"] not in REPRESENTATIONS:
            raise ClusteringError(f"interpretation.{e}: unknown method or representation {spec}")
    return s


def seed_for(base, *keys):
    """Deterministic child seed from the config seed and text keys (same on every machine)."""
    words = [int(base)] + [zlib.crc32(str(k).encode()) for k in keys]
    return int(np.random.SeedSequence(words).generate_state(1)[0])


def kmeans_id(k):
    return f"k{int(k)}"


def hdbscan_id(min_cluster_size, min_samples):
    return f"mcs{int(min_cluster_size)}_ms{int(min_samples)}"


def parse_id(candidate):
    """'k4' -> ('kmeans', {'k': 4}); 'mcs100_ms10' -> ('hdbscan', {...})."""
    if candidate.startswith("k") and candidate[1:].isdigit():
        return "kmeans", {"k": int(candidate[1:])}
    if candidate.startswith("mcs") and "_ms" in candidate:
        a, b = candidate[3:].split("_ms")
        return "hdbscan", {"min_cluster_size": int(a), "min_samples": int(b)}
    raise ClusteringError(f"not a candidate ID: {candidate!r}")


def hdbscan_grid(s):
    h = s["hdbscan"]
    return [(m, n) for m in h["min_cluster_size"] for n in h["min_samples"]]


# ------------------------------------------------------------------------------------------ matrices

@dataclass
class MatrixInfo:
    representation: str
    n_components: int | None
    variance_kept: float | None
    prep_params: pd.DataFrame


def build_matrix(frame, cols, prep_settings, representation, s, n_components=None):
    """Preprocess `cols` of `frame` and return (matrix as DataFrame, MatrixInfo).

    representation "scaled": the preprocessed matrix. "pca": scores on the first components; the
    number is chosen by the variance rule unless `n_components` is given (used inside resamples so
    every subsample has the same dimension as the full-cohort fit)."""
    prep = preprocess(frame, cols, prep_settings)
    if representation == "scaled":
        return prep.X, MatrixInfo("scaled", None, None, prep.params)
    if representation != "pca":
        raise ClusteringError(f"unknown representation {representation!r}")
    res = fit_pca(prep.X)
    m = n_components or components_for(res.explained, float(s["representations"]["pca"]["variance"]))
    kept = float(res.explained.cumulative.iloc[m - 1])
    return res.scores.iloc[:, :m], MatrixInfo("pca", m, kept, prep.params)


# ------------------------------------------------------------------------------------------- fitting

def fit_kmeans(Z, k, n_init, seed):
    return KMeans(n_clusters=int(k), n_init=int(n_init), random_state=int(seed)).fit_predict(np.asarray(Z))


def fit_hdbscan(Z, min_cluster_size, min_samples, method="eom"):
    model = HDBSCAN(min_cluster_size=int(min_cluster_size), min_samples=int(min_samples),
                    cluster_selection_method=method)
    return model.fit_predict(np.asarray(Z))


def relabel_by_size(labels):
    """Renumber clusters 0, 1, ... from largest to smallest (noise stays -1). Makes IDs readable and stable."""
    labels = np.asarray(labels)
    ids, counts = np.unique(labels[labels != NOISE], return_counts=True)
    order = ids[np.lexsort((ids, -counts))]
    mapping = {old: new for new, old in enumerate(order)}
    return np.array([mapping.get(v, NOISE) for v in labels])


def kmeans_scan(Z, k_values, n_init, seed):
    """Fit every k on the full matrix. Returns ({candidate: labels}, scan table)."""
    A = np.asarray(Z)
    labels, rows = {}, []
    for k in k_values:
        km = KMeans(n_clusters=int(k), n_init=int(n_init), random_state=int(seed)).fit(A)
        lab = relabel_by_size(km.labels_)
        sizes = np.bincount(lab)
        labels[kmeans_id(k)] = lab
        rows.append({"candidate": kmeans_id(k), "k": int(k), "inertia": float(km.inertia_),
                     "silhouette": float(silhouette_score(A, lab)),
                     "davies_bouldin": float(davies_bouldin_score(A, lab)),
                     "min_size": int(sizes.min()), "min_share": float(sizes.min() / len(lab)),
                     "max_share": float(sizes.max() / len(lab))})
    return labels, pd.DataFrame(rows)


def hdbscan_scan(Z, grid, method="eom"):
    """Fit every (min_cluster_size, min_samples) setting. Silhouette is on clustered wallets only (context)."""
    A = np.asarray(Z)
    labels, rows = {}, []
    for mcs, ms in grid:
        lab = relabel_by_size(fit_hdbscan(A, mcs, ms, method))
        clustered = lab != NOISE
        n_clusters = int(lab.max() + 1) if clustered.any() else 0
        sil = (float(silhouette_score(A[clustered], lab[clustered]))
               if n_clusters >= 2 else np.nan)
        sizes = np.bincount(lab[clustered]) if clustered.any() else np.array([0])
        labels[hdbscan_id(mcs, ms)] = lab
        rows.append({"candidate": hdbscan_id(mcs, ms), "min_cluster_size": int(mcs), "min_samples": int(ms),
                     "n_clusters": n_clusters, "noise_share": float(1 - clustered.mean()),
                     "largest_share": float(sizes.max() / len(lab)),
                     "smallest_size": int(sizes.min()) if n_clusters else 0,
                     "silhouette_clustered": sil})
    return labels, pd.DataFrame(rows)


# ----------------------------------------------------------------------------------- agreement

def best_match(ref, other):
    """For each cluster of `ref`: the `other` cluster with the highest Jaccard on the same wallets.

    Both are label arrays aligned on the same wallets. Noise (-1) is not a cluster on either side, so
    a ref cluster whose members are all noise in `other` gets Jaccard 0."""
    ref, other = np.asarray(ref), np.asarray(other)
    rows = []
    for c in np.unique(ref[ref != NOISE]):
        in_c = ref == c
        best, best_j = None, 0.0
        for d in np.unique(other[other != NOISE]):
            in_d = other == d
            j = (in_c & in_d).sum() / (in_c | in_d).sum()
            if j > best_j:
                best, best_j = int(d), float(j)
        rows.append({"cluster": int(c), "size": int(in_c.sum()), "best_match": best, "jaccard": best_j})
    return pd.DataFrame(rows, columns=["cluster", "size", "best_match", "jaccard"])


def ari(a, b):
    return float(adjusted_rand_score(np.asarray(a), np.asarray(b)))


def contingency(a, b, name_a="a", name_b="b"):
    return pd.crosstab(pd.Series(np.asarray(a), name=name_a), pd.Series(np.asarray(b), name=name_b))


# ------------------------------------------------------------------------------------- resampling

def resample_stability(frame, cols, prep_settings, representation, s, reference, fit, n_components, seed,
                       key="proxy_wallet"):
    """Hennig-style stability by subsampling without replacement.

    reference: {candidate: labels on `frame` rows (full-cohort fit)}
    fit:       function (Z, candidate, fraction, seed) -> labels for the subsample matrix Z
    For each subsample the whole chain (preprocess, optional PCA with the full-fit dimension, clustering)
    is refitted, then compared with the reference restricted to the subsample's wallets.
    Returns (ari table: resample x candidate, jaccard table: resample x candidate x cluster)."""
    st = s["stability"]
    n, frac = len(frame), float(st["fraction"])
    size = int(round(frac * n))
    rng = np.random.default_rng(seed)
    ari_rows, jac_rows = [], []
    for r in range(int(st["n_resamples"])):
        pos = np.sort(rng.choice(n, size=size, replace=False))
        sub = frame.iloc[pos]
        Z, _ = build_matrix(sub, cols, prep_settings, representation, s, n_components=n_components)
        fit_seed = int(rng.integers(2**31 - 1))
        for cand, ref in reference.items():
            lab = fit(Z, cand, frac, fit_seed)
            ref_sub = np.asarray(ref)[pos]
            ari_rows.append({"resample": r, "candidate": cand, "ari": ari(ref_sub, lab)})
            bm = best_match(ref_sub, lab)
            for row in bm.itertuples(index=False):
                jac_rows.append({"resample": r, "candidate": cand, "cluster": row.cluster, "jaccard": row.jaccard})
    return (pd.DataFrame(ari_rows, columns=["resample", "candidate", "ari"]),
            pd.DataFrame(jac_rows, columns=["resample", "candidate", "cluster", "jaccard"]))


def kmeans_fitter(n_init):
    def fit(Z, cand, fraction, seed):
        return fit_kmeans(Z, parse_id(cand)[1]["k"], n_init, seed)
    return fit


def hdbscan_fitter(s):
    h, st = s["hdbscan"], s["stability"]

    def fit(Z, cand, fraction, seed):
        p = parse_id(cand)[1]
        mcs = p["min_cluster_size"]
        if st.get("scale_min_cluster_size", True):
            mcs = max(2, int(round(mcs * fraction)))
        return fit_hdbscan(Z, mcs, p["min_samples"], h.get("cluster_selection_method", "eom"))
    return fit


def summarize_stability(ari_df, jac_df, reference):
    """Per candidate: ARI quartiles and size-weighted mean cluster Jaccard. Per cluster: mean Jaccard."""
    per_cluster = (jac_df.groupby(["candidate", "cluster"]).jaccard
                   .agg(mean_jaccard="mean", min_jaccard="min").reset_index())
    sizes = []
    for cand, lab in reference.items():
        lab = np.asarray(lab)
        for c in np.unique(lab[lab != NOISE]):
            sizes.append({"candidate": cand, "cluster": int(c), "size": int((lab == c).sum())})
    per_cluster = per_cluster.merge(pd.DataFrame(sizes, columns=["candidate", "cluster", "size"]), on=["candidate", "cluster"], how="right").fillna(
        {"mean_jaccard": 0.0, "min_jaccard": 0.0})
    g = ari_df.groupby("candidate").ari
    sol = pd.DataFrame({"ari_median": g.median(), "ari_q25": g.quantile(0.25), "ari_q75": g.quantile(0.75),
                        "ari_min": g.min()})
    w = per_cluster.assign(wj=per_cluster.mean_jaccard * per_cluster["size"]).groupby("candidate")
    sol["weighted_mean_jaccard"] = w.wj.sum() / w["size"].sum()
    sol["min_cluster_jaccard"] = per_cluster.groupby("candidate").mean_jaccard.min()
    return sol.reset_index(), per_cluster


def jaccard_class(j, st):
    if j >= st["cluster_stable_jaccard"]:
        return "stable"
    if j >= st["cluster_weak_jaccard"]:
        return "indicative"
    return "unstable"


# -------------------------------------------------------------------------------------- selection

def propose_kmeans(scan, stab, st):
    """Pre-specified rule (persona_discovery.md 3.3). Returns a dict written to selection.json."""
    t = scan.merge(stab, on="candidate")
    t["s1_stable"] = t.ari_median >= st["solution_min_median_ari"]
    t["s2_size"] = t.min_share >= st["min_cluster_share"]
    t["admissible"] = t.s1_stable & t.s2_size
    t["rank_silhouette"] = t.silhouette.rank(ascending=False, method="min")
    t["rank_davies_bouldin"] = t.davies_bouldin.rank(ascending=True, method="min")
    adm = t[t.admissible]
    if len(adm):
        r = (adm.rank_silhouette.rank(method="min") + adm.rank_davies_bouldin.rank(method="min")) / 2
        pick = adm.assign(mean_rank=r).sort_values(["mean_rank", "k"]).iloc[0]
        reason = "admissible (S1, S2); best mean rank of silhouette and Davies-Bouldin among admissible k"
        admissible = True
    else:
        pick = t.sort_values(["ari_median", "k"], ascending=[False, True]).iloc[0]
        reason = "NO k is admissible; fallback = highest median ARI. Not admissible: treat as unstable"
        admissible = False
    return {"candidate": pick.candidate, "admissible": admissible, "reason": reason,
            "admissible_candidates": list(adm.candidate)}, t


def propose_hdbscan(scan, stab, st):
    t = scan.merge(stab, on="candidate")
    t["s1_stable"] = t.ari_median >= st["solution_min_median_ari"]
    t["s3_two_clusters"] = t.n_clusters >= 2
    t["admissible"] = t.s1_stable & t.s3_two_clusters
    adm = t[t.admissible]
    if len(adm):
        pick = adm.sort_values(["weighted_mean_jaccard", "min_cluster_size"], ascending=[False, False]).iloc[0]
        reason = "admissible (S1, S3); highest size-weighted mean cluster Jaccard"
        admissible = True
    else:
        pool = t[t.s3_two_clusters] if t.s3_two_clusters.any() else t
        pick = pool.sort_values(["ari_median", "min_cluster_size"], ascending=[False, False]).iloc[0]
        reason = "NO setting is admissible; fallback = highest median ARI with 2+ clusters. Not admissible"
        admissible = False
    return {"candidate": pick.candidate, "admissible": admissible, "reason": reason,
            "admissible_candidates": list(adm.candidate)}, t


# ------------------------------------------------------------------------------- sensitivity, status

def sensitivity_compare(main_labels, main_index, sens_labels, sens_index):
    """Compare main-cohort labels with labels refitted on the sensitivity cohort, on shared wallets."""
    m = pd.Series(np.asarray(main_labels), index=main_index)
    s = pd.Series(np.asarray(sens_labels), index=sens_index)
    shared = m.index.intersection(s.index)
    a, b = m.loc[shared].to_numpy(), s.loc[shared].to_numpy()
    return ari(a, b), best_match(a, b), len(shared)


def cluster_status(per_cluster, cross, sens, st):
    """Combine C1 (resampling), C2 (cross-method), C3 (sensitivity) for one solution (3.4).

    per_cluster: cluster, size, mean_jaccard   cross: cluster, jaccard, coverage   sens: cluster, jaccard"""
    t = per_cluster[["cluster", "size", "mean_jaccard"]].copy()
    t["c1_resampling"] = [jaccard_class(j, st) for j in t.mean_jaccard]
    c = cross.rename(columns={"jaccard": "cross_jaccard", "best_match": "cross_match"})
    t = t.merge(c[["cluster", "cross_match", "cross_jaccard", "coverage"]], on="cluster", how="left")
    t["c2_cross_method"] = t.cross_jaccard.fillna(0) >= st["match_jaccard"]
    sv = sens.rename(columns={"jaccard": "sens_jaccard"})[["cluster", "sens_jaccard"]]
    t = t.merge(sv, on="cluster", how="left")
    t["c3_sensitivity"] = t.sens_jaccard.fillna(0) >= st["match_jaccard"]

    def status(row):
        if row.c1_resampling == "stable":
            return "stable" if row.c2_cross_method else "single-method"
        return row.c1_resampling
    t["status"] = [status(row) for row in t.itertuples(index=False)]
    return t


def cross_method(ref, other):
    """C2: best match of each `ref` cluster among `other` clusters, on wallets both assign to a cluster."""
    ref, other = np.asarray(ref), np.asarray(other)
    both = (ref != NOISE) & (other != NOISE)
    restricted = best_match(np.where(both, ref, NOISE), np.where(both, other, NOISE)).set_index("cluster")
    rows = []
    for c in np.unique(ref[ref != NOISE]):
        in_c = ref == c
        hit = restricted.loc[c] if c in restricted.index else None
        rows.append({"cluster": int(c), "size": int(in_c.sum()),
                     "best_match": None if hit is None else hit.best_match,
                     "jaccard": 0.0 if hit is None else float(hit.jaccard),
                     "coverage": float(both[in_c].mean())})
    return pd.DataFrame(rows, columns=["cluster", "size", "best_match", "jaccard", "coverage"])


# ------------------------------------------------------------------------------------------ outputs

def save_labels(out_dir, experiment, representation, index, labels):
    df = pd.DataFrame({c: np.asarray(v, dtype="int64") for c, v in labels.items()})
    df.insert(0, "proxy_wallet", np.asarray(index))
    df.to_parquet(Path(out_dir) / f"labels_{experiment}_{representation}.parquet", index=False)


def load_labels(cfg, ds, method, experiment, representation):
    nb = METHOD_NOTEBOOK[method]
    p = cfg.analysis_root / nb / ds.run_id / f"labels_{experiment}_{representation}.parquet"
    if not p.exists():
        raise ClusteringError(f"{p} not found: run {nb}.ipynb first")
    if not (p.parent / "manifest.json").exists():
        raise ClusteringError(f"{nb} outputs for {ds.run_id} have no manifest (incomplete run): rerun {nb}")
    return pd.read_parquet(p).set_index("proxy_wallet")


def load_selection(cfg, ds, method):
    nb = METHOD_NOTEBOOK[method]
    p = cfg.analysis_root / nb / ds.run_id / "selection.json"
    if not p.exists():
        raise ClusteringError(f"{p} not found: run {nb}.ipynb first")
    return json.loads(p.read_text())


@dataclass
class Interpretation:
    experiment: str
    method: str
    representation: str
    candidate: str
    labels: pd.Series                 # cohort wallets -> label (noise -1 kept here)
    rule_proposed: bool
    admissible: bool | None
    status: pd.DataFrame | None       # cluster status table from 03, if present

    def describe(self):
        how = "rule-proposed (auto, provisional)" if self.rule_proposed else "set explicitly in the config"
        adm = {True: "admissible", False: "NOT admissible", None: "admissibility not evaluated"}[self.admissible]
        return (f"Experiment {self.experiment}: {self.method} on {self.representation}, candidate "
                f"{self.candidate} ({how}; {adm})")


def resolve_interpretation(cfg, ds, experiment):
    """Labels that 04 to 07 explain for `experiment`, from the config `interpretation` block."""
    s = settings(cfg)
    spec = s["interpretation"][experiment]
    method, rep, setting = spec["method"], spec["representation"], str(spec.get("setting", "auto"))
    labels = load_labels(cfg, ds, method, experiment, rep)
    sel = load_selection(cfg, ds, method)[experiment][rep]
    if setting == "auto":
        cand, proposed = sel["candidate"], True
    else:
        if parse_id(setting)[0] != method:
            raise ClusteringError(f"interpretation.{experiment}: {setting} is not a {method} candidate")
        cand, proposed = setting, False
    if cand not in labels.columns:
        raise ClusteringError(f"candidate {cand} was not saved by {METHOD_NOTEBOOK[method]} "
                              f"(saved: {list(labels.columns)})")
    admissible = sel["admissible"] if cand == sel["candidate"] else (cand in sel.get("admissible_candidates", []))
    status_path = (cfg.analysis_root / "03_hdbscan" / ds.run_id
                   / f"cluster_status_{method}_{experiment}_{rep}.csv")
    status = None
    if status_path.exists():
        st = pd.read_csv(status_path)
        if "candidate" in st.columns and (st.candidate == cand).any():
            status = st[st.candidate == cand].drop(columns="candidate").reset_index(drop=True)
    return Interpretation(experiment, method, rep, cand, labels[cand], proposed, admissible, status)
