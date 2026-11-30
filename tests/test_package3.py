"""Package 3 (persona discovery): clustering, stability, selection, surrogate helpers, notebooks.

Synthetic data only, except the config checks; no feature run is needed.
"""

import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sklearn")

from pipeline.features import clustering as cl
from pipeline.features import registry
from pipeline.features import surrogate as sg
from pipeline.features.analysis_config import load_config

REPO = Path(__file__).resolve().parents[1]
NB_DIR = REPO / "notebooks" / "trader_intelligence"
NOTEBOOKS = [NB_DIR / f"{n}.ipynb" for n in ("02_kmeans", "03_hdbscan", "04_random_forest",
                                             "05_permutation_importance", "06_shap", "07_decision_tree")]
ST = {"solution_min_median_ari": 0.8, "cluster_stable_jaccard": 0.75, "cluster_weak_jaccard": 0.6,
      "match_jaccard": 0.5, "min_cluster_share": 0.01}


def blobs(n_per=60, centers=((0, 0), (8, 0), (0, 8)), seed=0, spread=0.5):
    rng = np.random.default_rng(seed)
    X = np.vstack([rng.normal(c, spread, size=(n_per, 2)) for c in centers])
    y = np.repeat(np.arange(len(centers)), n_per)
    return X, y


def toy_settings(**over):
    s = {"representations": {"scaled": {}, "pca": {"variance": 0.8}},
         "kmeans": {"k_values": [2, 3, 4], "n_init": 5},
         "hdbscan": {"min_cluster_size": [20], "min_samples": [5], "cluster_selection_method": "eom"},
         "stability": {"n_resamples": 5, "fraction": 0.8, "scale_min_cluster_size": True, **ST},
         "interpretation": {"A": {"method": "kmeans", "representation": "scaled", "setting": "auto"},
                            "B": {"method": "kmeans", "representation": "scaled", "setting": "auto"},
                            "include_noise": False},
         "surrogate": {"n_estimators": 30, "min_samples_leaf": 2, "max_features": "sqrt",
                       "class_weight": "balanced", "cv_folds": 3},
         "permutation": {"n_repeats": 3, "scoring": "balanced_accuracy", "groups": {"g1": ["a", "b"], "g2": ["c"]}},
         "tree": {"max_depth": [2], "min_samples_leaf_share": 0.01}}
    s.update(over)
    return s


# ---------------------------------------------------------------------------------- config

def test_repo_config_section_is_valid():
    cfg = load_config()
    s = cl.settings(cfg)
    assert s["status"] == "research"
    for e in "AB":
        cols = cfg.experiment_inputs(e)                       # unchanged approved lists
        groups = sg.feature_groups(s, cols)                    # every input in exactly one block
        assert sorted(c for g in groups.values() for c in g) == sorted(cols)
    assert len(cfg.experiment_inputs("A")) == 43 and len(cfg.experiment_inputs("B")) == 34
    # criteria fixed before analysis (persona_discovery.md 3)
    assert {k: s["stability"][k] for k in ST} == ST


def test_groups_only_contain_registry_inputs():
    s = cl.settings(load_config())
    for members in s["permutation"]["groups"].values():
        for c in members:
            f = registry.BY_NAME[c]
            assert f.set in ("A", "AB") and f.role in ("feature", "indicator")


def test_feature_groups_rejects_missing_and_duplicates():
    s = toy_settings()
    with pytest.raises(sg.SurrogateError):
        sg.feature_groups(s, ["a", "b", "c", "d"])
    s["permutation"]["groups"]["g3"] = ["a"]
    with pytest.raises(sg.SurrogateError):
        sg.feature_groups(s, ["a", "b", "c"])


def test_candidate_ids_round_trip():
    assert cl.parse_id(cl.kmeans_id(4)) == ("kmeans", {"k": 4})
    assert cl.parse_id(cl.hdbscan_id(100, 10)) == ("hdbscan", {"min_cluster_size": 100, "min_samples": 10})
    with pytest.raises(cl.ClusteringError):
        cl.parse_id("x4")


def test_seed_for_is_deterministic_and_key_dependent():
    assert cl.seed_for(1, "a", "B") == cl.seed_for(1, "a", "B")
    assert cl.seed_for(1, "a", "B") != cl.seed_for(1, "a", "A")


