"""Pure functions: query outputs (sources.py) -> one row per wallet of raw features.

Rules (docs/analytics/trader_features.md):
  * Raw values only: no transforms, scaling, or imputation.
  * A ratio is NULL (NaN) when its support is 0; the support column is always output.
  * BUY and SELL are never netted across tokens. The only within-token comparison is
    token_flow_balance (descriptive only).
  * Similarity features are a separate workstream and are not built here.
"""

from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from pipeline.features.params import BURST_SECONDS, COHORT, COHORT_SENSITIVITY, PRIMETIME_SLOTS, SLOTS

EASTERN = ZoneInfo("America/New_York")


def ratio(num, den):
    """num / den, NaN where den is 0 or missing."""
    num = pd.Series(num, dtype="float64")
    den = pd.Series(den, dtype="float64").reindex(num.index)
    return (num / den.where(den > 0)).astype("float64")


def entropy(p):
    """Shannon entropy (natural log) of a probability vector, ignoring zeros."""
    p = p[p > 0]
    return float(-(p * np.log(p)).sum())


# ------------------------------------------------------------------ helpers on market context

def kickoff_slot(kickoff_utc):
    """TNF, SUN_EARLY, SUN_LATE, SNF, MNF, or OTHER from a timezone-naive UTC kickoff."""
    et = pd.Timestamp(kickoff_utc).tz_localize("UTC").tz_convert(EASTERN)
    day, hour = et.day_of_week, et.hour + et.minute / 60    # Monday = 0 (day_of_week: dayofweek is deprecated in pandas 3)
    if day == 3:
        return "TNF"
    if day == 0:
        return "MNF"
    if day == 6:
        if hour < 12:
            return "OTHER"                                    # international morning games
        if hour < 16:
            return "SUN_EARLY"
        if hour < 20:
            return "SUN_LATE"
        return "SNF"
    return "OTHER"                                            # Saturday, Friday, holidays


def market_table(market_context):
    m = market_context.set_index("game_id").copy()
    m["slot"] = [kickoff_slot(k) for k in m["kickoff_utc"]]
    n = len(m)
    # SQL PERCENT_RANK: (rank - 1) / (n - 1), ties share the lowest rank
    for w in ("all", "pre"):
        rank = m[f"wallets_{w}"].rank(method="min")
        m[f"crowd_pct_{w}"] = (rank - 1) / (n - 1) if n > 1 else 0.0
    return m


# ------------------------------------------------------------------ feature blocks

