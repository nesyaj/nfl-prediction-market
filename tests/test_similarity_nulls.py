"""Phase C null models, convergence rules, and the dataset build (VC6, VC7 logic, VC8, VC10)."""

import json
import random

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")
pytest.importorskip("pyarrow")

from pipeline.similarity import (convergence, empirical, extract, incidence, metrics, nulls, params,  # noqa: E402
                                 registry, s3, simulate)
from pipeline.similarity import dataset as sim_dataset  # noqa: E402

SIM = {"min_degree": 3, "min_shared": 3, "k": 5, "tau": 0.5}


def random_wm(seed=0, n_wallets=120, weeks=3, games_per_week=6):
    rng = random.Random(seed)
    games = [(f"G{w}_{g}", w) for w in range(1, weeks + 1) for g in range(games_per_week)]
    weights = [rng.random() + 0.2 for _ in games]
    rows = []
    for i in range(n_wallets):
        d = min(len(games), max(1, int(rng.paretovariate(1.2)) + 1))
        chosen = set()
        while len(chosen) < d:
            chosen.add(rng.choices(range(len(games)), weights)[0])
        for gi in sorted(chosen):
            trades = rng.randint(1, 4)
            rows.append((f"w{i:03d}", games[gi][0], games[gi][1], trades, rng.randint(0, trades)))
    wm = pd.DataFrame(rows, columns=["proxy_wallet", "game_id", "week", "trades", "pre_trades"])
    return wm.sort_values(["proxy_wallet", "game_id"]).reset_index(drop=True)


def inc_all(seed=0):
    return incidence.build_incidence(random_wm(seed), "all", 3)


# ------------------------------------------------------------------ VC6 margins and reproducibility

@pytest.mark.parametrize("null", ["n0", "n1", "n2"])
def test_null_margins_are_preserved(null):
    inc = inc_all(1)
    for r in range(5):
        rows = nulls.generate(inc, null, 10, nulls.draw_seed(7, "all", null, 10, r))
        ni = nulls.to_incidence(inc, rows)
        nulls.check_margins(inc, ni, null)                           # raises on violation
        assert all(len(set(x)) == len(x) for x in rows)               # 0/1 matrix


def test_margin_check_detects_violations():
    inc = inc_all(2)
    rows = nulls.row_lists(inc)
    moved = [list(r) for r in rows]
    i = next(i for i, r in enumerate(moved) if 0 not in r)
    moved[i][0] = 0                                                  # changes two market sizes
    with pytest.raises(AssertionError, match="market sizes"):
        nulls.check_margins(inc, nulls.to_incidence(inc, [sorted(set(r)) for r in moved]), "n1")
    n1 = nulls.to_incidence(inc, nulls.generate(inc, "n1", 10, 3))
    if not np.array_equal(nulls.week_degrees(n1), nulls.week_degrees(inc)):
        with pytest.raises(AssertionError, match="week"):
            nulls.check_margins(inc, n1, "n2")


def test_draws_are_deterministic_and_seed_dependent():
    inc = inc_all(3)
    a = nulls.generate(inc, "n2", 10, nulls.draw_seed(1, "all", "n2", 10, 0))
    b = nulls.generate(inc, "n2", 10, nulls.draw_seed(1, "all", "n2", 10, 0))
    c = nulls.generate(inc, "n2", 10, nulls.draw_seed(1, "all", "n2", 10, 1))
    assert a == b and a != c
    assert nulls.draw_seed(1, "all", "n2", 10, 0) == nulls.draw_seed(1, "all", "n2", 10, 0)


def test_results_do_not_depend_on_workers_or_cache(tmp_path):
    incs = {"all": inc_all(4)}
    jobs = [("all", "n1", 10, r) for r in range(4)] + [("all", "n2", 10, r) for r in range(4)]
    one = simulate.run_draws(incs, jobs, SIM, 64, 5, workers=1)
    two = simulate.run_draws(incs, jobs, SIM, 1024, 5, workers=2, cache_dir=tmp_path)
    cached = simulate.run_draws(incs, jobs, SIM, 1024, 5, workers=1, cache_dir=tmp_path)
    for job in jobs:
        assert np.array_equal(one[job][0], two[job][0]) and np.array_equal(two[job][0], cached[job][0])
        assert one[job][1] == two[job][1] == cached[job][1]


def test_curveball_on_a_tiny_matrix_only_swaps_exclusive_markets():
    rows = [[0, 1], [1, 2]]
    seen = set()
    for s in range(30):
        out = nulls.curveball(rows, 1, random.Random(s))
        assert all(1 in r for r in out) and sorted(len(r) for r in out) == [2, 2]
        seen.add(tuple(map(tuple, out)))
    assert seen == {((0, 1), (1, 2)), ((1, 2), (0, 1))}


