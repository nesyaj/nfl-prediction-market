"""Surrogate models that EXPLAIN a chosen cluster labeling (notebooks 04 to 07).

    from pipeline.features import surrogate as sg
    ex = sg.explained_set(cfg, ds, "A")          # preprocessed features + labels chosen in the config
    folds = sg.fit_folds(ex.X, ex.y, s, seed)     # random forests, one per held-out fold
    oof = sg.oof_predictions(folds, ex.X, ex.y)

These models are fitted to labels that were themselves made from the same features. High accuracy is
expected and says nothing about whether the clusters are real (stability does; see 02 and 03). What
the models show is which features, and which value ranges, separate the chosen clusters.

Features are the experiment's preprocessed matrix (transform, robust scale, median fill), the same
values the clustering saw. Tree thresholds are mapped back to original units with `to_raw`.
"""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, recall_score
from sklearn.model_selection import StratifiedKFold
from sklearn.tree import DecisionTreeClassifier

from pipeline.features import clustering as cl
from pipeline.features.preprocess import preprocess

SCORERS = {"balanced_accuracy": balanced_accuracy_score, "accuracy": accuracy_score}


class SurrogateError(Exception):
    pass


@dataclass
class Explained:
    experiment: str
    X: pd.DataFrame            # wallets x features (preprocessed), explained wallets only
    y: pd.Series               # cluster label per wallet
    interpretation: cl.Interpretation
    params: pd.DataFrame       # preprocessing parameters per feature (for to_raw)
    n_noise_dropped: int


def explained_set(cfg, ds, experiment):
    s = cl.settings(cfg)
    cohort = ds.cohort()
    prep = preprocess(cohort, cfg.experiment_inputs(experiment), cfg.preprocessing)
    interp = cl.resolve_interpretation(cfg, ds, experiment)
    labels = interp.labels.reindex(prep.X.index)
    if labels.isna().any():
        raise SurrogateError("saved labels do not cover the current cohort: rerun 02 and 03")
    labels = labels.astype("int64")
    keep = np.ones(len(labels), dtype=bool)
    if not s["interpretation"].get("include_noise", False):
        keep = labels.to_numpy() != cl.NOISE
    y = labels[keep].rename("cluster")
    if y.nunique() < 2:
        raise SurrogateError(f"{interp.candidate} has fewer than two clusters to explain")
    return Explained(experiment, prep.X[keep], y, interp, prep.params, int((~keep).sum()))


# --------------------------------------------------------------------------------------- forests

def make_forest(s, seed):
    g = s["surrogate"]
    return RandomForestClassifier(n_estimators=int(g["n_estimators"]), min_samples_leaf=int(g["min_samples_leaf"]),
                                  max_features=g["max_features"], class_weight=g.get("class_weight"),
                                  n_jobs=-1, random_state=int(seed))


@dataclass
class Fold:
    model: RandomForestClassifier
    test: np.ndarray           # row positions of the held-out wallets


def fit_folds(X, y, s, seed):
    k = int(s["surrogate"]["cv_folds"])
    smallest = int(y.value_counts().min())
    if smallest < k:
        raise SurrogateError(f"smallest cluster has {smallest} wallets, fewer than cv_folds = {k}")
    skf = StratifiedKFold(n_splits=k, shuffle=True, random_state=int(seed))
    A, t = X.to_numpy(), y.to_numpy()
    folds = []
    for i, (tr, te) in enumerate(skf.split(A, t)):
        m = make_forest(s, cl.seed_for(seed, "fold", i)).fit(A[tr], t[tr])
        folds.append(Fold(m, te))
    return folds


def oof_predictions(folds, X, y):
    """Out-of-fold predicted cluster and class probabilities for every explained wallet."""
    A = X.to_numpy()
    classes = np.sort(y.unique())
    proba = np.zeros((len(A), len(classes)))
    for f in folds:
        p = f.model.predict_proba(A[f.test])
        cols = np.searchsorted(classes, f.model.classes_)
        proba[np.ix_(f.test, cols)] = p
    pred = classes[proba.argmax(axis=1)]
    out = pd.DataFrame(proba, index=X.index, columns=[f"p_{c}" for c in classes])
    out.insert(0, "predicted", pred)
    out.insert(0, "cluster", y.to_numpy())
    srt = np.sort(proba, axis=1)
    out["margin"] = srt[:, -1] - (srt[:, -2] if proba.shape[1] > 1 else 0)
    return out


