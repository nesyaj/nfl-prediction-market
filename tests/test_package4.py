"""Package 4 (trader communities): snapshot, projection, Leiden, nulls, stability, comparison, notebooks.

Synthetic graphs with planted structure, except the config checks and one optional full-data test
that needs the local bronze rebuild (skipped otherwise).
"""

import ast
import json
import random
from fractions import Fraction
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("igraph")
pytest.importorskip("sklearn")

from pipeline.features import clustering as cl
from pipeline.features.analysis_config import load_config
from pipeline.similarity import community_compare as cc
from pipeline.similarity import communities as cm
from pipeline.similarity import incidence, nulls, snapshot

REPO = Path(__file__).resolve().parents[1]
NB_DIR = REPO / "notebooks" / "trader_intelligence"
NB08, NB09 = NB_DIR / "08_graph_communities.ipynb", NB_DIR / "09_community_comparison.ipynb"
PINNED_SHA = "2cc7a6475bcd645cac40d9ed909d8b4e739a2542417db0a395d39fb6b5f7e0d6"
ALG = {"method": "leiden", "objective": "modularity", "resolution": 1.0, "n_iterations": -1, "beta": 0.01}
CRIT = {"partition_beats_every_null": True, "solution_min_median_ari": 0.8, "min_community_share": 0.01,
        "community_stable_jaccard": 0.75, "community_weak_jaccard": 0.6, "half_match_jaccard": 0.5}


def toy_settings(**over):
    s = {"windows": ["pre", "all"], "min_degree": 3,
         "graph": {"min_shared": 3, "weight": "jaccard", "block_rows": 7},
         "algorithm": dict(ALG), "seeds": {"n_seeds": 4},
         "nulls": {"primary": "n2", "secondary": "n1", "base_seed": 11, "multipliers": {"n1": 10, "n2": 10},
                   "target_draws": 10, "min_draws": 5, "budget_minutes": 1, "draws": 10, "pilot_draws": 1},
         "halves": {"odd": [1, 3], "even": [2, 4]}, "criteria": dict(CRIT)}
    s.update(over)
    return s