def activity_block(a):
    """Base activity, supports, indicators, and ratios that need only wallet_activity."""
    f = pd.DataFrame(index=a.index)
    support = ["n_trades", "n_games", "n_games_pre", "n_buy", "n_sell", "n_pre", "n_post",
               "n_pre_buy", "n_pre_sell", "n_post_buy", "n_post_sell"]
    for c in support:
        f[c] = a[c].astype("int64")
    f["total_notional_usd"] = a["total_notional_usd"]
    f["buy_notional_usd"] = a["buy_notional_usd"]
    f["sell_notional_usd"] = a["sell_notional_usd"]
    f["trades_per_game"] = ratio(a.n_trades, a.n_games)
    f["active_span_days"] = (a.last_trade_utc - a.first_trade_utc).dt.total_seconds() / 86400
    f["has_pre"] = (a.n_pre > 0).astype("int64")
    f["has_post"] = (a.n_post > 0).astype("int64")
    f["has_sell"] = (a.n_sell > 0).astype("int64")

    # Specialization: home lean, BUY and SELL separately
    f["home_buy_share"] = ratio(a.buy_home_notional_usd, a.buy_notional_usd).where(a.n_buy > 0)
    f["home_sell_share"] = ratio(a.sell_home_notional_usd, a.sell_notional_usd).where(a.n_sell > 0)

    # Trading style
    f["pregame_trade_share"] = ratio(a.n_pre, a.n_trades)
    f["pregame_notional_share"] = ratio(a.pre_notional_usd, a.total_notional_usd)
    f["final_hour_share"] = ratio(a.pre_final_hour_notional_usd, a.pre_notional_usd).where(a.n_pre > 0)
    f["early_share"] = ratio(a.pre_early_notional_usd, a.pre_notional_usd).where(a.n_pre > 0)
    f["near_cert_buy_share"] = ratio(a.post_buy_near_cert_notional_usd, a.post_buy_notional_usd).where(a.n_post_buy > 0)
    f["near_cert_sell_share"] = ratio(a.post_sell_near_cert_notional_usd, a.post_sell_notional_usd).where(a.n_post_sell > 0)
    f["max_trade_share"] = ratio(a.max_trade_notional_usd, a.total_notional_usd).where(a.n_trades >= 2)
    f["sell_trade_share"] = ratio(a.n_sell, a.n_trades)
    f["sell_notional_share"] = ratio(a.sell_notional_usd, a.total_notional_usd)
    f["pre_buy_vwap"] = ratio(a.pre_buy_notional_usd, a.pre_buy_shares).where(a.n_pre_buy > 0)
    f["pre_sell_vwap"] = ratio(a.pre_sell_notional_usd, a.pre_sell_shares).where(a.n_pre_sell > 0)
    f["longshot_buy_share"] = ratio(a.pre_buy_longshot_notional_usd, a.pre_buy_notional_usd).where(a.n_pre_buy > 0)
    f["favourite_buy_share"] = ratio(a.pre_buy_fav_notional_usd, a.pre_buy_notional_usd).where(a.n_pre_buy > 0)

    # Descriptive only (outcome-linked; ties count as not winning, D-025)
    f["winner_token_buy_share"] = ratio(a.pre_buy_winner_notional_usd, a.pre_buy_notional_usd).where(a.n_pre_buy > 0)
    f["winner_token_sell_share"] = ratio(a.pre_sell_winner_notional_usd, a.pre_sell_notional_usd).where(a.n_pre_sell > 0)

    # Historical participation: an observed trade in our dataset before the first in-scope trade
    f["seen_in_prior_seasons"] = (a.first_seen_utc < a.first_trade_utc).astype("int64")
    return f


def trade_rows_block(rows, index, burst_seconds=BURST_SECONDS):
    """Medians and pace (MySQL has no median)."""
    f = pd.DataFrame(index=index)
    g = rows.groupby("proxy_wallet")
    f["median_trade_notional"] = g["notional_usd"].median()
    f["trade_size_cv"] = ratio(g["notional_usd"].std(ddof=0), g["notional_usd"].mean()).where(g.size() >= 2)
    pre = rows[rows.is_pregame == 1]
    f["median_mins_before_kickoff"] = pre.groupby("proxy_wallet")["minutes_before_kickoff"].median()
    gaps = rows.dropna(subset=["gap_seconds"]).assign(gap_seconds=lambda d: d.gap_seconds.astype("float64"))
    gg = gaps.groupby("proxy_wallet")["gap_seconds"]
    f["n_gaps"] = gg.size().reindex(index).fillna(0).astype("int64")
    f["has_gaps"] = (f.n_gaps > 0).astype("int64")
    f["median_intertrade_secs"] = gg.median()
    f["burst_share"] = ratio((gaps.gap_seconds <= burst_seconds).groupby(gaps.proxy_wallet).sum().reindex(index),
                             f.n_gaps)
    return f


