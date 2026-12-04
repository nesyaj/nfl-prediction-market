"""Calculations behind the dashboard Network page (dashboard/lib/network_metrics.py).

Synthetic checks run everywhere. The last test reproduces the preliminary research findings from the local
validated graph extract and skips when that extract is absent (it is gitignored)."""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))
from lib import network_metrics as nm  # noqa: E402

GAMES = pd.DataFrame({
    "game_id": ["g1", "g2", "g3", "g4"], "week": [1, 1, 2, 2],
    "home": ["A", "C", "A", "B"], "away": ["B", "D", "C", "D"],
})


def _tg(rows):
    tg = pd.DataFrame(rows, columns=["wallet", "game_id", "trades", "usd"])
    return nm.with_teams(tg, GAMES)


def test_explode_matches_activity_rows():
    act = pd.DataFrame({"wallet": ["w1", "w2"], "rows": [[["g1", 2, 5.0], ["g3", 1, 1.0]], []]})
    tg = nm.explode(act)
    assert tg.to_dict("records") == [{"wallet": "w1", "game_id": "g1", "trades": 2, "usd": 5.0},
                                     {"wallet": "w1", "game_id": "g3", "trades": 1, "usd": 1.0}]


def test_concentration_top_share_and_rank_by_games():
    act = pd.DataFrame({"wallet": list("abcd"), "games": [1, 5, 2, 1], "trades": [50, 10, 30, 10],
                        "usd": [1.0, 1.0, 1.0, 97.0]})
    c = nm.concentration(act, fracs=(0.25,)).iloc[0]
    assert c["traders"] == 1
    assert c["trades_by_trades"] == pytest.approx(0.5)   # a
    assert c["usd_by_usd"] == pytest.approx(0.97)        # d
    assert c["trades_by_games"] == pytest.approx(0.1)    # b has most games


def test_specialists_single_team_and_focus():
    tg = _tg([("w1", "g1", 1, 1.0), ("w1", "g3", 1, 1.0), ("w1", "g2", 1, 1.0),   # A twice of 3
              ("w2", "g1", 1, 1.0), ("w2", "g3", 1, 1.0), ("w2", "g4", 1, 1.0)])  # A 2, B 2, C 1, D 1
    s = nm.specialists(tg, min_games=3, focus=0.6).set_index("wallet")
    assert s.at["w1", "team"] == "A" and s.at["w1", "team_games"] == 2
    assert bool(s.at["w1", "focused"]) and not bool(s.at["w1", "single_team"])
    s2 = nm.specialists(_tg([("w3", "g1", 1, 1.0), ("w3", "g3", 1, 1.0)]), min_games=2)
    assert bool(s2.iloc[0]["single_team"]) and s2.iloc[0]["team"] == "A"


def test_team_pairs_leave_out_head_to_head_games():
    # w1 traded only the A vs B game: it must not link A and B.
    # w2 traded A vs C and B vs D: it links A and B through different games.
    tg = _tg([("w1", "g1", 1, 1.0), ("w2", "g3", 1, 1.0), ("w2", "g4", 1, 1.0)])
    p = nm.team_pairs(tg, min_games=1).set_index(["a", "b"])
    assert p.at[("A", "B"), "shared"] == 1
    assert p.at[("A", "B"), "n_a"] == 1 and p.at[("A", "B"), "n_b"] == 1
    assert p.at[("A", "B"), "h2h_games"] == 1
    assert p.at[("C", "D"), "shared"] == 1   # w2 again, no head-to-head between C and D


def test_expected_overlap_calibrates_to_team_reach():
    rng = np.random.default_rng(0)
    gids = GAMES["game_id"].tolist()
    rows = [(f"w{i}", g, 1, 1.0) for i in range(300) for g in rng.choice(gids, rng.integers(1, 4), replace=False)]
    tg = _tg(rows)
    p = nm.team_pairs(tg, min_games=1)
    assert (p["expected"] > 0).all()
    # random game choice: observed overlap should sit near what activity and popularity predict
    assert p["vs_expected"].between(0.75, 1.25).all()


def test_pair_overlap_is_jaccard():
    tg = pd.DataFrame({"wallet": ["a", "a", "a", "b", "b"], "game_id": ["g1", "g2", "g3", "g2", "g3"]})
    p = nm.pair_overlap(tg).iloc[0]
    assert (p["shared"], p["d_a"], p["d_b"]) == (2, 3, 2)
    assert p["jaccard"] == pytest.approx(2 / 3)


