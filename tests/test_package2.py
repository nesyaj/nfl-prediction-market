"""Package 2 tests: week-step extract option, Phase D checks, analysis config, preprocessing, PCA, notebooks.

Offline and fast. The DuckDB test reuses the Phase B hand-built gold fixture and skips without duckdb/sqlglot.
"""

import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from pipeline.features import analysis_config, derive, params, pca, phase_d, preprocess, queries, registry

REPO = Path(__file__).resolve().parents[1]
NOTEBOOKS = [REPO / "notebooks" / "trader_intelligence" / n for n in ("00_eda.ipynb", "01_pca.ipynb")]


# ------------------------------------------------------------------ week_step (Q3 extension)

def test_default_compose_is_unchanged_q0_text():
    for name in queries.QUERIES:
        assert queries.compose(name) == queries.read_sql(queries.SCOPE_FILE).rstrip() + "\n" + queries.read_sql(queries.QUERIES[name])
        assert "MOD(" not in queries.compose(name)


def test_week_step_adds_one_filter_line():
    sql = queries.compose("wallet_activity", 2)
    assert sql.count(queries.WEEK_STEP_LINE) == 1
    assert sql.index(queries.WEEK_RANGE_LINE) < sql.index(queries.WEEK_STEP_LINE)
    assert "week_step" in queries.required_params(sql)
    for bad in (0, -1, 1.5):
        with pytest.raises(ValueError):
            queries.scope_sql(bad)


def test_similarity_q0_composition_untouched():
    from pipeline.similarity import sources as sim_sources

    assert "MOD(" not in sim_sources.compose_wallet_market()
    assert set(queries.required_params(sim_sources.compose_wallet_market())) <= {"season", "game_type", "week_min", "week_max"}


def test_default_scope_has_no_week_step_key():
    assert "week_step" not in params.SCOPE          # default manifests (and Phase C scope comparisons) unchanged


def _ww(rows):
    return pd.DataFrame(rows, columns=["proxy_wallet", "week", "trades", "games", "notional_usd"])


def test_retention_with_step_counts_scope_weeks():
    ww = _ww([("w", 1, 1, 1, 10.0), ("w", 3, 1, 1, 10.0), ("w", 5, 1, 1, 10.0), ("w", 9, 1, 1, 10.0)])
    markets = pd.DataFrame({"week": [1, 3, 5, 7, 9]})
    f = derive.retention_block(ww, markets, pd.Index(["w"]), 1, 9, week_step=2).loc["w"]
    assert f.eligible_weeks == 5                    # weeks 1, 3, 5, 7, 9
    assert f.longest_streak_weeks == 3              # 1, 3, 5 are consecutive odd weeks
    assert f.return_rate == pytest.approx(2 / 3)    # 1 -> 3 and 3 -> 5 return; 5 -> 7 does not; 9 is week_max
    assert f.mean_gap_weeks == pytest.approx(np.mean([1, 1, 2]))
    assert f.weeks_since_last == 0 and f.is_censored == 1
    assert f.active_week_ratio == pytest.approx(4 / 5)


def test_retention_step_one_matches_phase_b():
    ww = _ww([("w", 1, 2, 1, 5.0), ("w", 2, 1, 1, 7.0), ("w", 4, 3, 2, 1.0), ("v", 3, 1, 1, 2.0)])
    markets = pd.DataFrame({"week": [1, 2, 3, 4, 5]})
    idx = pd.Index(["v", "w"])
    a = derive.retention_block(ww, markets, idx, 1, 5)
    b = derive.retention_block(ww, markets, idx, 1, 5, week_step=1)
    pd.testing.assert_frame_equal(a, b)
    assert a.loc["w", "longest_streak_weeks"] == 2 and a.loc["w", "return_rate"] == pytest.approx(1 / 3)