def game_token_block(wgt, markets, index):
    """Team concentration (BUY and SELL separately), game shares, slots, niche selection,
    two-sided and round-trip shares, within-token flow balance."""
    f = pd.DataFrame(index=index)

    # Team concentration by side (S1 to S4). team = the team the traded token backs.
    for side in ("buy", "sell"):
        t = wgt.groupby(["proxy_wallet", "team_code"])[f"{side}_notional_usd"].sum()
        t = t[t > 0]
        tot = t.groupby(level=0).sum()
        share = t / tot.reindex(t.index.get_level_values(0)).values
        f[f"team_{side}_hhi"] = (share ** 2).groupby(level=0).sum()
        if side == "buy":
            # entropy normalised by the number of distinct teams playing in the wallet's games
            wgames = wgt[["proxy_wallet", "game_id"]].drop_duplicates()
            both = pd.concat([wgames.assign(team=wgames.game_id.map(markets["home_team_code"])),
                              wgames.assign(team=wgames.game_id.map(markets["away_team_code"]))])
            teams_avail = both.groupby("proxy_wallet")["team"].nunique()
            ent = share.groupby(level=0).apply(lambda s: entropy(s.values))
            f["n_teams_available"] = teams_avail.reindex(index).astype("int64")
            f["team_buy_entropy_norm"] = ent / np.log(teams_avail.reindex(ent.index))
            top = share.groupby(level=0).idxmax()
            f["top_buy_team_share"] = share.groupby(level=0).max()
            f["top_buy_team_code"] = top.map(lambda x: x[1])

    # Game level
    wg = wgt.groupby(["proxy_wallet", "game_id"]).agg(
        notional=("notional_usd", "sum"), tokens=("team_code", "nunique"), pre_trades=("pre_trades", "sum"),
        trades=("trades", "sum"))
    wg["round_trip"] = ((wgt.n_buy > 0) & (wgt.n_sell > 0)).groupby([wgt.proxy_wallet, wgt.game_id]).any()
    n_games = wg.groupby(level=0).size()
    wallet_notional = wg["notional"].groupby(level=0).sum()
    max_game = wg["notional"].groupby(level=0).max()
    f["max_game_share"] = ratio(max_game, wallet_notional).where(n_games.reindex(index) >= 2)
    f["two_sided_game_share"] = ratio((wg.tokens == 2).groupby(level=0).sum(), n_games)
    f["round_trip_game_share"] = ratio(wg.round_trip.groupby(level=0).sum(), n_games)

    # Slots (S7, S8): trade counts per kickoff slot
    games = wg.reset_index()
    games["slot"] = games.game_id.map(markets["slot"])
    slot_trades = games.pivot_table(index="proxy_wallet", columns="slot", values="trades", aggfunc="sum", fill_value=0)
    slot_trades = slot_trades.reindex(columns=list(SLOTS), fill_value=0)
    p = slot_trades.div(slot_trades.sum(axis=1), axis=0)
    ent = p.apply(lambda r: entropy(r.values), axis=1)
    k = np.log(np.minimum(len(SLOTS), n_games.reindex(p.index)))
    f["slot_entropy_norm"] = (ent / k.where(n_games.reindex(p.index) >= 2))
    f["primetime_share"] = ratio(slot_trades[list(PRIMETIME_SLOTS)].sum(axis=1), slot_trades.sum(axis=1))

    # Niche selection (S9), each game weight 1, crowding in the same window
    games["niche_all"] = 1 - games.game_id.map(markets["crowd_pct_all"])
    games["niche_pre"] = 1 - games.game_id.map(markets["crowd_pct_pre"])
    f["niche_selection_all"] = games.groupby("proxy_wallet")["niche_all"].mean()
    f["niche_selection_pre"] = games[games.pre_trades > 0].groupby("proxy_wallet")["niche_pre"].mean()

    # Within-token traded flow (Y13, descriptive): shares-weighted mean of |b - s| / (b + s)
    gross = (wgt.buy_shares + wgt.sell_shares).groupby(wgt.proxy_wallet).sum()
    absdiff = (wgt.buy_shares - wgt.sell_shares).abs().groupby(wgt.proxy_wallet).sum()
    f["n_tokens_traded"] = wgt.groupby("proxy_wallet").size().reindex(index).astype("int64")
    f["token_flow_balance"] = ratio(absdiff, gross)
    return f