def planted_wm(kind="market", n_per=30, weeks=4, games=10, seed=0):
    """Wallet x market rows with two planted groups.

    kind="market": both groups trade every week, group 0 in games 0-4 of each week, group 1 in games 5-9.
        Week-stratified shuffling (N2) destroys this structure.
    kind="timing": group 0 trades only in weeks 1-2, group 1 only in weeks 3-4, markets chosen at random
        within those weeks. N2 keeps each wallet's per-week counts, so it reproduces this structure."""
    rng = np.random.default_rng(seed)
    rows = []
    for g in (0, 1):
        for i in range(n_per):
            wallet = f"w{g}_{i:03d}"
            for wk in range(1, weeks + 1):
                if kind == "market":
                    pool = range(0, 5) if g == 0 else range(5, 10)
                    chosen = rng.choice(list(pool), size=3, replace=False)
                else:
                    if (g == 0) != (wk <= weeks // 2):
                        continue
                    chosen = rng.choice(games, size=4, replace=False)
                for c in chosen:
                    rows.append({"proxy_wallet": wallet, "game_id": f"g{wk}_{c:02d}", "week": wk,
                                 "trades": 2, "pre_trades": 1})
    return pd.DataFrame(rows)


def brute_edges(inc, min_shared):
    sets = [set(inc.X[i].indices) for i in range(inc.n)]
    out = {}
    for i, j in combinations(range(inc.n), 2):
        s = len(sets[i] & sets[j])
        if s >= min_shared:
            out[(i, j)] = Fraction(s, len(sets[i] | sets[j]))
    return out


# ------------------------------------------------------------------------------------------- config

def test_repo_config_section_is_valid_and_matches_approval():
    cfg = load_config()
    s = cm.settings(cfg)
    assert s["status"] == "research"
    assert s["graph"] == {"min_shared": 3, "weight": "jaccard", "block_rows": 1024}             # Q1
    assert s["algorithm"]["method"] == "leiden" and s["algorithm"]["cross_check"] == "louvain"   # Q2
    assert s["nulls"]["primary"] == "n2" and s["nulls"]["secondary"] == "n1"                    # Q3
    assert s["nulls"]["target_draws"] == 50 and s["nulls"]["draws"] == 50
    assert s["halves"] == {"odd": [1, 3, 5, 7, 9], "even": [2, 4, 6, 8]}                        # Q4
    assert s["criteria"] == CRIT                                                                 # Q5
    assert float(s["algorithm"]["resolution"]) == 1.0                                            # Q9
    assert s["pinned_incidence_sha256"] == PINNED_SHA
    assert s["nulls"]["base_seed"] == 20261118 and s["nulls"]["multipliers"] == {"n1": 20, "n2": 10}
    assert set(s["comparison"]["experiments"]) == {"A", "B"}
    # profile columns are activity / timing descriptors, never experiment inputs of B (style)
    assert not set(s["profile_columns"]) & set(cfg.experiment_inputs("B"))


def test_pinned_run_hash_agrees_when_present():
    cfg = load_config()
    run, sha = snapshot.pinned_from_config(cfg)
    recorded = snapshot.pinned_run_hash(run)
    if recorded is None:
        pytest.skip("pinned similarity run not on this machine")
    assert recorded == sha


def test_settings_rejects_unapproved_choices():
    base = toy_settings()
    for path, value in ((("algorithm", "resolution"), 0.5), (("algorithm", "objective"), "CPM"),
                        (("graph", "weight"), "count"), (("nulls", "draws"), 99)):
        bad = json.loads(json.dumps(base))
        bad[path[0]][path[1]] = value
        with pytest.raises(cm.CommunityError):
            cm.settings({"communities": bad})


def test_seed_for_matches_clustering():
    for keys in (("leiden", "all", 0), ("leiden-null", "pre", "n2", 7)):
        assert cm.seed_for(20261120, *keys) == cl.seed_for(20261120, *keys)


# ---------------------------------------------------------------------------------------- projection

def test_projection_matches_brute_force_and_block_size():
    wm = planted_wm("timing", n_per=12, seed=3)
    inc = incidence.build_incidence(wm, "all", 3)
    ref = brute_edges(inc, 3)
    for block in (1, 5, 1024):
        p = cm.project(inc, 3, block)
        got = {(int(a), int(b)): w for a, b, w in zip(p.src, p.dst, p.weight)}
        assert set(got) == set(ref)
        assert all(a < b for a, b in got)                                        # upper triangle only
        assert all(got[k] == float(ref[k]) for k in ref)                          # exact double from integers
        assert (p.shared >= 3).all()


def test_graph_summary_counts_isolated_and_components():
    sets = {"a": {1, 2, 3}, "b": {1, 2, 3, 4}, "c": {7, 8, 9}, "d": {7, 8, 9}, "e": {4, 5, 6}}
    inc = incidence.from_sets(sets, min_degree=3)
    p = cm.project(inc, 3, 2)
    s = cm.graph_summary(p)
    assert s["edges"] == 2 and s["isolated_wallets"] == 1 and s["components_excluding_isolated"] == 2
    assert s["largest_component_wallets"] == 2


# ----------------------------------------------------------------------------------------- detection

def test_leiden_recovers_planted_market_communities_and_is_seeded():
    wm = planted_wm("market")
    inc = incidence.build_incidence(wm, "all", 3)
    p = cm.project(inc, 3, 16)
    g = cm.to_graph(p)
    truth = np.array([int(w[1]) for w in inc.wallets])
    state = random.getstate()
    lab1, q1 = cm.leiden_partition(g, p, 5, ALG)
    assert random.getstate() == state                                             # module RNG restored
    lab2, q2 = cm.leiden_partition(g, p, 5, ALG)
    assert np.array_equal(lab1, lab2) and q1 == q2                                # reproducible
    assert cm.ari(lab1, truth) == pytest.approx(1.0)
    assert cm.split_communities(p, lab1) == 0                                     # Leiden: connected
    lv, _ = cm.louvain_partition(g, p, 5, ALG)
    assert cm.ari(lv, truth) == pytest.approx(1.0)
    assert q1 == pytest.approx(cm.modularity(g, lab1))


def test_canonical_labels_sizes_and_isolated():
    mem = [5, 5, 9, 9, 9, 2, 7]
    iso = np.array([False, False, False, False, False, False, True])
    lab = cm.canonical_labels(mem, iso)
    assert list(lab) == [1, 1, 0, 0, 0, 2, -1]


def test_split_communities_detects_disconnected_label():
    sets = {"a": {1, 2, 3}, "b": {1, 2, 3}, "c": {7, 8, 9}, "d": {7, 8, 9}}
    inc = incidence.from_sets(sets, min_degree=3)
    p = cm.project(inc, 3, 4)
    assert cm.split_communities(p, np.array([0, 0, 0, 0])) == 1
    assert cm.split_communities(p, np.array([0, 0, 1, 1])) == 0


def test_within_community_share_by_hand():
    sets = {"a": {1, 2, 3}, "b": {1, 2, 3}, "c": {1, 2, 3, 4}, "d": {9, 10, 11}}
    inc = incidence.from_sets(sets, min_degree=3)
    p = cm.project(inc, 3, 4)                 # edges a-b (1.0), a-c (0.75), b-c (0.75); d isolated
    share = cm.within_community_share(p, np.array([0, 0, 1, -1]))
    assert share[0] == pytest.approx(1.0 / 1.75) and share[2] == pytest.approx(0.0)
    assert np.isnan(share[3])


def test_partition_summary_small_and_coverage():
    lab = np.array([0] * 90 + [1] * 9 + [2] + [-1] * 0)
    s = cm.partition_summary(lab, 0.05)
    assert s["communities"] == 3 and s["large_communities"] == 2 and s["small_communities"] == 1
    assert s["share_in_large"] == pytest.approx(0.99) and s["singleton_communities"] == 1


# ----------------------------------------------------------------------------------------- agreement

def test_best_match_fast_equals_clustering_best_match():
    rng = np.random.default_rng(1)
    for _ in range(20):
        a = rng.integers(-1, 6, size=200)
        b = rng.integers(-1, 8, size=200)
        fast, slow = cm.best_match_fast(a, b), cl.best_match(a, b)
        assert list(fast.cluster) == list(slow.cluster) and list(fast["size"]) == list(slow["size"])
        assert np.allclose(fast.jaccard, slow.jaccard)
        hit = slow.jaccard > 0
        assert list(fast.best_match[hit].astype(int)) == [int(v) for v in slow.best_match[hit]]


def test_pairwise_ari_and_seed_stability():
    runs = np.array([[0, 0, 1, 1, 2, 2], [1, 1, 0, 0, 2, 2], [0, 0, 0, 1, 2, 2]])
    pa = cm.pairwise_ari(runs)
    assert len(pa) == 3 and pa.ari.iloc[0] == pytest.approx(1.0)
    st = cm.seed_stability(runs)
    assert list(st.community) == [0, 1, 2]
    assert st.set_index("community").loc[2, "mean_seed_jaccard"] == pytest.approx(1.0)
    assert st.set_index("community").loc[0, "min_seed_jaccard"] == pytest.approx(2 / 3)


def test_community_table_status_and_small_kept():
    lab = np.array([0] * 60 + [1] * 39 + [2])
    st = pd.DataFrame({"community": [0, 1, 2], "size": [60, 39, 1], "mean_seed_jaccard": [0.9, 0.65, 1.0],
                       "min_seed_jaccard": [0.8, 0.5, 1.0]})
    t = cm.community_table(lab, st, None, {**CRIT, "min_community_share": 0.05})
    assert list(t.status) == ["stable", "indicative", "small"]
    assert len(t) == 3                                                            # small community preserved


# ----------------------------------------------------------------------------------------- nulls

def test_null_draw_uses_phase_c_seed_and_checks_margins(monkeypatch):
    wm = planted_wm("market", n_per=15)
    inc = incidence.build_incidence(wm, "all", 3)
    s = toy_settings()
    seen = []
    real = nulls.generate

    def spy(inc_, null, mult, seed):
        seen.append(seed)
        return real(inc_, null, mult, seed)
    monkeypatch.setattr(nulls, "generate", spy)
    out = cm.null_draw(inc, "n2", 10, 3, 11, 99, s)
    assert seen == [nulls.draw_seed(11, "all", "n2", 10, 3)]
    assert set(out) >= {"modularity", "edges", "communities", "seconds"}
    assert not any(isinstance(v, (list, np.ndarray)) for v in out.values())      # no labels, no pairs


def test_planted_market_structure_beats_n2_but_timing_structure_does_not(tmp_path):
    s = toy_settings()
    results = {}
    for kind in ("market", "timing"):
        wm = planted_wm(kind, n_per=25, seed=0)    # deterministic; timing p is ~ uniform across seeds
        inc = incidence.build_incidence(wm, "all", 3)
        p = cm.project(inc, 3, 64)
        _, q = cm.leiden_partition(cm.to_graph(p), p, 1, ALG)
        d = cm.null_distribution(inc, "n2", s, 10, "toy" + kind, 7, cache_dir=tmp_path)
        results[kind] = cm.significance(q, d.modularity)
        again = cm.null_distribution(inc, "n2", s, 10, "toy" + kind, 7, cache_dir=tmp_path)    # cached
        assert again.equals(d)
    assert results["market"]["beats_every_draw"] and results["market"]["p_upper"] == pytest.approx(1 / 11)
    assert results["market"]["standardized_difference"] > 10
    # timing-only structure is reproduced by the week-stratified null: not above every draw, small z
    assert not results["timing"]["beats_every_draw"]
    assert abs(results["timing"]["standardized_difference"]) < 3


def test_significance_uses_finite_simulation_correction():
    t = cm.significance(0.5, [0.1, 0.2, 0.5, 0.6])
    assert t["p_upper"] == pytest.approx((1 + 2) / 5) and not t["beats_every_draw"]
    t = cm.significance(0.9, [0.1, 0.2])
    assert t["p_upper"] == pytest.approx(1 / 3) and t["p_upper"] > 0 and t["beats_every_draw"]


def test_recommended_draws_rule():
    n = {"target_draws": 50, "min_draws": 20, "budget_minutes": 60}
    assert cm.recommended_draws(10, n)[0] == 50                # 50 x 10 s = 8.3 min
    assert cm.recommended_draws(100, n)[0] == 30               # 36 fit -> 30
    assert cm.recommended_draws(400, n)[0] is None             # 9 fit < 20


def test_partition_criteria_wording_does_not_overstate():
    fail = cm.significance(0.3, [0.29, 0.31, 0.32])
    c = cm.partition_criteria(fail, [0.9, 0.85, 0.7], CRIT)
    assert not c["P1_beats_every_primary_null"] and c["P2_pass"]
    assert c["reading"].startswith("Insufficient evidence against N2")
    assert "does not show that week timing explains all" in c["reading"]
    ok = cm.partition_criteria(cm.significance(0.5, [0.1, 0.2]), [0.5], CRIT)
    assert ok["P1_beats_every_primary_null"] and not ok["P2_pass"]


# ----------------------------------------------------------------------------------------- halves

def test_half_incidence_and_half_stability():
    wm = planted_wm("market", n_per=20, weeks=4)
    s = toy_settings()
    full = incidence.build_incidence(wm, "all", 3)
    p = cm.project(full, 3, 64)
    full_lab, _ = cm.leiden_partition(cm.to_graph(p), p, 1, ALG)
    halves = {}
    for name in ("odd", "even"):
        h = cm.half_incidence(wm, "all", s["halves"][name], 3)
        assert set(h.weeks) == set(s["halves"][name])
        hp = cm.project(h, 3, 64)
        halves[name] = (cm.leiden_partition(cm.to_graph(hp), hp, 1, ALG)[0], h.wallets)
    per, part = cm.half_stability(full_lab, full.wallets, halves, CRIT)
    assert part["ari_odd_vs_even"] == pytest.approx(1.0)
    assert per.half_matched.all() and set(per.columns) >= {"odd_jaccard", "even_jaccard"}


def test_half_stability_partial_and_missing_communities():
    full = np.array([0, 0, 0, 1, 1, 2])
    wallets = np.array(list("abcdef"), dtype=object)
    odd = (np.array([5, 5, 7, 7]), np.array(list("abde"), dtype=object))        # community 2 ("f") absent
    even = (np.array([3, 3, 4, 4]), np.array(list("abcd"), dtype=object))        # c moves to d's community
    per, part = cm.half_stability(full, wallets, {"odd": odd, "even": even}, CRIT)
    per = per.set_index("community")
    assert 2 not in per.index                                                     # absent from both halves
    assert per.loc[0, "odd_jaccard"] == pytest.approx(1.0) and per.loc[0, "even_jaccard"] == pytest.approx(2 / 3)
    assert per.loc[1, "even_jaccard"] == pytest.approx(0.5) and bool(per.loc[1, "half_matched"])
    st = pd.DataFrame({"community": [0, 1, 2], "size": [3, 2, 1], "mean_seed_jaccard": [1.0, 1.0, 1.0],
                       "min_seed_jaccard": [1.0, 1.0, 1.0]})
    t = cm.community_table(full, st, per.reset_index().query("community != 2"), {**CRIT, "min_community_share": 0.0})
    assert t.set_index("community").loc[2, "half_matched"] == False             # noqa: E712 (absent -> False)
    assert t.half_matched.dtype == bool
    assert {"odd_community", "even_match", "jaccard", "matched"} <= set(part["odd_vs_even_best_match"][0])


def test_null_cache_key_changes_with_settings_and_igraph_version(monkeypatch):
    s = toy_settings()
    k1 = cm.null_cache_key("sha", "all", "n2", 10, 1, 2, s)
    s2 = toy_settings(algorithm={**ALG, "beta": 0.02})
    assert cm.null_cache_key("sha", "all", "n2", 10, 1, 2, s2) != k1
    monkeypatch.setattr(cm.ig, "__version__", "0.0.0")
    assert cm.null_cache_key("sha", "all", "n2", 10, 1, 2, s) != k1


# ------------------------------------------------------------------------------------- outputs

def test_wallet_frame_is_per_wallet_only():
    wm = planted_wm("market", n_per=10)
    results = {}
    for w in ("pre", "all"):
        inc = incidence.build_incidence(wm if w == "all" else wm.iloc[::2], w, 3)
        p = cm.project(inc, 3, 64)
        lab, _ = cm.leiden_partition(cm.to_graph(p), p, 1, ALG)
        st = cm.seed_stability(np.vstack([lab, lab]))
        results[w] = cm.WindowResult(w, inc.wallets, lab, cm.within_community_share(p, lab),
                                     cm.community_table(lab, st, None, CRIT))
    df = cm.wallet_frame(results, results["all"].wallets)
    assert len(df) == len(results["all"].wallets) and df.proxy_wallet.is_unique
    assert df.columns.tolist()[:3] == ["proxy_wallet", "in_sim_cohort_pre", "in_sim_cohort_all"]
    wallet_like = [c for c in df.columns if df[c].astype(str).str.startswith("w").any()]
    assert wallet_like == ["proxy_wallet"]                                        # no second wallet column
    out_pre = df[df.in_sim_cohort_pre == 0]
    assert out_pre.community_id_pre.isna().all()


def test_wallet_frame_labels_align_with_wallets_including_isolated():
    tab = pd.DataFrame({"community": [0, 1], "size": [2, 1], "status": ["stable", "small"]})
    res = {"all": cm.WindowResult("all", np.array(["c", "a", "b", "d"], dtype=object), np.array([0, 0, 1, -1]),
                                  np.array([0.5, 0.6, 1.0, np.nan]), tab)}
    df = cm.wallet_frame(res, np.array(["d", "b", "a", "c"], dtype=object)).set_index("proxy_wallet")
    assert df.loc["c", "community_id_all"] == 0 and df.loc["a", "community_id_all"] == 0
    assert df.loc["b", "community_status_all"] == "small" and df.loc["b", "community_size_all"] == 1
    assert df.loc["d", "community_id_all"] == -1 and df.loc["d", "community_status_all"] == "isolated"
    assert pd.isna(df.loc["d", "community_size_all"]) and np.isnan(df.loc["d", "within_community_share_all"])
    assert df.loc["a", "within_community_share_all"] == pytest.approx(0.6)


def test_library_functions_never_write_pairs(tmp_path):
    """Run the whole per-window procedure with a cache and check every file written."""
    wm = planted_wm("market", n_per=15)
    inc = incidence.build_incidence(wm, "all", 3)
    cm.null_distribution(inc, "n2", toy_settings(), 3, "toy", 1, cache_dir=tmp_path)
    for f in tmp_path.rglob("*"):
        if f.is_file():
            text = f.read_text()
            assert "w0_" not in text and "w1_" not in text                     # no wallet IDs at all


# ----------------------------------------------------------------------------------------- snapshot

def _snap_frame():
    wm = planted_wm("market", n_per=5)
    ref = {"wallet_games": len(wm), "wallets": wm.proxy_wallet.nunique(), "games": wm.game_id.nunique(),
           "trades": int(wm.trades.sum()), "pregame_trades": int(wm.pre_trades.sum())}
    return wm.sort_values(["proxy_wallet", "game_id"]).reset_index(drop=True), ref


def test_snapshot_refuses_wrong_hash_and_writes_nothing(tmp_path):
    wm, ref = _snap_frame()
    out, man = snapshot.write_snapshot(wm, ref, {"source": "local"}, "run", "0" * 64, tmp_path)
    assert out is None and man["status"] == "failed"
    assert not any(tmp_path.iterdir())


def test_snapshot_round_trip_and_tamper_detection(tmp_path):
    wm, ref = _snap_frame()
    sha = incidence.content_sha256(wm)
    out, man = snapshot.write_snapshot(wm, ref, {"source": "local"}, "run", sha, tmp_path)
    assert man["status"] == "validated" and out.name == f"incidence_{sha[:12]}_local"
    snap = snapshot.load_snapshot(root=tmp_path, pinned_sha=sha, source="auto")
    assert snap.source == "local" and snap.wm.equals(wm)
    out_g, _ = snapshot.write_snapshot(wm, ref, {"source": "gold"}, "run", sha, tmp_path)
    assert snapshot.load_snapshot(root=tmp_path, pinned_sha=sha, source="auto").source == "gold"   # Gold preferred
    wm.iloc[:-1].to_parquet(out_g / snapshot.FILE, index=False)
    with pytest.raises(snapshot.SnapshotError):
        snapshot.load_snapshot(root=tmp_path, pinned_sha=sha, source="gold")
    with pytest.raises(snapshot.SnapshotError):
        snapshot.load_snapshot(root=tmp_path, pinned_sha="f" * 64, source="auto")


# ----------------------------------------------------------------------------------------- comparison

def _comms_frame():
    return pd.DataFrame({"proxy_wallet": ["a", "b", "c", "d", "e", "f"],
                         "in_sim_cohort_all": [1] * 6, "community_id_all": pd.array([0, 0, 1, 1, -1, 1], "Int64"),
                         "in_sim_cohort_pre": [1, 1, 0, 0, 0, 0],
                         "community_id_pre": pd.array([0, 0, None, None, None, None], "Int64")})


def test_align_counts_and_treatments():
    beh = pd.Series([1, 1, 0, -1, 0, 0, 2], index=["a", "b", "c", "d", "e", "x", "y"])
    pair, counts = cc.align(_comms_frame(), "all", beh)
    assert counts["intersection"] == 5 and counts["community_only"] == 1 and counts["behavioural_only"] == 2
    assert counts["isolated_in_intersection"] == 1 and counts["noise_in_intersection"] == 1
    a, b = cc.treat(pair, "exclude")
    assert len(a) == 3
    a, b = cc.treat(pair, "as_label")
    assert len(a) == 5
    pre, c2 = cc.align(_comms_frame(), "pre", beh)
    assert c2["community_cohort"] == 2 and len(pre) == 2


def test_agreement_and_permutation_baseline():
    a = np.repeat([0, 1, 2], 50)
    out = cc.agreement(a, a)
    assert out["ari"] == pytest.approx(1.0) and out["nmi"] == pytest.approx(1.0)
    base = cc.permutation_baseline(a, a, 50, 3)
    assert base["ari_p_upper"] == pytest.approx(1 / 51) and base["ari_perm_q95"] < 0.2
    rng = np.random.default_rng(0)
    b = rng.integers(0, 3, 150)
    base = cc.permutation_baseline(a, b, 50, 3)
    assert 1 / 51 <= base["ari_p_upper"] <= 1


def test_display_labels_and_small_ids_are_presentation_only():
    lab = np.array([0] * 50 + [1] * 3 + [-1] * 2)
    shown = cm.display_labels(lab, [1])
    assert list(shown[[0, 50, 53]]) == ["0", "small", "isolated"]                # -1 never becomes "small"
    assert len(np.unique(lab)) == 3                                               # input untouched
    comms = pd.DataFrame({"community_id_all": pd.array([0, 0, 1, -1, None], "Int64"),
                          "community_status_all": ["stable", "stable", "small", "isolated", None]})
    assert cc.small_ids(comms, "all") == [1]


def test_load_communities_refuses_incomplete_or_modified(tmp_path):
    class C:
        analysis_root = tmp_path
        raw = {"communities": {"pinned_incidence_sha256": PINNED_SHA}}
    out = tmp_path / cm.NOTEBOOK / "run1"
    out.mkdir(parents=True)
    _comms_frame().to_parquet(out / "communities.parquet", index=False)
    with pytest.raises(cm.CommunityError):
        cm.load_communities(C, "run1")                                            # no manifest
    import hashlib
    h = hashlib.sha256((out / "communities.parquet").read_bytes()).hexdigest()
    (out / "manifest.json").write_text(json.dumps({"files": {"communities.parquet": h},
                                                   "snapshot": {"incidence_content_sha256": PINNED_SHA}}))
    df, _ = cm.load_communities(C, "run1")
    assert len(df) == 6
    (out / "manifest.json").write_text(json.dumps({"files": {"communities.parquet": "0"},
                                                   "snapshot": {"incidence_content_sha256": PINNED_SHA}}))
    with pytest.raises(cm.CommunityError):
        cm.load_communities(C, "run1")


# ----------------------------------------------------------------------------------------- independence

FEATURE_IMPORTS = ("pipeline.features.dataset", "pipeline.features.clustering", "pipeline.features.preprocess",
                   "pipeline.features.analysis_config", "pipeline.features.registry", "pipeline.features.surrogate")


@pytest.mark.parametrize("module", ["communities.py", "community_compare.py", "community_pilot.py", "snapshot.py"])
def test_graph_code_never_reads_behavioural_features(module):
    tree = ast.parse((REPO / "pipeline" / "similarity" / module).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    allowed_in_cli = {"pipeline.features.analysis_config", "pipeline.features.analysis_config.load_config"}
    bad = {m for m in imported if m.startswith(FEATURE_IMPORTS)}
    if module in ("community_pilot.py", "snapshot.py"):
        bad -= allowed_in_cli                     # CLIs read the config file only
    assert not bad, bad


def _code(path):
    nb = json.loads(path.read_text())
    return nb, [("".join(c["source"])) for c in nb["cells"] if c["cell_type"] == "code"]


def test_notebook_08_detects_before_loading_features_and_never_uses_labels():
    _, code = _code(NB08)
    src = "\n".join(code)
    for forbidden in ("clustering", "resolve_interpretation", "experiment_inputs", "load_labels", "preprocess(",
                      "kmeans", "hdbscan"):
        assert forbidden not in src, forbidden
    first_features = next(i for i, c in enumerate(code) if 'load_run("full")' in c)
    for step in ("leiden_partition(", "null_distribution(", "half_stability("):
        assert next(i for i, c in enumerate(code) if step in c) < first_features, step


def test_notebook_09_never_chooses_solutions_by_agreement():
    _, code = _code(NB09)
    src = "\n".join(code)
    assert "resolve_interpretation(" in src and "load_communities(" in src
    for forbidden in ("kmeans_scan", "hdbscan_scan", "load_labels", "load_selection", "propose_", "fit_kmeans",
                      "fit_hdbscan", "leiden_partition", "to_graph("):
        assert forbidden not in src, forbidden


@pytest.mark.parametrize("path", [NB08, NB09], ids=lambda p: p.name)
def test_notebook_structure(path):
    nb, code = _code(path)
    cells = nb["cells"]
    assert cells[0]["cell_type"] == "markdown"
    assert code and sum(c["cell_type"] == "markdown" for c in cells) >= len(code) // 2
    for c in cells:
        if c["cell_type"] == "code":
            assert c.get("outputs") == [] and c.get("execution_count") is None, "commit notebooks without outputs"
    source = "\n".join(code)
    ast.parse(source)
    for forbidden in ("pymysql", "sqlalchemy", "neo4j", "trader_features_2026", "random_state=0", "to_csv(out / \"edges",
                      "s3"):
        assert forbidden not in source, forbidden
    assert "load_config()" in source and 'load_run("full")' in source
    assert "write_manifest(" in source and "require_graph(" in source
    text = path.read_text()
    assert chr(0x2014) not in text                                                # no em dashes
    lower = source.lower()
    for word in ("strategy", "profit", "exposure", "bet ", "coordinat", "network of traders"):
        assert word not in lower, word


# ----------------------------------------------------------------------------------------- full data

def test_full_data_edge_counts_match_phase_c_handoff():
    """Optional: needs local bronze and the validated graph extract (skips otherwise)."""
    try:
        from pipeline.similarity import params, sources
        wm, _, _ = sources.run_local(dict(params.SCOPE))
    except Exception as exc:                       # noqa: BLE001 (any missing input means skip)
        pytest.skip(f"local source unavailable: {exc}")
    assert incidence.content_sha256(wm) == PINNED_SHA
    edges = {}
    for w in ("pre", "all"):
        inc = incidence.build_incidence(wm, w, 3)
        p = cm.project(inc, 3, 1024)
        edges[w] = p.m
        del p
    assert edges == {"pre": 580694, "all": 3292633}