def test_week_step_end_to_end_on_fixture():
    pytest.importorskip("duckdb")
    pytest.importorskip("sqlglot")
    from pipeline.features import sources, validate
    from tests.test_features_pipeline import fixture_tables

    # Fixture games are in weeks 1 and 2. Weeks 0..2 step 2 keeps only week 2, like BETWEEN 2 AND 2.
    stepped = {"season": 2026, "game_type": "REG", "week_min": 0, "week_max": 2, "week_step": 2}
    plain = {"season": 2026, "game_type": "REG", "week_min": 2, "week_max": 2}
    out = {}
    for name, scope in (("stepped", stepped), ("plain", plain)):
        con = sources.load_duckdb(fixture_tables())
        try:
            frames = sources.run_duckdb(con, params.sql_params(scope))
        finally:
            con.close()
        df = derive.derive_features(frames, scope)
        checks = validate.validate(df, frames["reference_totals"].iloc[0].to_dict(), scope,
                                   params.COHORT, params.COHORT_SENSITIVITY)
        assert all(c["passed"] for c in checks), [c for c in checks if not c["passed"]]
        out[name] = df.set_index("proxy_wallet")
    assert sorted(out["stepped"].index) == ["w1", "w3"]          # only wallets that traded G2 (week 2)
    calendar = {"eligible_weeks", "active_week_ratio", "return_rate", "weeks_since_last", "is_censored",
                "activity_trend", "mean_gap_weeks", "longest_streak_weeks"}
    cols = [c for c in out["plain"].columns if c not in calendar]
    pd.testing.assert_frame_equal(out["stepped"][cols], out["plain"][cols])


# ------------------------------------------------------------------ Phase D checks

def test_spearman_pairwise_complete_and_ties():
    x = pd.Series([1, 2, 3, 4, np.nan, 6])
    y = pd.Series([10, 20, 30, 40, 50, np.nan])
    rho, n = phase_d.spearman(x, y)
    assert n == 4 and rho == pytest.approx(1.0)
    assert phase_d.spearman([1, 2, 3, 4], [4, 3, 2, 1])[0] == pytest.approx(-1.0)
    assert np.isnan(phase_d.spearman([1, 1, 1, 1], [1, 2, 3, 4])[0])


def _cohort(n=200, seed=0):
    rng = np.random.default_rng(seed)
    n_games = rng.integers(3, 60, n)
    df = pd.DataFrame({"proxy_wallet": [f"w{i}" for i in range(n)], "n_games": n_games,
                       "n_trades": n_games * rng.integers(2, 6, n), "total_notional_usd": rng.lognormal(5, 2, n)})
    for c in phase_d.candidate_inputs():
        if c not in df:
            df[c] = rng.random(n)
    df["max_game_share"] = 1 / df.n_games + 0.01 * rng.random(n)      # mechanical 1/n link: should be flagged
    df["pregame_notional_share"] = df.pregame_trade_share + 1e-6 * rng.random(n)   # near duplicate
    return df


def test_scale_leakage_flags_move_and_report():
    sl = phase_d.scale_leakage(_cohort(), phase_d.ab_inputs(), 0.5, 0.7).set_index("feature")
    assert sl.loc["max_game_share", "flag"] == "propose move to A"
    assert sl.loc["max_game_share", "max_with"] == "n_games"
    assert sl.loc["burst_share", "flag"] == ""
    assert set(sl.index) == set(phase_d.ab_inputs())


def test_redundancy_pairs_threshold():
    df = _cohort()
    cols = ["pregame_trade_share", "pregame_notional_share", "burst_share"]
    mat, counts = phase_d.spearman_matrix(df, cols)
    pairs = phase_d.redundancy_pairs(mat, counts, 0.9)
    assert len(pairs) == 1 and set(pairs.iloc[0][["feature_1", "feature_2"]]) == set(cols[:2])
    assert mat.loc["burst_share", "burst_share"] == 1 and (mat == mat.T).all().all()


def test_stability_population_and_identical_parts():
    full = _cohort(50)
    part = full.copy()
    part_b = full.iloc[:30].copy()
    keys = phase_d.split_population(full.iloc[:40], part, part_b)
    assert len(keys) == 30
    table, deltas = phase_d.stability(full, part, part.copy(), ["burst_share", "has_pre"])
    t = table.set_index("feature")
    assert t.loc["burst_share", "rho"] == pytest.approx(1.0) and t.loc["burst_share", "median_delta"] == 0
    assert (deltas.burst_share == 0).all()


def test_drift_table_gap():
    el = pd.DataFrame({"feature": ["a"], "set": ["AB"], "unit": ["share"], "n_both_defined": [10], "rho": [0.2],
                       "median_delta": [0.0]})
    oe = pd.DataFrame({"feature": ["a"], "n_both_defined": [10], "rho": [0.7]})
    assert phase_d.drift_table(el, oe).gap_oe_minus_el.iloc[0] == pytest.approx(0.5)