# ----------------------------------------------------------------------------- agreement

def test_best_match_and_noise():
    ref = np.array([0, 0, 0, 1, 1, 1, -1])
    other = np.array([5, 5, -1, 7, 7, 7, 5])
    bm = cl.best_match(ref, other).set_index("cluster")
    assert bm.loc[0, "best_match"] == 5 and bm.loc[0, "jaccard"] == pytest.approx(2 / 4)
    assert bm.loc[1, "jaccard"] == 1.0
    assert -1 not in bm.index
    allnoise = cl.best_match(np.array([0, 0]), np.array([-1, -1]))
    assert allnoise.jaccard.tolist() == [0.0]


def test_relabel_by_size_keeps_noise():
    out = cl.relabel_by_size(np.array([3, 3, 1, 1, 1, -1, 2]))
    assert out.tolist() == [1, 1, 0, 0, 0, -1, 2]


def test_cross_method_coverage():
    ref = np.array([0, 0, 0, 0, 1, 1])
    other = np.array([2, 2, -1, -1, 3, 3])
    t = cl.cross_method(ref, other).set_index("cluster")
    assert t.loc[0, "coverage"] == 0.5 and t.loc[0, "jaccard"] == 1.0
    assert t.loc[1, "coverage"] == 1.0


def test_kmeans_scan_on_blobs():
    X, y = blobs()
    labels, scan = cl.kmeans_scan(X, [2, 3, 4], 5, 0)
    assert cl.ari(labels["k3"], y) == pytest.approx(1.0)
    assert scan.set_index("k").silhouette.idxmax() == 3
    a, b = cl.kmeans_scan(X, [3], 5, 0)
    assert np.array_equal(a["k3"], labels["k3"])                 # deterministic


def test_hdbscan_scan_finds_blobs_and_noise():
    X, y = blobs(n_per=80)
    X = np.vstack([X, [[30, 30], [-30, 30]]])
    labels, scan = cl.hdbscan_scan(X, [(20, 5)])
    lab = labels["mcs20_ms5"]
    assert scan.n_clusters.iloc[0] == 3
    assert (lab[-2:] == cl.NOISE).all()
    assert cl.ari(lab[:-2], y) == pytest.approx(1.0)


def _frame(X):
    df = pd.DataFrame(X, columns=["n_trades", "n_games"]).abs() + 1   # registry count features (log1p)
    df.insert(0, "proxy_wallet", [f"w{i}" for i in range(len(df))])
    return df


PREP = {"transform_by_unit": {"count": "none"}, "transform_overrides": {}, "fill": "median",
        "scaling": "robust", "quantile_range": [5, 95]}


def test_resampling_stability_high_on_structure_and_low_on_noise():
    X, _ = blobs(n_per=60, centers=((0, 0), (10, 0), (0, 10)), spread=0.3)
    s = toy_settings()
    frame = _frame(X + 20)
    Z, info = cl.build_matrix(frame, ["n_trades", "n_games"], PREP, "scaled", s)
    ref, scan = cl.kmeans_scan(Z, [3], 5, 0)
    a, j = cl.resample_stability(frame, ["n_trades", "n_games"], PREP, "scaled", s, ref, cl.kmeans_fitter(5), None, 1)
    stab, pc = cl.summarize_stability(a, j, ref)
    assert stab.ari_median.iloc[0] > 0.95 and (pc.mean_jaccard > 0.9).all()

    rng = np.random.default_rng(3)
    noise = _frame(rng.uniform(0, 10, size=(180, 2)))
    Zn, _ = cl.build_matrix(noise, ["n_trades", "n_games"], PREP, "scaled", s)
    refn, _ = cl.kmeans_scan(Zn, [6], 5, 0)
    an, jn = cl.resample_stability(noise, ["n_trades", "n_games"], PREP, "scaled", s, refn, cl.kmeans_fitter(5), None, 1)
    stabn, _ = cl.summarize_stability(an, jn, refn)
    assert stabn.ari_median.iloc[0] < stab.ari_median.iloc[0]