# ------------------------------------------------------------------ VC6 behaviour fixtures

def blocks_wm():
    """Two groups that each trade within their own markets, all in one week (planted structure)."""
    rng = random.Random(11)
    rows = []
    for g, markets in (("a", range(0, 10)), ("b", range(10, 20))):
        for i in range(30):
            for m in rng.sample(list(markets), 4):
                rows.append((f"{g}{i:02d}", f"M{m:02d}", 1, 1, 1))
    return pd.DataFrame(rows, columns=["proxy_wallet", "game_id", "week", "trades", "pre_trades"])


def lift_vs(inc_obs, inc_null_source, null, draws=20):
    obs = metrics.wallet_summaries(inc_obs, 5, 0.5, 3).topk_jaccard.to_numpy()
    null_topk = np.vstack([simulate.evaluate(inc_null_source, nulls.generate(inc_null_source, null, 10, r), null,
                                             SIM, 1024)[0] for r in range(draws)])
    return obs.mean() / null_topk.mean()


def test_planted_structure_has_lift_above_one_and_null_data_does_not():
    inc = incidence.build_incidence(blocks_wm(), "all", 3)
    assert lift_vs(inc, inc, "n1") > 1.2
    fake = nulls.to_incidence(inc, nulls.generate(inc, "n1", 20, 999))      # data generated by the null
    assert 0.95 < lift_vs(fake, fake, "n1") < 1.05


def test_rigid_wallets_partial_vary_but_fully_rigid_are_fixed():
    """similarity.md section 4. A wallet with some markets in a fully occupied week still varies under N2.
    A wallet whose markets ALL lie in fully occupied weeks has s_ij = sum of j's degrees in those weeks,
    which N2 preserves, so its overlaps and top-k are identical in every draw (lift exactly 1)."""
    wm = random_wm(5, n_wallets=60, weeks=2, games_per_week=4)
    extra = pd.DataFrame([("full", f"G1_{g}", 1, 1, 1) for g in range(4)]
                         + [("part", f"G1_{g}", 1, 1, 1) for g in range(4)] + [("part", "G2_0", 2, 1, 1)],
                         columns=wm.columns)
    inc = incidence.build_incidence(pd.concat([wm, extra], ignore_index=True), "all", 3)
    full, part = list(inc.wallets).index("full"), list(inc.wallets).index("part")
    share = nulls.rigid_share(inc)
    assert share[full] == 1.0 and share[part] == pytest.approx(0.8)
    draws = [simulate.evaluate(inc, nulls.generate(inc, "n2", 10, r), "n2", SIM, 1024)[0] for r in range(10)]
    observed = metrics.wallet_summaries(inc, 5, 0.5, 3).topk_jaccard.to_numpy()
    assert {d[full] for d in draws} == {observed[full]}
    assert len({round(d[part], 12) for d in draws}) > 1


# ------------------------------------------------------------------ VC7 rules