def test_top_links_keeps_each_nodes_strongest():
    pairs = pd.DataFrame({"a": ["x", "x", "y"], "b": ["y", "z", "z"], "s": [0.9, 0.1, 0.5]})
    kept = nm.top_links(pairs, "s", 1)
    assert set(map(tuple, kept[["a", "b"]].values)) == {("x", "y"), ("y", "z")}


def test_weekly_presence_and_trends():
    tg = _tg([("w1", "g1", 1, 1.0), ("w1", "g2", 1, 1.0), ("w2", "g4", 1, 1.0)])
    pres = nm.weekly_presence(tg, ["w1", "w2"])
    assert pres.loc["w1"].tolist() == [2, 0] and pres.loc["w2"].tolist() == [0, 1]
    weekly = pd.DataFrame({"week": [1, 2], "games": [2, 2], "traders": [1, 2], "trades": [10, 4], "usd": [1, 1]})
    act = pd.DataFrame({"wallet": ["w1", "w2"], "first_week": [1, 2]})
    w = nm.weekly_trends(weekly, act)
    assert w["new_traders"].tolist() == [1, 1] and w["returning_traders"].tolist() == [0, 1]
    assert w["trades_per_game"].tolist() == [5, 2]


def test_layout_is_deterministic_and_bounded():
    edges = [(0, 1, 1.0), (1, 2, 2.0), (2, 0, 0.5)]
    a = nm.spring_layout(5, edges)
    b = nm.spring_layout(5, edges)
    assert np.allclose(a, b)
    assert np.abs(a).max() <= 1 + 1e-9
    ring = nm.circle(4)
    fixed = nm.spring_layout(6, [(4, 0, 1.0), (5, 1, 1.0)], init=np.vstack([ring, np.zeros((2, 2))]),
                             fixed=[0, 1, 2, 3])
    assert np.allclose(fixed[:4] / np.linalg.norm(fixed[0]), ring)  # pinned games keep their ring


EXTRACTS = sorted((ROOT / "data" / "local" / "graph").glob("graph_extract_*/manifest.json"))


def _read(d, name):
    with gzip.open(d / f"{name}.jsonl.gz", "rt") as f:
        return pd.DataFrame([json.loads(line) for line in f])


@pytest.mark.skipif(not EXTRACTS, reason="no local validated graph extract (data/local/graph is gitignored)")
def test_preliminary_findings_reproduce_from_extract():
    """Pregame window, weeks 1 to 9: the four findings quoted for the Network page."""
    d = EXTRACTS[-1].parent
    if json.loads(EXTRACTS[-1].read_text()).get("week_range") != [1, 9]:
        pytest.skip("extract is not the weeks 1-9 load")
    tr = _read(d, "traded")
    g = _read(d, "games").rename(columns={"home_team_code": "home", "away_team_code": "away"})
    pre = tr[tr["pre_trades"] > 0]
    pre = pd.DataFrame({"wallet": pre["proxy_wallet"], "game_id": pre["game_id"], "trades": pre["pre_trades"],
                        "usd": pre["pre_notional_usd"].astype(float)})
    act = pre.groupby("wallet").agg(games=("game_id", "size"), trades=("trades", "sum"), usd=("usd", "sum"))
    act = act.reset_index()
    tgt = nm.with_teams(pre, g)

    single = nm.specialists(tgt, 3)
    single = single[single["single_team"]].iloc[0]
    assert (single["team"], single["team_games"]) == ("DAL", 9)

    conc = nm.concentration(act).iloc[0]
    assert conc["trades_by_games"] == pytest.approx(0.385, abs=0.0005)   # preliminary: ranked by games
    assert conc["trades_by_trades"] == pytest.approx(0.457, abs=0.0005)  # ranked by trades

    top = act.sort_values(["games", "trades"], ascending=False).head(100)["wallet"]
    pairs = nm.pair_overlap(tgt[tgt["wallet"].isin(top)])
    assert pairs["shared"].max() == 117 and g["game_id"].nunique() == 136

    per_week = tgt.groupby("week")["trades"].sum() / g.groupby("week").size()
    assert per_week.iloc[-1] / per_week.iloc[0] - 1 == pytest.approx(-0.50, abs=0.01)