# ------------------------------------------------------------------ analysis config

def test_repo_config_inputs_are_valid_and_exclude_non_inputs():
    cfg = analysis_config.load_config(analysis_config.DEFAULT_CONFIG)
    a, b = cfg.experiment_inputs("A"), cfg.experiment_inputs("B")
    assert set(b) <= set(a)
    assert all(registry.BY_NAME[c].set == "AB" for c in b)
    assert all(registry.BY_NAME[c].set in ("A", "AB") for c in a)
    assert set(a) - set(b) <= set(registry.by_set("A")) | {"max_game_share", "max_trade_share"}
    th = cfg.thresholds
    assert (th["redundancy"], th["scale_report"], th["scale_propose_move"]) == (0.9, 0.5, 0.7)


def _write_cfg(tmp_path, **changes):
    raw = yaml.safe_load(analysis_config.DEFAULT_CONFIG.read_text())
    raw.update(changes)
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(raw))
    return analysis_config.load_config(p)


@pytest.mark.parametrize("bad", ["close_drift_prob", "first_week", "sim_topk_jaccard_all", "n_trades"])
def test_config_rejects_disallowed_inputs(tmp_path, bad):
    raw = yaml.safe_load(analysis_config.DEFAULT_CONFIG.read_text())
    raw["experiments"]["B"] = raw["experiments"]["B"] + [bad]
    cfg = _write_cfg(tmp_path, experiments=raw["experiments"])
    with pytest.raises(analysis_config.ConfigError):
        cfg.experiment_inputs("B")


def _fake_run(root, run_id, source, scope):
    d = root / run_id
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"run_id": run_id, "status": "validated",
                                                 "source": {"source": source},
                                                 "parameters": {"scope": scope}}))


def test_auto_run_resolution_matches_scope_and_source(tmp_path):
    base = {"season": 2026, "game_type": "REG"}
    _fake_run(tmp_path, "trader_features_1_full", "gold", {**base, "week_min": 1, "week_max": 9})
    _fake_run(tmp_path, "trader_features_2_early_local", "local", {**base, "week_min": 1, "week_max": 5})
    _fake_run(tmp_path, "trader_features_3_early_gold", "gold", {**base, "week_min": 1, "week_max": 5})
    _fake_run(tmp_path, "trader_features_4_odd_gold", "gold", {**base, "week_min": 1, "week_max": 9, "week_step": 2})
    cfg = _write_cfg(tmp_path, feature_root=str(tmp_path),
                     runs={"full": "trader_features_1_full", "early": "auto", "late": "auto", "odd": "auto", "even": "auto"})
    assert cfg.run_id("early") == "trader_features_3_early_gold"
    assert cfg.run_id("odd") == "trader_features_4_odd_gold"
    assert cfg.run_id("late") is None and cfg.run_id("even") is None


# ------------------------------------------------------------------ preprocessing

SETTINGS = yaml.safe_load(analysis_config.DEFAULT_CONFIG.read_text())["preprocessing"]


def test_transforms():
    s = pd.Series([0.0, 1.0, np.nan], name="x")
    assert preprocess.apply_transform(s, "log1p").iloc[1] == pytest.approx(np.log(2))
    lg = preprocess.apply_transform(pd.Series([0.0, 0.5, 1.0], name="x"), "logit", 0.01)
    assert lg.iloc[1] == 0 and lg.iloc[0] == pytest.approx(np.log(0.01 / 0.99))
    with pytest.raises(preprocess.PreprocessError):
        preprocess.apply_transform(pd.Series([-1.0], name="x"), "log1p")
    assert preprocess.transform_for("n_trades", SETTINGS) == "log1p"
    assert preprocess.transform_for("burst_share", SETTINGS) == "none"
    assert preprocess.transform_for("trade_size_cv", SETTINGS) == "log1p"