def retention_block(ww, markets, index, week_min, week_max, week_step=1):
    """Retention in scope weeks. With week_step > 1 (odd or even weeks only, Phase D), "consecutive" and
    "next week" mean the next week in the stepped scope, and counts are in scope weeks; week_step = 1
    gives the Phase B definitions unchanged."""
    f = pd.DataFrame(index=index)
    g = ww.groupby("proxy_wallet")["week"]
    f["first_week"] = g.min()
    f["last_week"] = g.max()
    f["weeks_active"] = g.nunique()
    f["eligible_weeks"] = (week_max - f.first_week) // week_step + 1
    f["has_multi_week"] = (f.weeks_active > 1).astype("int64")
    f["active_week_ratio"] = ratio(f.weeks_active, f.eligible_weeks).where(f.eligible_weeks >= 2)
    f["weeks_since_last"] = (week_max - f.last_week) // week_step
    f["is_censored"] = (f.last_week >= week_max - week_step).astype("int64")

    streak, ret_num, ret_den, gaps = {}, {}, {}, {}
    for wallet, ws in ww.groupby("proxy_wallet")["week"]:
        s = sorted(set(ws))
        best = run = 1
        for a, b in zip(s, s[1:]):
            run = run + 1 if b == a + week_step else 1
            best = max(best, run)
        streak[wallet] = best
        ss = set(s)
        ret_den[wallet] = sum(1 for t in s if t < week_max)
        ret_num[wallet] = sum(1 for t in s if t < week_max and t + week_step in ss)
        gaps[wallet] = float(np.mean(np.diff(s))) / week_step if len(s) >= 2 else np.nan
    f["longest_streak_weeks"] = pd.Series(streak)
    f["return_rate"] = ratio(pd.Series(ret_num), pd.Series(ret_den))
    f["mean_gap_weeks"] = pd.Series(gaps)

    # Activity trend: OLS slope of ln(1 + weekly notional) from first_week to week_max, zeros included
    wide = ww.pivot_table(index="proxy_wallet", columns="week", values="notional_usd", aggfunc="sum", fill_value=0.0)
    wide = wide.reindex(columns=range(week_min, week_max + 1, week_step), fill_value=0.0)
    y = np.log1p(wide.to_numpy())
    x = np.arange(week_min, week_max + 1, week_step, dtype=float)
    first = f.first_week.reindex(wide.index).to_numpy()
    mask = x[None, :] >= first[:, None]
    n = mask.sum(axis=1)
    xm = np.where(mask, x[None, :], 0).sum(axis=1) / n
    ym = np.where(mask, y, 0).sum(axis=1) / n
    sxy = np.where(mask, (x[None, :] - xm[:, None]) * (y - ym[:, None]), 0).sum(axis=1)
    sxx = np.where(mask, (x[None, :] - xm[:, None]) ** 2, 0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        slope = np.where((n >= 4) & (sxx > 0), sxy / sxx, np.nan)
    f["activity_trend"] = pd.Series(slope, index=wide.index)

    # Coverage (A7): games traded / games in scope during the wallet's active weeks
    games_per_week = markets.groupby("week").size()
    active = ww.assign(avail=ww.week.map(games_per_week))
    f["games_available"] = active.groupby("proxy_wallet")["avail"].sum()
    return f


def close_drift_block(cd, index):
    f = pd.DataFrame(index=index)
    cd = cd.set_index("proxy_wallet")
    f["n_close_drift_buys"] = cd["n_close_drift_buys"].reindex(index).fillna(0).astype("int64")
    f["close_drift_prob"] = ratio(cd["close_drift_weighted_usd"].reindex(index), cd["close_drift_notional_usd"].reindex(index))
    return f


# ------------------------------------------------------------------ assemble

def derive_features(frames, scope, burst_seconds=BURST_SECONDS, cohort=COHORT, cohort_sensitivity=COHORT_SENSITIVITY):
    a = frames["wallet_activity"].set_index("proxy_wallet").sort_index()
    index = a.index
    markets = market_table(frames["market_context"])
    parts = [
        activity_block(a),
        trade_rows_block(frames["trade_rows"], index, burst_seconds),
        game_token_block(frames["wallet_game_token"], markets, index),
        retention_block(frames["wallet_week"], markets, index, scope["week_min"], scope["week_max"],
                        scope.get("week_step", 1)),
        close_drift_block(frames["wallet_close_drift"], index),
    ]
    f = pd.concat([p.reindex(index) for p in parts], axis=1)
    f["game_coverage_rate"] = ratio(f.n_games, f.games_available)
    f["in_cohort"] = ((f.n_trades >= cohort["min_trades"]) & (f.n_games >= cohort["min_games"])).astype("int64")
    f["in_cohort_sensitivity"] = ((f.n_trades >= cohort_sensitivity["min_trades"])
                                  & (f.n_games >= cohort_sensitivity["min_games"])).astype("int64")
    f.index.name = "proxy_wallet"
    return f.reset_index()
