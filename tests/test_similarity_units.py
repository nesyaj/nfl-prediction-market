"""Phase C mathematical foundation (VC1, VC2, VC9; docs/analytics/similarity.md).

VC1: a hand-built fixture whose every metric was computed by hand (values in the comments).
VC2: an independent brute-force reference (exact fractions) on random data, and equality across
     block sizes. VC9: edge cases. Also the empirical percentile vs p-value definitions.
"""

import random
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")

from pipeline.similarity import empirical, incidence, metrics, provenance  # noqa: E402

# Hand fixture, window "all", markets m1..m6, min_degree 3 (F is excluded: 2 markets).
#   A {1,2,3}  B {1,2,3}  C {1,2,3,4}  D {3,4,5}  E {1,2,3,4,5,6}  G {4,5,6}  F {5,6}
# Pairwise (s, J):
#   A-B 3, 1      A-C 3, 3/4    A-D 1, 1/5    A-E 3, 1/2    A-G 0, 0
#   C-D 2, 2/5    C-E 4, 2/3    C-G 1, 1/6    D-E 3, 1/2    D-G 2, 1/2    E-G 3, 1/2
SETS = {"A": {"m1", "m2", "m3"}, "B": {"m1", "m2", "m3"}, "C": {"m1", "m2", "m3", "m4"},
        "D": {"m3", "m4", "m5"}, "E": {"m1", "m2", "m3", "m4", "m5", "m6"}, "G": {"m4", "m5", "m6"},
        "F": {"m5", "m6"}}
K, TAU, MIN_SHARED, MIN_DEGREE = 2, 0.5, 3, 3

# wallet: degree, n_share_any, coparticipants (s>=3), max J, top-2 mean J, n_neighbours, n_identical
EXPECTED = {
    "A": (3, 4, 3, Fraction(1), Fraction(7, 8), 3, 1),         # top2 = (1 + 3/4) / 2
    "B": (3, 4, 3, Fraction(1), Fraction(7, 8), 3, 1),
    "C": (4, 5, 3, Fraction(3, 4), Fraction(3, 4), 3, 0),      # neighbours A, B, E
    "D": (3, 5, 1, Fraction(1, 2), Fraction(1, 2), 1, 0),      # G has J = 1/2 but only 2 shared
    "E": (6, 5, 5, Fraction(2, 3), Fraction(7, 12), 5, 0),     # top2 = (2/3 + 1/2) / 2
    "G": (3, 3, 1, Fraction(1, 2), Fraction(1, 2), 1, 0),
}


def fixture():
    return incidence.from_sets(SETS, min_degree=MIN_DEGREE)


@pytest.mark.parametrize("block_rows", [1, 2, 4, 1024])
def test_hand_fixture_every_metric(block_rows):
    got = metrics.wallet_summaries(fixture(), K, TAU, MIN_SHARED, block_rows)
    assert list(got.index) == ["A", "B", "C", "D", "E", "G"]          # F below min_degree
    for w, (deg, share, copart, mx, topk, neigh, ident) in EXPECTED.items():
        row = got.loc[w]
        assert (row.degree, row.n_share_any, row.coparticipants, row.n_neighbours, row.n_identical) == \
            (deg, share, copart, neigh, ident), w
        assert row.max_jaccard == float(mx), w
        assert row.topk_jaccard == pytest.approx(float(topk), abs=1e-15), w


def test_hand_fixture_pair_counts():
    # 15 pairs among 6 cohort wallets; zero overlap: A-G, B-G; exactly 1 shared: A-D, B-D, C-G
    assert metrics.pair_counts(fixture(), (1, 2, 3), block_rows=2) == {1: 13, 2: 10, 3: 8}
    assert metrics.brute_force_pair_counts(SETS, MIN_DEGREE) == {1: 13, 2: 10, 3: 8}