def stats_list(mean_topk, identical, pert, n=10, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    return [{"mean_topk": mean_topk + noise * rng.standard_normal(), "identical_wallets": identical,
             "neighbour_pairs": 100, "perturbation": pert} for _ in range(n)]


def test_choose_multiplier_rules():
    same = {c: stats_list(0.4, 50, 0.6) for c in convergence.PILOT_MULTIPLIERS}
    assert convergence.choose_multiplier(same)[0] == 10
    drift = {**same, 10: stats_list(0.39, 50, 0.6)}                 # 10 vs 20 differs by 0.01 > 0.002
    assert convergence.choose_multiplier(drift)[0] == 20
    bad = {5: stats_list(0.30, 50, 0.4), 10: stats_list(0.35, 50, 0.5), 20: stats_list(0.38, 50, 0.55),
           40: stats_list(0.40, 50, 0.6)}
    chosen, comps = convergence.choose_multiplier(bad)
    assert chosen is None and set(comps) == {"5_vs_10", "10_vs_20", "20_vs_40"}
    counts = {**same, 20: stats_list(0.4, 60, 0.6)}                 # 20% change in a count
    assert convergence.choose_multiplier(counts)[0] is None


def test_monte_carlo_checks():
    rng = np.random.default_rng(1)
    null = 0.4 + 0.01 * rng.standard_normal((200, 500))
    values, checks = convergence.mc_checks(np.full(500, 0.44), null)
    assert all(c[3] for c in checks) and values["population_lift"] == pytest.approx(1.1, rel=1e-3)
    noisy = 0.4 + 0.2 * rng.standard_normal((20, 500))
    assert not all(c[3] for c in convergence.mc_checks(np.full(500, 0.44), noisy)[1])


def test_population_test():
    out = empirical.population_test(10.0, [1.0, 2.0, 3.0, 10.0])
    assert out["p_upper"] == pytest.approx(2 / 5) and out["ratio"] == pytest.approx(10 / 4)
    assert out["p_min_attainable"] == pytest.approx(1 / 5)


# ------------------------------------------------------------------ build, validate, write, load (C2)

@pytest.fixture(scope="module")
def built():
    wm = random_wm(8, n_wallets=150)
    ref = {"wallets": int(wm.proxy_wallet.nunique()), "wallet_games": len(wm), "games": int(wm.game_id.nunique()),
           "trades": int(wm.trades.sum()), "pregame_trades": int(wm.pre_trades.sum()), "sell_trades": 0,
           "notional_usd": "0"}
    cfg = {**params.NULLS, "draws": 30, "pilot_draws": 4}
    df, summary, checks, timings, incs = extract.build(wm, ref, params.SCOPE, SIM, cfg, 64, 1, None, None,
                                                       (None, None, None, None), pilot=True)
    return wm, ref, df, summary, checks


def test_build_produces_registry_shaped_valid_frame(built):
    wm, ref, df, summary, checks = built
    assert list(df.columns) == registry.columns() and len(registry.columns()) == 37
    assert len(df) == ref["wallets"]
    vc10 = [c for c in checks if c["check"].startswith("VC10")]
    assert vc10 and all(c["passed"] for c in vc10), [c for c in vc10 if not c["passed"]]
    assert [c for c in checks if c["passed"] is None]                 # references absent -> incomplete
    assert extract.status_of(checks) in ("incomplete", "failed")
    # observed columns equal a direct computation
    inc = incidence.build_incidence(wm, "pre", 3)
    direct = metrics.wallet_summaries(inc, 5, 0.5, 3)
    got = df.set_index("proxy_wallet").loc[direct.index]
    assert np.array_equal(got.sim_topk_jaccard_pre.to_numpy(), direct.topk_jaccard.to_numpy())
    assert (got.sim_n_identical_pre.astype(int).to_numpy() == direct.n_identical.to_numpy()).all()


def test_summary_has_required_sections(built):
    summary = built[3]
    for key in ("sensitivity", "convergence", "nulls", "monte_carlo", "redundancy", "calibration",
                "paired_pre_vs_all", "observed", "incidence"):
        assert key in summary
    lad = summary["nulls"]["all"]["ladder"]["mean_topk"]
    parts = lad["popularity_n1_minus_n0"] + lad["timing_n2_minus_n1"] + lad["residual_obs_minus_n2"]
    assert parts == pytest.approx(lad["excess_over_n0"], abs=1e-12)
    assert set(summary["sensitivity"]["all"]["k"]) == {"3", "5", "10"}


def test_write_load_and_publish(built, tmp_path, monkeypatch):
    wm, ref, df, summary, checks = built
    base = {"run_id": "trader_similarity_test", "status": "validated", "checks": checks}
    out = tmp_path / "trader_similarity_test"
    manifest = extract.write_run(out, df, summary, base, 30)
    again = extract.write_run(tmp_path / "again", df, summary, base, 30)
    assert manifest["content_sha256"] == again["content_sha256"]                     # VC8 for the frame
    json.loads((out / "similarity_summary.json").read_text())                        # standard JSON (no NaN)
    ds = sim_dataset.load_similarity("trader_similarity_test", root=tmp_path)
    assert len(ds.df) == len(df) and ds.registry.name.tolist() == registry.columns()

    class FakeS3:
        def __init__(self):
            self.objects = {}

        def list_objects_v2(self, Bucket, Prefix, MaxKeys):
            return {"KeyCount": sum(k.startswith(Prefix) for k in self.objects)}

        def put_object(self, Bucket, Key, Body, ServerSideEncryption, Metadata):
            assert ServerSideEncryption == "AES256"
            self.objects[Key] = Body.read()

        def head_object(self, Bucket, Key):
            return {"ContentLength": len(self.objects[Key])}

    fake = FakeS3()
    keys = s3.upload_run(out, client=fake, bucket="b")
    assert keys[-1].endswith("manifest.json") and keys[0].startswith("Features/similarity/trader_similarity_test/")
    with pytest.raises(s3.PublishError):
        s3.upload_run(out, client=fake, bucket="b")                                 # never overwrite
    (out / "registry.json").write_text("{}")
    with pytest.raises(sim_dataset.DatasetError):
        sim_dataset.load_similarity("trader_similarity_test", root=tmp_path)        # modified file refused


# ------------------------------------------------------------------ D-029 defaults, seeds, comparison

def test_d029_defaults_and_mixing_rules():
    assert params.NULLS["draws"] == 400 and params.NULLS["mixing_rule"] == "bonferroni"
    assert convergence.z_multiplier("two_se", 8) == 2.0
    assert convergence.z_multiplier("bonferroni", 8) == pytest.approx(2.734, abs=1e-3)
    # 3 SE-based statistics here (Bonferroni z = 2.39): a 2.2 combined-SE shift fails two_se, passes bonferroni
    rng = np.random.default_rng(0)
    base = [{"mean_topk": 0.4 + 0.01 * e, "identical_wallets": 10, "neighbour_pairs": 100, "perturbation": 0.6}
            for e in rng.standard_normal(50)]
    se = np.std([s["mean_topk"] for s in base], ddof=1) / np.sqrt(50)
    shifted = [dict(s, mean_topk=s["mean_topk"] + 2.2 * np.sqrt(2) * se) for s in base]
    assert not all(r["passed"] for r in convergence.compare(base, shifted, "two_se"))
    assert all(r["passed"] for r in convergence.compare(base, shifted, "bonferroni"))


def test_cache_key_depends_on_seed_and_inputs():
    k = simulate.cache_key("abc", SIM, 1)
    assert k == simulate.cache_key("abc", SIM, 1)
    assert k != simulate.cache_key("abc", SIM, 2) and k != simulate.cache_key("abd", SIM, 1)
    assert k != simulate.cache_key("abc", dict(SIM, k=3), 1)


def test_dataset_loader_skips_robustness_seeds(built, tmp_path):
    wm, ref, df, summary, checks = built
    for name, seed in (("trader_similarity_a", params.NULLS["seed"]), ("trader_similarity_b", 1)):
        extract.write_run(tmp_path / name, df, summary,
                          {"run_id": name, "status": "validated", "checks": [], "source": {"source": "local"},
                           "parameters": {"nulls": {"seed": seed}}}, 30)
    assert sim_dataset.list_runs(tmp_path) == ["trader_similarity_a"]
    assert sim_dataset.load_similarity("trader_similarity_b", root=tmp_path).run_id == "trader_similarity_b"


def test_compare_identity_and_robustness_modes(tmp_path, monkeypatch):
    from pipeline.similarity import compare

    wm = random_wm(8, n_wallets=150)
    ref = {"wallets": int(wm.proxy_wallet.nunique()), "wallet_games": len(wm), "games": int(wm.game_id.nunique()),
           "trades": int(wm.trades.sum()), "pregame_trades": int(wm.pre_trades.sum()), "sell_trades": 0,
           "notional_usd": "0"}
    runs = {}
    for name, seed in (("trader_similarity_s1", 11), ("trader_similarity_s1b", 11), ("trader_similarity_s2", 12)):
        cfg = {**params.NULLS, "draws": 20, "pilot_draws": 3, "seed": seed}
        df, summary, checks, _, _ = extract.build(wm, ref, params.SCOPE, SIM, cfg, 64, 1, None, None,
                                                  (None, None, None, None), pilot=True)
        mult = {w: summary["nulls"][w]["multipliers"] for w in params.WINDOWS}
        extract.write_run(tmp_path / name, df, summary,
                          {"run_id": name, "status": "validated", "incidence_content_sha256": "x",
                           "parameters": {"nulls": cfg, "multipliers": mult}}, 20)
        runs[name] = tmp_path / name
    monkeypatch.setattr(compare, "SIM_ROOT", tmp_path)
    assert compare.main([str(runs["trader_similarity_s1"]), str(runs["trader_similarity_s1b"])]) == 0   # identity
    a, b = compare.load(str(runs["trader_similarity_s1"])), compare.load(str(runs["trader_similarity_s2"]))
    out = {c["criterion"]: c for c in compare.robustness(a, b)}
    assert out["R1"]["passed"]                                  # observed columns do not depend on the seed
    assert {"R2", "R3", "R4", "R5", "R6", "R7", "R8"} <= {c["criterion"] for c in compare.robustness(a, b)}


def test_bonferroni_z_is_fixed_precision_and_platform_independent():
    """Regression for the Gold vs local summary mismatch (similarity.md 14.1): inv_cdf's last bit differs
    across platforms (2.7343687865331763 on macOS / Python 3.13, 2.734368786533176 on Linux / Python 3.10).
    The multiplier is rounded to 6 decimals, so every platform stores the same value."""
    assert convergence.z_multiplier("bonferroni", 8) == 2.734369
    for n in (1, 3, 5, 8, 9, 12):
        z = convergence.z_multiplier("bonferroni", n)
        assert z == round(z, convergence.Z_DECIMALS) and len(repr(z).split(".")[1]) <= convergence.Z_DECIMALS
    # both platform values observed on 2026-11-19 round to the same stored multiplier
    assert round(2.7343687865331763, 6) == round(2.734368786533176, 6) == 2.734369