def test_resampling_with_pca_keeps_dimension():
    X, _ = blobs()
    s = toy_settings()
    frame = _frame(X + 20)
    Z, info = cl.build_matrix(frame, ["n_trades", "n_games"], PREP, "pca", s)
    assert info.n_components == Z.shape[1] and 0 < info.variance_kept <= 1
    ref, _ = cl.kmeans_scan(Z, [3], 5, 0)
    a, _ = cl.resample_stability(frame, ["n_trades", "n_games"], PREP, "pca", s, ref, cl.kmeans_fitter(5),
                                 info.n_components, 2)
    assert len(a) == s["stability"]["n_resamples"]


# ----------------------------------------------------------------------------- selection

def _scan_stab(ari, sil, db, min_share):
    ks = list(range(2, 2 + len(ari)))
    scan = pd.DataFrame({"candidate": [f"k{k}" for k in ks], "k": ks, "silhouette": sil, "davies_bouldin": db,
                         "min_share": min_share})
    stab = pd.DataFrame({"candidate": scan.candidate, "ari_median": ari})
    return scan, stab


def test_propose_kmeans_rule():
    scan, stab = _scan_stab([0.95, 0.70, 0.90, 0.85], [0.20, 0.30, 0.25, 0.26], [1.5, 1.0, 1.2, 1.1],
                            [0.3, 0.2, 0.005, 0.1])
    sel, t = cl.propose_kmeans(scan, stab, ST)
    # k3 unstable (S1), k4 too small (S2); among k2 and k5, k5 has the better mean rank
    assert sel["admissible"] and sel["candidate"] == "k5"
    assert sel["admissible_candidates"] == ["k2", "k5"]


def test_propose_kmeans_fallback_is_marked():
    scan, stab = _scan_stab([0.5, 0.6], [0.2, 0.3], [1.0, 1.0], [0.3, 0.3])
    sel, _ = cl.propose_kmeans(scan, stab, ST)
    assert not sel["admissible"] and sel["candidate"] == "k3" and "NO k" in sel["reason"]


def test_propose_hdbscan_rule():
    scan = pd.DataFrame({"candidate": ["mcs60_ms10", "mcs100_ms10", "mcs150_ms10"], "min_cluster_size": [60, 100, 150],
                         "n_clusters": [5, 3, 1]})
    stab = pd.DataFrame({"candidate": scan.candidate, "ari_median": [0.85, 0.9, 0.99],
                         "weighted_mean_jaccard": [0.8, 0.8, 1.0]})
    sel, _ = cl.propose_hdbscan(scan, stab, ST)
    assert sel["candidate"] == "mcs100_ms10"       # tie on Jaccard -> larger min_cluster_size; mcs150 has 1 cluster


def test_cluster_status_rules():
    pc = pd.DataFrame({"cluster": [0, 1, 2, 3], "size": [10] * 4, "mean_jaccard": [0.9, 0.9, 0.7, 0.3]})
    cross = pd.DataFrame({"cluster": [0, 1, 2, 3], "best_match": [1, 2, 3, 4], "jaccard": [0.6, 0.2, 0.9, 0.9],
                          "coverage": [1.0] * 4})
    sens = pd.DataFrame({"cluster": [0, 1], "jaccard": [0.4, 0.9]})
    t = cl.cluster_status(pc, cross, sens, ST).set_index("cluster")
    assert t.status.tolist() == ["stable", "single-method", "indicative", "unstable"]
    assert t.c3_sensitivity.tolist() == [False, True, False, False]


# ------------------------------------------------------------------------ outputs, interpretation

class _Cfg:
    def __init__(self, root, clustering):
        self.analysis_root = Path(root)
        self.raw = {"clustering": clustering}


class _DS:
    run_id = "trader_features_test"


def _write_02(root, labels, selection):
    out = Path(root) / "02_kmeans" / _DS.run_id
    out.mkdir(parents=True)
    cl.save_labels(out, "A", "scaled", [f"w{i}" for i in range(len(labels["k2"]))], labels)
    (out / "selection.json").write_text(json.dumps(selection))
    (out / "manifest.json").write_text("{}")