def test_brute_force_reference_agrees_on_hand_fixture():
    ref = metrics.brute_force_summaries(SETS, K, TAU, MIN_SHARED, MIN_DEGREE)
    for w, (deg, share, copart, mx, topk, neigh, ident) in EXPECTED.items():
        assert tuple(ref.loc[w]) == (deg, share, copart, mx, topk, neigh, ident)


def test_three_shared_markets_is_not_identity():
    """similarity.md 2.1: A (3 markets) and E (6 markets) share all 3 of A's markets, J = 1/2.
    E counts as A's neighbour (J >= 0.5, 3 shared) but not as identical; only B is identical."""
    got = metrics.wallet_summaries(fixture(), K, TAU, MIN_SHARED)
    assert got.loc["A", "n_neighbours"] == 3 and got.loc["A", "n_identical"] == 1
    # bound: with d_i = 3, s = 3, tau = 0.5 a neighbour has at most 3 / 0.5 - 3 + 3 = 6 markets
    seven = dict(SETS, H={"m1", "m2", "m3", "m4", "m5", "m6", "m7"})
    got7 = metrics.wallet_summaries(incidence.from_sets(seven, min_degree=3), K, TAU, MIN_SHARED)
    assert got7.loc["A", "n_neighbours"] == 3                       # H (J = 3/7) does not qualify


def random_sets(seed, n_wallets=300, n_markets=30):
    rng = random.Random(seed)
    markets = [f"g{i:02d}" for i in range(n_markets)]
    weights = [rng.random() ** 2 + 0.05 for _ in markets]           # uneven popularity
    sets = {}
    for i in range(n_wallets):
        d = min(n_markets, max(1, int(rng.paretovariate(1.3))))     # heavy-tailed degree
        chosen = set()
        while len(chosen) < d:
            chosen.add(rng.choices(markets, weights)[0])
        sets[f"w{i:04d}"] = chosen
    for i in range(10):                                              # planted identical sets
        sets[f"twin{i}"] = set(sets[f"w{i:04d}"])
    return sets


@pytest.mark.parametrize("seed,k,tau,min_shared,min_degree",
                         [(1, 5, 0.5, 3, 3), (2, 3, 0.4, 2, 2), (3, 10, 0.25, 1, 1), (4, 5, 0.6, 3, 3)])
def test_block_implementation_matches_brute_force(seed, k, tau, min_shared, min_degree):
    sets = random_sets(seed)
    ref = metrics.brute_force_summaries(sets, k, tau, min_shared, min_degree)
    inc = incidence.from_sets(sets, min_degree=min_degree)
    runs = [metrics.wallet_summaries(inc, k, tau, min_shared, b) for b in (7, 64, 100_000)]
    for other in runs[1:]:                                           # bit-identical across block sizes
        pd.testing.assert_frame_equal(runs[0], other, check_exact=True)
    got = runs[0]
    assert list(got.index) == list(ref.index)
    for c in ("degree", "n_share_any", "coparticipants", "n_neighbours", "n_identical"):
        assert (got[c].to_numpy() == ref[c].astype("int64").to_numpy()).all(), c
    assert (got.max_jaccard.to_numpy() == np.array([float(x) for x in ref.max_jaccard])).all()
    assert np.allclose(got.topk_jaccard, [float(x) for x in ref.topk_jaccard], rtol=0, atol=1e-12)
    assert metrics.pair_counts(inc, (1, 2, 3), 64) == metrics.brute_force_pair_counts(sets, min_degree)