def per_cluster_report(oof):
    rows = []
    for c in sorted(oof.cluster.unique()):
        true_c, pred_c = oof.cluster == c, oof.predicted == c
        tp = int((true_c & pred_c).sum())
        rows.append({"cluster": int(c), "size": int(true_c.sum()),
                     "recall": tp / max(1, int(true_c.sum())),
                     "precision": tp / max(1, int(pred_c.sum())),
                     "median_margin": float(oof.margin[true_c].median())})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------------------------ permutation

def feature_groups(s, columns):
    """Config blocks restricted to `columns`; every column must be in exactly one block."""
    groups, seen = {}, {}
    for name, members in s["permutation"]["groups"].items():
        present = [c for c in members if c in columns]
        for c in present:
            if c in seen:
                raise SurrogateError(f"{c} is in groups {seen[c]} and {name}")
            seen[c] = name
        if present:
            groups[name] = present
    missing = [c for c in columns if c not in seen]
    if missing:
        raise SurrogateError(f"features without a permutation group: {missing}")
    return groups


def permutation_importance(folds, X, y, groups, n_repeats, scoring, seed):
    """Drop in held-out score when the columns of a group are shuffled together (rows permuted jointly).

    `groups` maps a name to a list of columns; pass {c: [c]} for single features. Shuffling a block's
    columns with one shared permutation keeps the relations inside the block and breaks only the
    block's link to the labels. Returns one row per fold x repeat x group, with the overall drop and
    the drop in each cluster's recall."""
    score = SCORERS[scoring]
    A, t = X.to_numpy(), y.to_numpy()
    col_pos = {c: i for i, c in enumerate(X.columns)}
    classes = np.sort(np.unique(t))
    rng = np.random.default_rng(seed)
    rows = []
    for fi, f in enumerate(folds):
        Xt, yt = A[f.test], t[f.test]
        base_pred = f.model.predict(Xt)
        base = score(yt, base_pred)
        base_rec = recall_score(yt, base_pred, labels=classes, average=None, zero_division=0)
        for r in range(int(n_repeats)):
            perm = rng.permutation(len(Xt))
            for name, cols in groups.items():
                idx = [col_pos[c] for c in cols]
                Xp = Xt.copy()
                Xp[:, idx] = Xt[perm][:, idx]
                pred = f.model.predict(Xp)
                rec = recall_score(yt, pred, labels=classes, average=None, zero_division=0)
                row = {"fold": fi, "repeat": r, "group": name, "n_features": len(cols),
                       "baseline": base, "drop": base - score(yt, pred)}
                row.update({f"recall_drop_{c}": float(b - a) for c, b, a in zip(classes, base_rec, rec)})
                rows.append(row)
    return pd.DataFrame(rows)


def summarize_importance(long):
    g = long.groupby("group")
    out = pd.DataFrame({"n_features": g.n_features.first(), "mean_drop": g["drop"].mean(),
                        "sd_drop": g["drop"].std(ddof=1), "share_positive": g["drop"].apply(lambda d: (d > 0).mean())})
    for c in [c for c in long.columns if c.startswith("recall_drop_")]:
        out[c] = g[c].mean()
    return out.sort_values("mean_drop", ascending=False).reset_index()


# ------------------------------------------------------------------------------------------- SHAP

def shap_values(model, X):
    """TreeSHAP values as an array (wallets, features, classes) plus the base values (classes,).

    shap has returned a list per class (older versions) or one 3-D array (0.45+); both are handled.
    Values are on the probability scale of the forest, so for each wallet and class the base value
    plus the sum over features equals the predicted probability."""
    import shap

    explainer = shap.TreeExplainer(model)
    sv = explainer.shap_values(np.asarray(X))
    if isinstance(sv, list):
        sv = np.stack(sv, axis=-1)
    sv = np.asarray(sv)
    if sv.ndim == 2:                              # binary edge case in some versions
        sv = np.stack([-sv, sv], axis=-1)
    base = np.atleast_1d(np.asarray(explainer.expected_value, dtype=float))
    return sv, base


def stratified_sample(y, per_cluster, seed):
    rng = np.random.default_rng(seed)
    pos = []
    for c in np.sort(y.unique()):
        idx = np.flatnonzero(y.to_numpy() == c)
        pos.extend(idx if len(idx) <= per_cluster else rng.choice(idx, per_cluster, replace=False))
    return np.sort(np.asarray(pos))