def test_resolve_interpretation_auto_and_explicit(tmp_path):
    labels = {"k2": [0, 0, 1, 1], "k3": [0, 1, 2, 2]}
    sel = {"A": {"scaled": {"candidate": "k3", "admissible": True, "admissible_candidates": ["k3"]}}}
    _write_02(tmp_path, labels, sel)
    s = toy_settings()
    it = cl.resolve_interpretation(_Cfg(tmp_path, s), _DS, "A")
    assert it.candidate == "k3" and it.rule_proposed and it.admissible
    assert it.labels.tolist() == [0, 1, 2, 2]
    s["interpretation"]["A"]["setting"] = "k2"
    it = cl.resolve_interpretation(_Cfg(tmp_path, s), _DS, "A")
    assert it.candidate == "k2" and not it.rule_proposed and it.admissible is False
    s["interpretation"]["A"]["setting"] = "k9"
    with pytest.raises(cl.ClusteringError):
        cl.resolve_interpretation(_Cfg(tmp_path, s), _DS, "A")
    s["interpretation"]["A"]["setting"] = "mcs60_ms10"
    with pytest.raises(cl.ClusteringError):                      # wrong method for the candidate
        cl.resolve_interpretation(_Cfg(tmp_path, s), _DS, "A")


def test_resolve_interpretation_requires_completed_run(tmp_path):
    with pytest.raises(cl.ClusteringError, match="run 02_kmeans"):
        cl.resolve_interpretation(_Cfg(tmp_path, toy_settings()), _DS, "A")
    _write_02(tmp_path, {"k2": [0, 1]}, {"A": {"scaled": {"candidate": "k2", "admissible": True}}})
    (tmp_path / "02_kmeans" / _DS.run_id / "manifest.json").unlink()
    with pytest.raises(cl.ClusteringError, match="no manifest"):
        cl.resolve_interpretation(_Cfg(tmp_path, toy_settings()), _DS, "A")


# ------------------------------------------------------------------------------- surrogate

def _toy_xy(seed=0):
    rng = np.random.default_rng(seed)
    n = 300
    X = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n), "c": rng.normal(size=n)},
                     index=[f"w{i}" for i in range(n)])
    y = pd.Series((X.a > 0).astype(int) + 2 * (X.c > 1).astype(int), index=X.index)
    return X, y


def test_oof_predictions_use_held_out_folds():
    X, y = _toy_xy()
    s = toy_settings()
    folds = sg.fit_folds(X, y, s, 0)
    tests = np.concatenate([f.test for f in folds])
    assert sorted(tests.tolist()) == list(range(len(X)))         # every wallet held out exactly once
    oof = sg.oof_predictions(folds, X, y)
    assert (oof.cluster.to_numpy() == y.to_numpy()).all()
    assert np.allclose(oof.filter(like="p_").sum(axis=1), 1)
    assert (oof.predicted == oof.cluster).mean() > 0.85


def test_fit_folds_rejects_tiny_cluster():
    X, y = _toy_xy()
    y.iloc[:2] = 9
    y.iloc[2:] = y.iloc[2:].clip(upper=2)
    with pytest.raises(sg.SurrogateError):
        sg.fit_folds(X, y, toy_settings(), 0)


def test_group_permutation_finds_relevant_features():
    X, y = _toy_xy()
    s = toy_settings()
    folds = sg.fit_folds(X, y, s, 0)
    long = sg.permutation_importance(folds, X, y, {c: [c] for c in X.columns}, 3, "balanced_accuracy", 1)
    imp = sg.summarize_importance(long).set_index("group").mean_drop
    assert imp["a"] > 0.2 and imp["c"] > 0.05 and abs(imp["b"]) < 0.05
    assert {"recall_drop_0", "recall_drop_1"} <= set(long.columns)


def test_group_permutation_shuffles_block_jointly():
    """Two identical copies of the signal: each alone looks less important than the pair shuffled together."""
    X, y = _toy_xy()
    X["a2"] = X["a"]
    s = toy_settings()
    folds = sg.fit_folds(X, y, s, 0)
    single = sg.summarize_importance(sg.permutation_importance(folds, X, y, {c: [c] for c in X.columns}, 3,
                                                               "balanced_accuracy", 1)).set_index("group").mean_drop
    block = sg.summarize_importance(sg.permutation_importance(folds, X, y, {"ab": ["a", "a2"]}, 3,
                                                              "balanced_accuracy", 1)).set_index("group").mean_drop
    assert block["ab"] > max(single["a"], single["a2"]) + 0.05