def test_window_filtering_and_market_sizes():
    wm = pd.DataFrame([
        ("x", "g1", 1, 3, 2), ("x", "g2", 1, 1, 1), ("x", "g3", 2, 4, 0),     # pre: 2 markets; all: 3
        ("y", "g1", 1, 1, 1), ("y", "g2", 1, 2, 2), ("y", "g3", 2, 1, 1),     # pre and all: 3
        ("z", "g3", 2, 5, 0),                                                 # post-kickoff only
    ], columns=["proxy_wallet", "game_id", "week", "trades", "pre_trades"])
    assert incidence.degrees(wm, "all").to_dict() == {"x": 3, "y": 3, "z": 1}
    assert incidence.degrees(wm, "pre").to_dict() == {"x": 2, "y": 3, "z": 0}
    assert list(incidence.build_incidence(wm, "all", 3).wallets) == ["x", "y"]
    pre = incidence.build_incidence(wm, "pre", 3)
    assert list(pre.wallets) == ["y"] and list(pre.markets) == ["g1", "g2", "g3"]
    assert list(pre.weeks) == [1, 1, 2]
    assert incidence.market_sizes(wm, "all").to_dict() == {"g1": 2, "g2": 2, "g3": 3}
    assert incidence.market_sizes(wm, "pre").to_dict() == {"g1": 2, "g2": 2, "g3": 1}
    with pytest.raises(ValueError):
        incidence.window_rows(wm, "post")


def test_incidence_is_deterministic_under_row_order():
    rng = random.Random(9)
    sets = random_sets(5, n_wallets=80)
    wm = pd.DataFrame([(w, m, int(m[1:]) % 3 + 1, 1, 1) for w, s in sets.items() for m in s],
                      columns=["proxy_wallet", "game_id", "week", "trades", "pre_trades"])
    wm["week"] = wm.game_id.map(lambda g: int(g[1:]) % 3 + 1)
    shuffled = wm.sample(frac=1.0, random_state=rng.randrange(10**6)).reset_index(drop=True)
    a, b = incidence.build_incidence(wm, "all", 3), incidence.build_incidence(shuffled, "all", 3)
    assert (a.wallets == b.wallets).all() and (a.X != b.X).nnz == 0
    assert incidence.content_sha256(wm) == incidence.content_sha256(shuffled)
    changed = wm.copy()
    changed.loc[0, "pre_trades"] = 0
    assert incidence.content_sha256(changed) != incidence.content_sha256(wm)


# ------------------------------------------------------------------ edge cases (VC9)

def test_cohort_not_larger_than_k_is_an_error():
    small = incidence.from_sets({"a": {"1", "2", "3"}, "b": {"1", "2", "3"}}, min_degree=3)
    with pytest.raises(ValueError, match="more than k"):
        metrics.wallet_summaries(small, 2, 0.5, 3)
    with pytest.raises(ValueError, match="more than k"):
        metrics.brute_force_summaries({"a": {"1", "2", "3"}, "b": {"1", "2", "3"}}, 2, 0.5, 3, 3)


def test_invalid_parameters():
    with pytest.raises(ValueError):
        metrics.wallet_summaries(incidence.from_sets(SETS, min_degree=0), K, TAU, MIN_SHARED)
    with pytest.raises(ValueError):
        metrics.wallet_summaries(fixture(), 0, TAU, MIN_SHARED)
    with pytest.raises(ValueError):
        metrics.wallet_summaries(fixture(), K, TAU, MIN_SHARED, block_rows=0)


def test_empty_window_gives_empty_cohort():
    wm = pd.DataFrame([("x", "g1", 1, 2, 0), ("x", "g2", 1, 1, 0), ("x", "g3", 1, 1, 0)],
                      columns=["proxy_wallet", "game_id", "week", "trades", "pre_trades"])
    pre = incidence.build_incidence(wm, "pre", 3)
    assert pre.n == 0 and pre.nnz == 0 and pre.X.shape == (0, 3)
    assert metrics.pair_counts(pre) == {1: 0, 2: 0, 3: 0}
    with pytest.raises(ValueError):
        metrics.wallet_summaries(pre, 5, 0.5, 3)


def test_duplicate_rows_are_rejected():
    wm = pd.DataFrame([("x", "g1", 1, 1, 1), ("x", "g1", 1, 2, 2)],
                      columns=["proxy_wallet", "game_id", "week", "trades", "pre_trades"])
    with pytest.raises(ValueError, match="not unique"):
        incidence.build_incidence(wm, "all", 1)


