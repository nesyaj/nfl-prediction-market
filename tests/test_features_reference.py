"""Independent cross-check on the full 2026 REG data (skips without local bronze and a graph extract).

Recomputes the features directly from trade rows with plain pandas (no SQL, no derive.py) and
compares every wallet with the pipeline output. A disagreement means either the SQL or derive.py
does not implement the catalog definition.
"""

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("duckdb")
pytest.importorskip("sqlglot")

from pipeline.features import local_source as ls  # noqa: E402
from pipeline.features import params  # noqa: E402

try:
    EXTRACT = ls.latest_validated_extract()
    HAVE_DATA = any(ls.REPO.glob("data/bronze/Bronze/polymarket_data/trades/season=2026/*"))
except RuntimeError:
    HAVE_DATA = False
pytestmark = pytest.mark.skipif(not HAVE_DATA, reason="needs local bronze and a validated graph extract")


@pytest.fixture(scope="module")
def both():
    from pipeline.features import extract

    pipe, _, checks, _, _ = extract.build("local", params.SCOPE, params.THRESHOLDS, params.BURST_SECONDS)
    assert all(c["passed"] for c in checks)
    _, _, frames = ls.read_extract(EXTRACT)
    t = ls.rebuild_trades(frames)
    return pipe.set_index("proxy_wallet").sort_index(), t, frames


def reference(t, frames):
    m = frames["markets"].set_index("game_id")
    t = t.copy()
    t["v"] = t.notional_dec.astype(float)
    t["s"] = t.size_dec.astype(float)
    t["buy"], t["pre"] = t.side.eq("BUY"), t.is_pregame
    t["team"] = np.where(t.is_home_team, t.game_id.map(m.home_team_code), t.game_id.map(m.away_team_code))
    win_price = np.where(t.is_home_team, t.game_id.map(m.home_settlement_price), t.game_id.map(m.away_settlement_price))
    t["winner"] = pd.Series(win_price, index=t.index).astype(float) == 1.0
    g = t.groupby("proxy_wallet")
    r = pd.DataFrame(index=sorted(t.proxy_wallet.unique()))
    sumv = lambda mask: t.v.where(mask, 0).groupby(t.proxy_wallet).sum()  # noqa: E731

    r["n_trades"] = g.size()
    r["total_notional_usd"] = g.v.sum()
    r["pregame_trade_share"] = g.pre.mean()
    pre_v, pre_buy_v = sumv(t.pre), sumv(t.pre & t.buy)
    r["final_hour_share"] = (sumv(t.pre & (t.minutes_before_kickoff < 60)) / pre_v).where(pre_v > 0)
    r["early_share"] = (sumv(t.pre & (t.minutes_before_kickoff >= 1440)) / pre_v).where(pre_v > 0)
    post_buy, post_sell = sumv(~t.pre & t.buy), sumv(~t.pre & ~t.buy)
    anyw = lambda mask: mask.groupby(t.proxy_wallet).any()  # noqa: E731
    cut = params.THRESHOLDS["near_cert_cut"]
    r["near_cert_buy_share"] = (sumv(~t.pre & t.buy & (t.price_dec >= cut)) / post_buy).where(anyw(~t.pre & t.buy))
    r["near_cert_sell_share"] = (sumv(~t.pre & ~t.buy & (t.price_dec >= cut)) / post_sell).where(anyw(~t.pre & ~t.buy))
    has_pre_buy = anyw(t.pre & t.buy)
    r["longshot_buy_share"] = (sumv(t.pre & t.buy & (t.price_dec < params.THRESHOLDS["longshot_cut"])) / pre_buy_v).where(has_pre_buy)
    r["favourite_buy_share"] = (sumv(t.pre & t.buy & (t.price_dec >= params.THRESHOLDS["fav_cut"])) / pre_buy_v).where(has_pre_buy)
    r["winner_token_buy_share"] = (sumv(t.pre & t.buy & t.winner) / pre_buy_v).where(has_pre_buy)
    r["pre_buy_vwap"] = (pre_buy_v / t.s.where(t.pre & t.buy, 0).groupby(t.proxy_wallet).sum()).where(has_pre_buy)
    r["home_buy_share"] = (sumv(t.buy & t.is_home_team) / sumv(t.buy)).where(g.buy.any())
    r["median_trade_notional"] = g.v.median()
    r["trade_size_cv"] = (g.v.std(ddof=0) / g.v.mean()).where(g.size() >= 2)

    ts = t.sort_values(["proxy_wallet", "game_id", "ts"])
    gap = ts.groupby(["proxy_wallet", "game_id"]).ts.diff().dropna()
    gw = ts.loc[gap.index, "proxy_wallet"]
    r["median_intertrade_secs"] = gap.groupby(gw).median()
    r["burst_share"] = (gap <= params.BURST_SECONDS).groupby(gw).mean()

    bt = t[t.buy].groupby(["proxy_wallet", "team"]).v.sum()
    share = bt / bt.groupby(level=0).transform("sum")
    r["team_buy_hhi"] = (share ** 2).groupby(level=0).sum()

    tok = t.groupby(["proxy_wallet", "game_id", "is_home_team"]).agg(
        b=("s", lambda x: x[t.loc[x.index, "buy"]].sum()), s=("s", lambda x: x[~t.loc[x.index, "buy"]].sum()),
        sides=("side", "nunique"))
    r["token_flow_balance"] = (tok.b - tok.s).abs().groupby(level=0).sum() / (tok.b + tok.s).groupby(level=0).sum()
    games = tok.groupby(level=[0, 1]).agg(tokens=("sides", "size"), rt=("sides", lambda x: (x == 2).any()))
    r["two_sided_game_share"] = (games.tokens == 2).groupby(level=0).mean()
    r["round_trip_game_share"] = games.rt.groupby(level=0).mean()

    wk = t.groupby(["proxy_wallet", "week"]).v.sum().reset_index()
    week_max = params.SCOPE["week_max"]

    def trend(d):
        first = d.week.min()
        x = np.arange(first, week_max + 1)
        if len(x) < 4:
            return np.nan
        y = np.log1p(d.set_index("week").v.reindex(x, fill_value=0).to_numpy())
        return np.polyfit(x, y, 1)[0]

    r["activity_trend"] = wk.groupby("proxy_wallet")[["week", "v"]].apply(trend)
    first_seen = pd.to_datetime(frames["traders"].set_index("proxy_wallet").first_seen_utc, utc=True)
    r["seen_in_prior_seasons"] = (first_seen.reindex(r.index) < g.traded_at_utc.min()).astype(int)
    return r


TOLERANCE = {"activity_trend": 1e-9}


def test_pipeline_matches_independent_reference(both):
    pipe, t, frames = both
    ref = reference(t, frames)
    assert list(ref.index) == list(pipe.index)
    failures = {}
    for col in ref.columns:
        a, b = pipe[col].astype(float), ref[col].astype(float)
        ok = (a.isna() & b.isna()) | np.isclose(a, b, rtol=TOLERANCE.get(col, 1e-12), atol=1e-12)
        if (~ok).any():
            failures[col] = int((~ok).sum())
    assert failures == {}