def test_shap_values_are_additive():
    pytest.importorskip("shap")
    X, y = _toy_xy()
    m = sg.make_forest(toy_settings(), 0).fit(X.to_numpy(), y.to_numpy())
    sv, base = sg.shap_values(m, X.iloc[:40])
    assert sv.shape == (40, 3, y.nunique())
    assert np.allclose(base[None, :] + sv.sum(axis=1), m.predict_proba(X.iloc[:40].to_numpy()), atol=1e-6)


def test_stratified_sample():
    y = pd.Series([0] * 50 + [1] * 5)
    pos = sg.stratified_sample(y, 10, 0)
    assert (y.iloc[pos] == 0).sum() == 10 and (y.iloc[pos] == 1).sum() == 5


def test_to_raw_inverts_preprocessing():
    params = pd.DataFrame([{"feature": "n_trades", "transform": "log1p", "center": 2.0, "scale": 1.5,
                            "null_share": 0.0, "fill_value": 2.0},
                           {"feature": "share", "transform": "none", "center": 0.2, "scale": 0.5,
                            "null_share": 0.3, "fill_value": 0.2}])
    raw = 40.0
    z = (np.log1p(raw) - 2.0) / 1.5
    assert sg.to_raw("n_trades", z, params) == pytest.approx(raw)
    assert sg.to_raw("share", 0.4, params) == pytest.approx(0.4)
    assert sg.undefined_position("n_trades", params) is None
    assert sg.undefined_position("share", params) == 0.0


def test_tree_rules_cover_all_wallets_and_mark_undefined():
    X, y = _toy_xy()
    params = pd.DataFrame([{"feature": c, "transform": "none", "center": 0.0, "scale": 1.0,
                            "null_share": 0.5 if c == "a" else 0.0, "fill_value": 0.0} for c in X.columns])
    s = toy_settings()
    tree = sg.fit_tree(X, y, 2, s, 0)
    rules = sg.tree_rules(tree, X, y, params)
    assert rules.n_wallets.sum() == len(X)
    assert rules.rule.str.contains("a").any()
    # undefined a sits at 0: it satisfies "a <= t" only when t >= 0
    for row in rules.itertuples():
        if "a <= " in row.rule and " < a" not in row.rule:
            t = float(row.rule.split("a <= ")[1].split()[0])
            assert ("a" in row.includes_undefined.split(", ")) == (t >= 0)
    cov = sg.rules_by_cluster(tree, rules, X, y)
    assert ((cov.coverage >= 0) & (cov.coverage <= 1)).all()
    pred = tree.predict(X.to_numpy())
    assert sg.fidelity(pred, y.to_numpy())["accuracy"] == pytest.approx((pred == y.to_numpy()).mean())


# ------------------------------------------------------------------------------- notebooks

@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.name)
def test_notebook_structure(path):
    nb = json.loads(path.read_text())
    cells = nb["cells"]
    assert cells[0]["cell_type"] == "markdown"
    code = ["".join(c["source"]) for c in cells if c["cell_type"] == "code"]
    assert code and sum(c["cell_type"] == "markdown" for c in cells) >= len(code) // 2
    for c in cells:
        if c["cell_type"] == "code":
            assert c.get("outputs") == [] and c.get("execution_count") is None, "commit notebooks without outputs"
    source = "\n".join(code)
    ast.parse(source)
    for forbidden in ("pymysql", "sqlalchemy", "neo4j", "similarity", "trader_features_2026", "random_state=0"):
        assert forbidden not in source, forbidden
    assert "load_config()" in source and 'load_run("full")' in source
    assert "write_manifest(" in source and "require_ml(" in source
    text = path.read_text()
    assert chr(0x2014) not in text                                   # no em dashes
    for word in ("strategy", "profit", "exposure", "bet "):
        # wording rule (catalog 1.1) in code, labels, and titles
        assert word not in "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code").lower()