def test_wallet_sharing_nothing_has_zero_similarity():
    sets = dict(SETS, Z={"m7", "m8", "m9"})
    got = metrics.wallet_summaries(incidence.from_sets(sets, min_degree=3), K, TAU, MIN_SHARED)
    assert tuple(got.loc["Z", ["n_share_any", "coparticipants", "n_neighbours", "n_identical"]]) == (0, 0, 0, 0)
    assert got.loc["Z", "max_jaccard"] == 0.0 and got.loc["Z", "topk_jaccard"] == 0.0


def test_fewer_than_k_sharing_wallets_pads_with_zeros():
    # G shares markets with C, D, E only; with k = 5 the mean includes two zeros
    got = metrics.wallet_summaries(fixture(), 5, TAU, MIN_SHARED)
    assert got.loc["G", "topk_jaccard"] == pytest.approx((1 / 2 + 1 / 2 + 1 / 6) / 5, abs=1e-15)


def test_tau_comparison_matches_exact_fractions():
    # J = 2/5 must count at tau = 0.4 (float 2/5 equals the literal 0.4)
    sets = {"a": {"1", "2", "3"}, "b": {"2", "3", "4", "5"}, "c": {"7", "8", "9"}, "d": {"7", "8", "9"}}
    got = metrics.wallet_summaries(incidence.from_sets(sets, min_degree=3), 1, 0.4, 2)
    assert got.loc["a", "n_neighbours"] == 1 and got.loc["a", "max_jaccard"] == 0.4


# ------------------------------------------------------------------ empirical quantities (similarity.md 4.1)

def test_percentile_and_p_value_are_different_quantities():
    null = np.array([[0.1], [0.2], [0.3], [0.3]])
    obs = np.array([0.3])
    assert empirical.midrank_percentile(obs, null)[0] == pytest.approx(0.75)    # (2 + 0.5 * 2) / 4
    assert empirical.upper_tail_p(obs, null)[0] == pytest.approx(0.6)           # (1 + 2) / 5
    assert 1 - empirical.midrank_percentile(obs, null)[0] != pytest.approx(empirical.upper_tail_p(obs, null)[0])


def test_empirical_extremes_and_lift():
    null = np.tile(np.array([[0.2], [0.4]]), (1, 3)) * np.array([1.0, 1.0, 0.0])   # third column all zero
    obs = np.array([0.5, 0.1, 0.0])
    pct = empirical.midrank_percentile(obs, null)
    p = empirical.upper_tail_p(obs, null)
    assert list(pct) == [1.0, 0.0, 0.5]
    assert list(p) == pytest.approx([1 / 3, 1.0, 1.0])               # never 0; ties count against
    lift = empirical.lift(obs, null.mean(axis=0))
    assert lift[0] == pytest.approx(0.5 / 0.3) and np.isnan(lift[2])
    assert empirical.mc_standard_error(np.array([[1.0], [3.0]]))[0] == pytest.approx(np.sqrt(2) / np.sqrt(2))
    with pytest.raises(ValueError):
        empirical.upper_tail_p(np.array([0.1, 0.2]), np.zeros((3, 3)))


def test_multiple_testing_resolution():
    assert empirical.min_attainable_p(200) == pytest.approx(1 / 201)
    # 1 / (R + 1) <= 0.05 / 7367 needs R >= 147,339 draws, so R = 200 cannot support per-wallet flags
    assert empirical.draws_needed_for_bh(7367, 0.05) == 147_339
    assert empirical.p_value_mc_se(0.05, 200) == pytest.approx(0.0154, abs=1e-4)


def test_dirty_tree_classification():
    porcelain = "\n".join([" M docs/decisions.md", "?? docs/reviews/note.md", "?? pipeline/similarity/new.py",
                           "A  sql/x.sql", "?? tests/test_new.py", "?? notebooks/scratch.ipynb"])
    assert provenance.classify_status(porcelain) == ["docs/decisions.md", "pipeline/similarity/new.py",
                                                     "sql/x.sql", "tests/test_new.py"]
    assert provenance.classify_status("?? docs/handoff.md\n") == []