def test_scale_fitted_on_defined_values_and_fill_at_centre():
    defined = np.linspace(0, 1, 101)
    frame = pd.DataFrame({"proxy_wallet": [f"w{i}" for i in range(201)],
                          "burst_share": np.concatenate([defined, [np.nan] * 100])})
    p = preprocess.preprocess(frame, ["burst_share"], {**SETTINGS, "quantile_range": [25, 75]})
    row = p.params.iloc[0]
    assert row.center == pytest.approx(0.5) and row.scale == pytest.approx(0.5)   # not shrunk by the 100 NULLs
    assert (p.X.burst_share.iloc[101:] == 0).all()                                  # filled at the centre
    assert p.X.burst_share.iloc[0] == pytest.approx(-1.0)
    assert not p.X.isna().any().any() and list(p.X.index[:2]) == ["w0", "w1"]


def test_quantile_range_and_fallbacks():
    zero_inflated = pd.DataFrame({"proxy_wallet": list("abcdefghij"),
                                  "burst_share": [0.0] * 8 + [0.5, 1.0],
                                  "has_sell": [0, 0, 0, 0, 0, 0, 0, 0, 0, 1]})
    p = preprocess.preprocess(zero_inflated, ["burst_share", "has_sell"], {**SETTINGS, "quantile_range": [25, 75]})
    assert set(p.params.scale_kind) == {"std (quantile range = 0)"}
    const = pd.DataFrame({"proxy_wallet": list("abc"), "burst_share": [0.2, 0.2, 0.2]})
    with pytest.raises(preprocess.PreprocessError):
        preprocess.preprocess(const, ["burst_share"], SETTINGS)
    with pytest.raises(preprocess.PreprocessError):
        preprocess.preprocess(zero_inflated, ["burst_share"], {**SETTINGS, "quantile_range": [75, 25]})


def test_preprocess_is_deterministic():
    df = _cohort(300, seed=3)
    cols = ["n_trades", "burst_share", "trades_per_game"]
    a, b = preprocess.preprocess(df, cols, SETTINGS), preprocess.preprocess(df.sample(frac=1, random_state=1), cols, SETTINGS)
    pd.testing.assert_frame_equal(a.X.sort_index(), b.X.sort_index())
    pd.testing.assert_frame_equal(a.params, b.params)


# ------------------------------------------------------------------ PCA

def test_pca_properties():
    rng = np.random.default_rng(0)
    base = rng.normal(size=(500, 2))
    X = pd.DataFrame(np.column_stack([base[:, 0], base[:, 0] * 2 + 0.01 * rng.normal(size=500),
                                      base[:, 1], rng.normal(size=500)]), columns=list("abcd"))
    r = pca.fit_pca(X)
    assert r.explained.ratio.sum() == pytest.approx(1.0)
    assert r.explained.ratio.is_monotonic_decreasing
    assert r.explained.variance.sum() == pytest.approx(X.var().sum())
    L = r.loadings.to_numpy()
    assert np.allclose(L.T @ L, np.eye(4), atol=1e-10)
    assert np.allclose(r.scores.to_numpy(), (X - X.mean()).to_numpy() @ L)
    for pc in r.loadings:                             # sign convention
        assert r.loadings[pc].loc[r.loadings[pc].abs().idxmax()] > 0
    assert set(r.loadings.PC1.abs().nlargest(2).index) == {"a", "b"}
    assert pca.components_for(r.explained, 0.0001) == 1
    m = pca.match_components(r.loadings, -r.loadings, 3)
    assert (m.abs_cosine == 1).all() and list(m.best_match) == ["PC1", "PC2", "PC3"]
    with pytest.raises(ValueError):
        pca.fit_pca(X.assign(a=np.nan))


# ------------------------------------------------------------------ notebooks

@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.name)
def test_notebook_structure(path):
    nb = json.loads(path.read_text())
    code = [("".join(c["source"])) for c in nb["cells"] if c["cell_type"] == "code"]
    assert code and sum(c["cell_type"] == "markdown" for c in nb["cells"]) >= len(code) // 2
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            assert c.get("outputs") == [] and c.get("execution_count") is None, "commit notebooks without outputs"
    source = "\n".join(code)
    ast.parse(source)
    for forbidden in ("pymysql", "sqlalchemy", "neo4j", "rds_load", "similarity", "read_parquet", "KMeans", "hdbscan"):
        assert forbidden not in source, forbidden
    assert "load_config()" in source and "load_run(\"full\")" in source
    assert "write_manifest(" in source
    assert chr(0x2014) not in path.read_text()                       # no em dashes
