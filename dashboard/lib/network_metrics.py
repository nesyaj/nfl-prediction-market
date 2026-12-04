"""
Calculations for the Network analysis page (pure pandas / numpy, no Streamlit or Neo4j, so tests can run them).

Inputs come from lib/graph.py:
  activity  one row per trader in the window: wallet, games, trades, usd, first_week, weeks_active, rows
            (rows = [[game_id, trades, usd], ...], filled only for traders with enough games)
  games     one row per game: game_id, week, home, away
  tg        "trader-game" rows: wallet, game_id, trades, usd (explode(activity) or an explorer query)

Every result describes participation (who traded which games). None of it measures profit, skill, or intent.
"""
import numpy as np
import pandas as pd

from lib import metrics


# --------------------------------------------------------------------------- basic reshaping
def explode(activity: pd.DataFrame) -> pd.DataFrame:
    """activity.rows lists to one row per trader per game."""
    a = activity[activity["rows"].map(len) > 0]
    if a.empty:
        return pd.DataFrame(columns=["wallet", "game_id", "trades", "usd"])
    e = a[["wallet", "rows"]].explode("rows", ignore_index=True)
    vals = pd.DataFrame(e["rows"].tolist(), columns=["game_id", "trades", "usd"])
    out = pd.concat([e[["wallet"]], vals], axis=1)
    out["trades"] = out["trades"].astype(int)
    out["usd"] = out["usd"].astype(float)
    return out