# ----------------------------------------------------------------------------------- tree rules

def to_raw(feature, value, params):
    """Map a value on the preprocessed scale back to the feature's original units."""
    p = params.set_index("feature").loc[feature]
    v = float(p["center"]) + float(p["scale"]) * float(value)
    if p["transform"] == "log1p":
        return math.expm1(v)
    if p["transform"] == "logit":
        return 1 / (1 + math.exp(-v))
    return v


def undefined_position(feature, params):
    """Preprocessed value given to wallets where the feature is undefined (NULL), or None if never NULL."""
    p = params.set_index("feature").loc[feature]
    if float(p["null_share"]) == 0:
        return None
    return (float(p["fill_value"]) - float(p["center"])) / float(p["scale"])


def fit_tree(X, y, depth, s, seed):
    n_leaf = max(1, int(math.ceil(float(s["tree"]["min_samples_leaf_share"]) * len(X))))
    return DecisionTreeClassifier(max_depth=int(depth), min_samples_leaf=n_leaf,
                                  class_weight=s["surrogate"].get("class_weight"),
                                  random_state=int(seed)).fit(X.to_numpy(), y.to_numpy())


def fidelity(tree_pred, y):
    return {"accuracy": float(accuracy_score(y, tree_pred)),
            "balanced_accuracy": float(balanced_accuracy_score(y, tree_pred))}


def _fmt(v):
    return f"{v:.4g}"


def tree_rules(tree, X, y, params):
    """One row per leaf: readable rule in original units, size, cluster mix, and NULL notes."""
    t = tree.tree_
    names = list(X.columns)
    leaf_of = tree.apply(X.to_numpy())
    counts = pd.crosstab(leaf_of, y.to_numpy())
    rows = []

    def walk(node, bounds):
        if t.children_left[node] == t.children_right[node]:          # leaf
            parts, notes = [], []
            for f, (lo, hi) in bounds.items():
                lo_raw = None if lo is None else to_raw(f, lo, params)
                hi_raw = None if hi is None else to_raw(f, hi, params)
                if lo is not None and hi is not None:
                    parts.append(f"{_fmt(lo_raw)} < {f} <= {_fmt(hi_raw)}")
                elif hi is not None:
                    parts.append(f"{f} <= {_fmt(hi_raw)}")
                else:
                    parts.append(f"{f} > {_fmt(lo_raw)}")
                u = undefined_position(f, params)
                if u is not None and (lo is None or u > lo) and (hi is None or u <= hi):
                    notes.append(f)
            c = counts.loc[node] if node in counts.index else pd.Series(dtype=float)
            n = int(c.sum())
            pred = int(tree.classes_[int(np.argmax(t.value[node][0]))])
            rows.append({"leaf": int(node), "predicted_cluster": pred, "n_wallets": n,
                         "purity": float(c.get(pred, 0) / n) if n else 0.0,
                         "rule": " AND ".join(parts) if parts else "(all wallets)",
                         "includes_undefined": ", ".join(notes),
                         "cluster_mix": ", ".join(f"{int(k)}: {int(v)}" for k, v in c.items() if v > 0)})
            return
        f, thr = names[t.feature[node]], float(t.threshold[node])
        lo, hi = bounds.get(f, (None, None))
        left = dict(bounds)
        left[f] = (lo, thr if hi is None else min(hi, thr))
        walk(t.children_left[node], left)
        right = dict(bounds)
        right[f] = (thr if lo is None else max(lo, thr), hi)
        walk(t.children_right[node], right)

    walk(0, {})
    return pd.DataFrame(rows).sort_values(["predicted_cluster", "n_wallets"], ascending=[True, False]).reset_index(drop=True)


def rules_by_cluster(tree, rules, X, y):
    """For each cluster: leaves that predict it, the share of the cluster they cover, and their precision."""
    leaf_of = tree.apply(X.to_numpy())
    t = y.to_numpy()
    rows = []
    for c in np.sort(np.unique(t)):
        leaves = rules.leaf[rules.predicted_cluster == c].to_numpy()
        in_leaves = np.isin(leaf_of, leaves)
        hit = int((in_leaves & (t == c)).sum())
        rows.append({"cluster": int(c), "size": int((t == c).sum()), "n_leaves": len(leaves),
                     "coverage": hit / int((t == c).sum()),
                     "precision": hit / int(in_leaves.sum()) if in_leaves.any() else 0.0})
    return pd.DataFrame(rows)