def with_teams(tg: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    return tg.merge(games[["game_id", "week", "home", "away"]], on="game_id", how="inner")


# --------------------------------------------------------------------------- concentration
def concentration(activity: pd.DataFrame, fracs=(0.01, 0.05, 0.10)) -> pd.DataFrame:
    """Share of all trades and dollars held by the top X% of traders.
    'by trades' ranks traders by trade count, 'by dollars' by dollars, 'by games' by number of games traded
    (the preliminary research ranked by games). Top X% = ceil(X * traders), same rule as metrics.top_share."""
    n = len(activity)
    rows = []
    for f in fracs:
        k = max(1, int(np.ceil(n * f)))
        by_games = activity.sort_values(["games", "trades"], ascending=False).head(k)
        rows.append({
            "top": f, "traders": k,
            "trades_by_trades": metrics.top_share(activity["trades"], f),
            "usd_by_usd": metrics.top_share(activity["usd"], f),
            "trades_by_games": by_games["trades"].sum() / activity["trades"].sum(),
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- team specialization
def specialists(tgt: pd.DataFrame, min_games: int = 3, focus: float = 0.75) -> pd.DataFrame:
    """One row per trader with at least min_games: the team that appears in most of their games.
    team_share = games involving that team / all their games. A team plays at most once a week, so a high
    share over many games means the trader followed one team week after week.
    focused = share >= focus; single_team = every game involved that team."""
    deg = tgt.groupby("wallet")["game_id"].nunique()
    t = tgt[tgt["wallet"].map(deg) >= min_games]
    if t.empty:
        return pd.DataFrame(columns=["wallet", "games", "team", "team_games", "team_share", "focused",
                                     "single_team"])
    long = pd.concat([t[["wallet", "home", "trades", "usd"]].rename(columns={"home": "team"}),
                      t[["wallet", "away", "trades", "usd"]].rename(columns={"away": "team"})])
    tc = long.groupby(["wallet", "team"]).agg(team_games=("trades", "size"), team_trades=("trades", "sum"),
                                              team_usd=("usd", "sum")).reset_index()
    tc = tc.sort_values(["wallet", "team_games", "team_trades", "team"], ascending=[True, False, False, True])
    top = tc.drop_duplicates("wallet").set_index("wallet")
    out = pd.DataFrame({"games": deg[top.index]}).join(top)
    out["team_share"] = out["team_games"] / out["games"]
    out["focused"] = out["team_share"] >= focus
    out["single_team"] = out["team_games"] == out["games"]
    return out.reset_index().sort_values(["team_games", "team_share", "team_trades"], ascending=False,
                                         ignore_index=True)


def team_focus(tgt: pd.DataFrame, spec: pd.DataFrame) -> pd.DataFrame:
    """Per team: traders (with enough games) who traded it at least once, and how many of them are focused
    on that team."""
    cohort = set(spec["wallet"])
    t = tgt[tgt["wallet"].isin(cohort)]
    reach = pd.concat([t[["wallet", "home"]].rename(columns={"home": "team"}),
                       t[["wallet", "away"]].rename(columns={"away": "team"})]).drop_duplicates()
    out = reach.groupby("team").size().rename("traders").to_frame()
    f = spec[spec["focused"]].groupby("team").size().rename("focused")
    s = spec[spec["single_team"]].groupby("team").size().rename("single_team")
    out = out.join(f).join(s).fillna(0).astype(int)
    out["focused_share"] = out["focused"] / out["traders"]
    return out.reset_index().sort_values(["focused", "traders"], ascending=False, ignore_index=True)


# --------------------------------------------------------------------------- team interconnectedness
def _calibrate(target: np.ndarray, degrees: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """q per target so that sum over traders of P(at least one of d games hits the team) = target,
    with P = 1 - (1 - q)^d. Bisection, vectorized over every target."""
    lo, hi = np.zeros_like(target, float), np.ones_like(target, float)
    for _ in range(60):
        q = (lo + hi) / 2
        s = (counts * (1 - (1 - q[..., None]) ** degrees)).sum(-1)
        below = s < target
        lo, hi = np.where(below, q, lo), np.where(below, hi, q)
    return (lo + hi) / 2


def team_pairs(tgt: pd.DataFrame, min_games: int = 3) -> pd.DataFrame:
    """Team-to-team overlap among traders with at least min_games.

    shared     traders who traded team A and team B in different games. Head-to-head games are left out for
               that pair (everyone in an A vs B game would otherwise count for both teams automatically).
    n_a, n_b   traders on A (not counting A vs B games) and on B (not counting B vs A games)
    overlap    shared / traders on either team (Jaccard). Raw: popular teams score high.
    expected   shared traders expected if every trader picked their games at random, given how many games
               they trade and how many traders each team draws (popularity). Busy traders touch most teams,
               so this is the fair baseline.
    vs_expected shared / expected. 1.0 = what activity and popularity alone predict; 1.15 = 15% more.
               Schedule timing (teams playing in the same week or slot) is not removed.
    """
    deg = tgt.groupby("wallet")["game_id"].nunique()
    t = tgt[tgt["wallet"].map(deg) >= min_games]
    if t.empty:
        return pd.DataFrame(columns=["a", "b", "shared", "n_a", "n_b", "overlap", "expected", "vs_expected",
                                     "h2h_games"])
    wallets = pd.Index(sorted(t["wallet"].unique()))
    wi = wallets.get_indexer(t["wallet"])
    codes = sorted(set(t["home"]) | set(t["away"]))
    ix = {c: i for i, c in enumerate(codes)}
    T = len(codes)
    h, a = t["home"].map(ix).to_numpy(), t["away"].map(ix).to_numpy()
    X = np.zeros((len(wallets), T), np.int32)
    np.add.at(X, (wi, h), 1)
    np.add.at(X, (wi, a), 1)
    B = (X > 0).astype(np.int32)
    shared = (B.T @ B).astype(float)
    reach = np.repeat(B.sum(0)[:, None], T, 1).astype(float)   # reach[A, B] = traders on A without A vs B games
    lo, hi = np.minimum(h, a), np.maximum(h, a)
    hh = pd.DataFrame({"wi": wi, "lo": lo, "hi": hi}).groupby(["lo", "hi", "wi"]).size().rename("k").reset_index()
    h2h_games = t.assign(lo=lo, hi=hi).groupby(["lo", "hi"])["game_id"].nunique()
    for (i, j), grp in hh.groupby(["lo", "hi"]):
        r, k = grp["wi"].to_numpy(), grp["k"].to_numpy()
        in_a, in_b = (X[r, i] - k) > 0, (X[r, j] - k) > 0
        shared[i, j] -= len(r) - (in_a & in_b).sum()
        reach[i, j] -= (~in_a).sum()
        reach[j, i] -= (~in_b).sum()
    dv, cnt = np.unique(deg[wallets].to_numpy(), return_counts=True)
    q = _calibrate(reach, dv.astype(float), cnt)
    pa = 1 - (1 - q[..., None]) ** dv
    pb = 1 - (1 - q.T[..., None]) ** dv
    expected = (cnt * pa * pb).sum(-1)
    iu, ju = np.triu_indices(T, 1)
    out = pd.DataFrame({
        "a": [codes[i] for i in iu], "b": [codes[j] for j in ju],
        "shared": shared[iu, ju].astype(int), "n_a": reach[iu, ju].astype(int), "n_b": reach[ju, iu].astype(int),
        "expected": expected[iu, ju],
        "h2h_games": [int(h2h_games.get((i, j), 0)) for i, j in zip(iu, ju)],
    })
    out["overlap"] = out["shared"] / (out["n_a"] + out["n_b"] - out["shared"]).clip(lower=1)
    out["vs_expected"] = out["shared"] / out["expected"].where(out["expected"] > 0)
    return out


def top_links(pairs: pd.DataFrame, score: str, per_node: int, a: str = "a", b: str = "b") -> pd.DataFrame:
    """Keep each node's per_node strongest links by score (union over both ends), so the picture shows
    structure instead of a complete graph."""
    if pairs.empty:
        return pairs
    both = pd.concat([pairs.assign(_n=pairs[a]), pairs.assign(_n=pairs[b])])
    keep = both.sort_values(score, ascending=False).groupby("_n").head(per_node).index.unique()
    return pairs.loc[keep].sort_values(score, ascending=False)


# --------------------------------------------------------------------------- trader-to-trader alignment
def pair_overlap(tg: pd.DataFrame) -> pd.DataFrame:
    """Every pair of wallets in tg: shared games, each wallet's games, and the overlap score
    (shared / games either traded, the same Jaccard as research query C1)."""
    if tg.empty:
        return pd.DataFrame(columns=["a", "b", "shared", "d_a", "d_b", "jaccard"])
    m = pd.crosstab(tg["wallet"], tg["game_id"]).clip(upper=1)
    A = m.to_numpy(np.int32)
    S = A @ A.T
    d = A.sum(1)
    iu, ju = np.triu_indices(len(m), 1)
    sh = S[iu, ju]
    w = m.index.to_numpy()
    out = pd.DataFrame({"a": w[iu], "b": w[ju], "shared": sh, "d_a": d[iu], "d_b": d[ju]})
    out["jaccard"] = out["shared"] / (out["d_a"] + out["d_b"] - out["shared"]).clip(lower=1)
    return out[out["shared"] > 0].reset_index(drop=True)


# --------------------------------------------------------------------------- weekly participation
def weekly_presence(tgw: pd.DataFrame, wallets: list) -> pd.DataFrame:
    """Games traded per week for the given wallets (rows in the given order, every week as a column)."""
    weeks = sorted(tgw["week"].unique())
    t = tgw[tgw["wallet"].isin(wallets)]
    p = t.groupby(["wallet", "week"])["game_id"].nunique().unstack(fill_value=0)
    return p.reindex(index=wallets, columns=weeks, fill_value=0)


def weekly_trends(weekly: pd.DataFrame, activity: pd.DataFrame) -> pd.DataFrame:
    """Per week: traders per game, trades per game, new traders (first game in the window that week) and
    returning traders."""
    w = weekly.copy()
    new = activity.groupby("first_week").size()
    w["new_traders"] = w["week"].map(new).fillna(0).astype(int)
    w["returning_traders"] = w["traders"] - w["new_traders"]
    w["trades_per_game"] = w["trades"] / w["games"]
    w["traders_per_game"] = w["traders"] / w["games"]
    w["trades_per_trader"] = w["trades"] / w["traders"].where(w["traders"] > 0)
    return w


# --------------------------------------------------------------------------- drawing helpers
def scale(values, lo: float, hi: float) -> np.ndarray:
    """Square-root scaling to [lo, hi] (areas grow with the value, so one whale doesn't hide everyone)."""
    v = np.sqrt(np.clip(np.asarray(values, float), 0, None))
    top = v.max() if len(v) else 0
    return np.full(len(v), (lo + hi) / 2) if top == 0 else lo + (hi - lo) * v / top


def spring_layout(n: int, edges: list, init: np.ndarray | None = None, iterations: int = 250,
                  seed: int = 7, fixed: list | None = None) -> np.ndarray:
    """Force-directed layout (Fruchterman-Reingold). edges: [(i, j, weight)]. Linked nodes pull together,
    all nodes push apart. Deterministic for a given input. Returns n x 2 positions in [-1, 1]."""
    rng = np.random.default_rng(seed)
    pos = init.astype(float).copy() if init is not None else rng.uniform(-1, 1, (n, 2))
    if n <= 1:
        return np.zeros((n, 2))
    k = np.sqrt(4.0 / n)
    e = np.array([(i, j) for i, j, _ in edges], int).reshape(-1, 2)
    w = np.array([wt for _, _, wt in edges], float)
    w = w / w.max() if len(w) and w.max() > 0 else w
    pinned = np.zeros(n, bool)
    if fixed:
        pinned[fixed] = True
    temp = 0.15
    for it in range(iterations):
        delta = pos[:, None, :] - pos[None, :, :]
        dist = np.sqrt((delta ** 2).sum(-1)) + 1e-9
        disp = (delta / dist[..., None] * (k * k / dist)[..., None]).sum(1)
        if len(e):
            d = pos[e[:, 0]] - pos[e[:, 1]]
            dl = np.sqrt((d ** 2).sum(-1)) + 1e-9
            f = (d / dl[:, None]) * (dl * dl / k * (0.3 + w))[:, None]
            np.add.at(disp, e[:, 0], -f)
            np.add.at(disp, e[:, 1], f)
        disp -= pos * 0.05 * n * k  # gentle pull to the center keeps unlinked nodes on screen
        length = np.sqrt((disp ** 2).sum(-1)) + 1e-9
        step = disp / length[:, None] * np.minimum(length, temp)[:, None]
        step[pinned] = 0
        pos += step
        temp = 0.15 * (1 - it / iterations) + 0.005
    pos -= pos.mean(0) if not fixed else 0
    span = np.abs(pos).max()
    return pos / span if span > 0 else pos


def circle(n: int, start: float = np.pi / 2) -> np.ndarray:
    ang = start - 2 * np.pi * np.arange(n) / max(n, 1)
    return np.c_[np.cos(ang), np.sin(ang)]
