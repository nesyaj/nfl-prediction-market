"""Phase A: profile the 2026 REG trade set before building the feature library.

    python notebooks/trader_intelligence/phase_a_profile.py --source local   # bronze + validated extract
    python notebooks/trader_intelligence/phase_a_profile.py --source gold    # RDS, read-only

Writes docs/analytics/profile/summary_<source>.json. The local run also writes figures/*.png;
the gold run writes only its summary, which phase_a_confirm.py compares with the local one.
Profiles distributions; it does not compute or store the Phase B features.
Wallet addresses in outputs are shortened (0x1234...abcd).
"""

import argparse
import json
import platform
import sys
from datetime import datetime, timezone

import preflight

preflight.require(preflight.source_from_argv())   # clear message instead of an ImportError

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import phase_a_data as data  # noqa: E402

OUT = data.REPO / "docs" / "analytics" / "profile"
FIG = OUT / "figures"
MAROON, GRAY, LIGHT, ACCENT, DARK = "#800000", "#767676", "#D6D6CE", "#C16622", "#350E20"
plt.rcParams.update({"figure.dpi": 130, "font.size": 9, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.titleweight": "bold", "axes.titlesize": 10})

COHORTS = {                       # candidate thresholds to compare, not decisions
    "all": (1, 1),
    "games>=2": (1, 2),
    "games>=3 & trades>=5": (5, 3),
    "games>=5 & trades>=10": (10, 5),
}


def short(addr):
    return f"{addr[:6]}...{addr[-4:]}"


def q(series, ps=(0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 0.999, 1.0)):
    return {f"p{round(p * 100, 1):g}": round(float(series.quantile(p)), 3) for p in ps}


def gini(x):
    x = np.sort(np.asarray(x, dtype=float))
    n = len(x)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


# ------------------------------------------------------------------ wallet table

def wallet_table(t, wallets, week_max):
    t = t.sort_values(["proxy_wallet", "game_id", "traded_at_utc"])
    t["gap_s"] = t.groupby(["proxy_wallet", "game_id"])["traded_at_utc"].diff().dt.total_seconds()
    buy, sell, pre = t["side"].eq("BUY"), t["side"].eq("SELL"), t["is_pregame"]
    t = t.assign(buy=buy, sell=sell, pre_buy=pre & buy, post=~pre,
                 v_pre=t["notional_usd"].where(pre, 0), v_buy=t["notional_usd"].where(buy, 0),
                 v_sell=t["notional_usd"].where(sell, 0))
    g = t.groupby("proxy_wallet")
    w = pd.DataFrame({
        "n_trades": g.size(),
        "n_games": g["game_id"].nunique(),
        "n_games_pre": t[pre].groupby("proxy_wallet")["game_id"].nunique(),
        "weeks_active": g["week"].nunique(),
        "first_week": g["week"].min(),
        "last_week": g["week"].max(),
        "notional": g["notional_usd"].sum(),
        "notional_buy": g["v_buy"].sum(),
        "notional_sell": g["v_sell"].sum(),
        "notional_pre": g["v_pre"].sum(),
        "n_pre": g["is_pregame"].sum(),
        "n_post": g["post"].sum(),
        "n_buy": g["buy"].sum(),
        "n_sell": g["sell"].sum(),
        "n_pre_buy": g["pre_buy"].sum(),
        "n_gaps": g["gap_s"].count(),
        "median_trade_notional": g["notional_usd"].median(),
        "first_trade_utc": g["traded_at_utc"].min(),
    }).fillna({"n_games_pre": 0})
    wg = t.groupby(["proxy_wallet", "game_id"]).agg(tokens=("is_home_team", "nunique"))
    tok_side = t.groupby(["proxy_wallet", "game_id", "is_home_team"])["side"].nunique()
    wg["round_trip"] = (tok_side.groupby(["proxy_wallet", "game_id"]).max() == 2)
    w["two_sided_games"] = (wg["tokens"] == 2).groupby("proxy_wallet").sum()
    w["round_trip_games"] = wg["round_trip"].groupby("proxy_wallet").sum()
    w = w.join(wallets.set_index("proxy_wallet")["first_seen_utc"])
    # Historical participation: an observed trade in our dataset BEFORE the wallet's first in-scope trade.
    w["seen_in_prior_seasons"] = w["first_seen_utc"] < w["first_trade_utc"]
    w["eligible_weeks"] = week_max - w["first_week"] + 1
    return w, t


# ------------------------------------------------------------------ profile sections

def reconcile_summary(w, t, meta):
    return {"source": meta["source"], "extract": meta.get("extract"),
            "server_version": meta.get("server_version"), "read_at_db": meta.get("read_at_db"),
            "checks": meta.get("checks"),
            "trades": len(t), "wallets": len(w), "games": int(t["game_id"].nunique()),
            "notional_usd": round(float(t["notional_usd"].sum()), 2),
            "pregame_trades": int(t["is_pregame"].sum()), "sell_trades": int(t["side"].eq("SELL").sum()),
            "weeks": [int(t["week"].min()), int(t["week"].max())]}


def activity(w):
    out = {k: q(w[k]) for k in ("n_trades", "n_games", "weeks_active", "notional", "median_trade_notional")}
    out["shares"] = {
        "one_trade": round(float((w.n_trades == 1).mean()), 4),
        "one_game": round(float((w.n_games == 1).mean()), 4),
        "one_week": round(float((w.weeks_active == 1).mean()), 4),
        "no_pregame_trade": round(float((w.n_pre == 0).mean()), 4),
        "only_pregame": round(float((w.n_post == 0).mean()), 4),
        "any_sell": round(float((w.n_sell > 0).mean()), 4),
        "seen_in_prior_seasons": round(float(w.seen_in_prior_seasons.mean()), 4),
    }
    conc = {}
    for col in ("notional", "n_trades"):
        s = np.sort(w[col].values)[::-1]
        conc[col] = {"top_1pct_share": round(float(s[: len(s) // 100].sum() / s.sum()), 4),
                     "top_10pct_share": round(float(s[: len(s) // 10].sum() / s.sum()), 4),
                     "bottom_50pct_share": round(float(s[len(s) // 2:].sum() / s.sum()), 4),
                     "gini": round(gini(s), 4)}
    out["concentration"] = conc
    return out


def cohorts(w, t):
    rows = []
    tot_n, tot_v = len(t), t["notional_usd"].sum()
    for name, (mt, mg) in COHORTS.items():
        c = w[(w.n_trades >= mt) & (w.n_games >= mg)]
        rows.append({"cohort": name, "min_trades": mt, "min_games": mg, "wallets": len(c),
                     "wallet_share": round(len(c) / len(w), 4),
                     "trade_share": round(c.n_trades.sum() / tot_n, 4),
                     "notional_share": round(c.notional.sum() / tot_v, 4),
                     "pregame_games>=3": int((c.n_games_pre >= 3).sum()),
                     "retention_eligible(>=4 weeks since entry)": int((c.eligible_weeks >= 4).sum()),
                     "active_both_halves": int(((c.first_week <= 5) & (c.last_week >= 6)).sum())})
    grid = {}
    for mg in (1, 2, 3, 4, 5, 7, 10):
        grid[mg] = {mt: int(((w.n_games >= mg) & (w.n_trades >= mt)).sum()) for mt in (1, 3, 5, 10, 20)}
    return {"candidates": rows, "grid_wallets_by_min_games_then_min_trades": grid}


# Denominators of the proposed ratio features. NULL share = share of wallets where it is 0.
DENOMINATORS = {
    "any trade (A, Y1, Y9)": lambda w: w.n_trades,
    "2+ trades (Y7 size CV, Y8)": lambda w: (w.n_trades >= 2).astype(int),
    "2+ games (S6, S7)": lambda w: (w.n_games >= 2).astype(int),
    "pregame trades (Y3, Y4, Y5)": lambda w: w.n_pre,
    "pregame BUYs (Y14, Y15, Y16, D1)": lambda w: w.n_pre_buy,
    "post-kickoff trades (Y6)": lambda w: w.n_post,
    "SELL trades (sell-side features)": lambda w: w.n_sell,
    "within-game gaps (Y17, Y18)": lambda w: w.n_gaps,
    "2+ active weeks (R6, R7)": lambda w: (w.weeks_active >= 2).astype(int),
    "4+ weeks since entry (R9 trend)": lambda w: (w.eligible_weeks >= 4).astype(int),
    "3+ pregame games (pregame similarity)": lambda w: (w.n_games_pre >= 3).astype(int),
    "3+ games (all-trade similarity)": lambda w: (w.n_games >= 3).astype(int),
}


def missingness(w):
    out = {}
    for cname, (mt, mg) in COHORTS.items():
        c = w[(w.n_trades >= mt) & (w.n_games >= mg)]
        out[cname] = {k: round(float((f(c) == 0).mean()), 4) for k, f in DENOMINATORS.items()}
    return out


def trades_profile(t):
    pre, post = t[t.is_pregame], t[~t.is_pregame]
    pre_buy = pre[pre.side == "BUY"]
    post_buy = post[post.side == "BUY"]
    gaps = t["gap_s"].dropna()
    return {
        "notional_per_trade": q(t.notional_usd),
        "price_pregame": q(pre.price, (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)),
        "price_post": q(post.price, (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)),
        "pregame_minutes_before_kickoff": q(pre.minutes_before_kickoff, (0.05, 0.25, 0.5, 0.75, 0.95)),
        "post_minutes_after_kickoff": q(-post.minutes_before_kickoff, (0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 1.0)),
        "pregame_final_hour_trade_share": round(float((pre.minutes_before_kickoff < 60).mean()), 4),
        "pregame_over_24h_trade_share": round(float((pre.minutes_before_kickoff >= 1440).mean()), 4),
        "pregame_buy_price_bands": {f"<{c}": round(float((pre_buy.price < c).mean()), 4) for c in (0.15, 0.25, 0.35)}
        | {f">={c}": round(float((pre_buy.price >= c).mean()), 4) for c in (0.5, 0.65, 0.75)},
        "post_buy_near_certain_trade_share": {f">={c}": round(float((post_buy.price >= c).mean()), 4)
                                              for c in (0.90, 0.95, 0.98, 0.99)},
        "within_game_gap_share": {f"<={s}s": round(float((gaps <= s).mean()), 4) for s in (0, 10, 60, 300)},
        "sell_trade_share": round(float(t.side.eq("SELL").mean()), 4),
        "sells_post_kickoff_share": round(float((~t.is_pregame[t.side.eq("SELL")]).mean()), 4),
        "post_sells_at_price>=0.95_share": round(float((post.price[post.side == "SELL"] >= 0.95).mean()), 4),
        "gap_exactly_60s_share": round(float((gaps == 60).mean()), 4),
        "gap_59_to_61s_share": round(float(gaps.between(59, 61).mean()), 4),
        "sell_notional_share": round(float(t.notional_usd[t.side.eq("SELL")].sum() / t.notional_usd.sum()), 4),
    }


def markets_profile(t):
    m = t.groupby("game_id").agg(wallets=("proxy_wallet", "nunique"), trades=("price", "size"),
                                 notional=("notional_usd", "sum"))
    m["wallets_pre"] = t[t.is_pregame].groupby("game_id")["proxy_wallet"].nunique()
    top = (t.groupby(["game_id", "proxy_wallet"])["notional_usd"].sum()
           .groupby("game_id").agg(lambda s: s.max() / s.sum()))
    m["top_wallet_notional_share"] = top
    return m, {"wallets": q(m.wallets, (0, 0.25, 0.5, 0.75, 1.0)),
               "wallets_pre": q(m.wallets_pre, (0, 0.25, 0.5, 0.75, 1.0)),
               "top_wallet_notional_share": q(m.top_wallet_notional_share, (0, 0.25, 0.5, 0.75, 1.0))}


def similarity_feasibility(t, w):
    """Count co-participation pairs (never stored) for the candidate similarity cohorts."""
    out = {}
    for label, frame, col in (("pregame", t[t.is_pregame], "n_games_pre"), ("all", t, "n_games")):
        for k in (3, 5):
            ids = w.index[w[col] >= k]
            f = frame[frame.proxy_wallet.isin(ids)][["proxy_wallet", "game_id"]].drop_duplicates()
            wi = {a: i for i, a in enumerate(ids)}
            gi = {g: i for i, g in enumerate(sorted(f.game_id.unique()))}
            X = np.zeros((len(ids), len(gi)), dtype=np.float32)
            X[f.proxy_wallet.map(wi).values, f.game_id.map(gi).values] = 1
            S = X @ X.T
            iu = np.triu_indices(len(ids), 1)
            shared = S[iu]
            out[f"{label}_games>={k}"] = {
                "wallets": len(ids),
                "possible_pairs": int(len(shared)),
                "pairs_sharing>=1": int((shared >= 1).sum()),
                "pairs_sharing>=2": int((shared >= 2).sum()),
                "pairs_sharing>=3": int((shared >= 3).sum()),
            }
            del S, shared
    return out


def retention(w, week_max):
    cohort = w.groupby("first_week").size()
    return {"entry_cohort_sizes": {int(k): int(v) for k, v in cohort.items()},
            "weeks_active": {int(k): int(v) for k, v in w.weeks_active.value_counts().sort_index().items()},
            "censored_share(last_week>=week_max-1)": round(float((w.last_week >= week_max - 1).mean()), 4)}


def retention_matrix(t, w):
    act = t[["proxy_wallet", "week"]].drop_duplicates().merge(w[["first_week"]], left_on="proxy_wallet", right_index=True)
    act["k"] = act.week - act.first_week
    mat = act.groupby(["first_week", "k"])["proxy_wallet"].nunique().unstack(fill_value=0)
    return mat.div(mat[0], axis=0)


def scale_leakage(w):
    """Spearman of candidate behaviour ratios with scale, in the games>=3 & trades>=5 cohort."""
    c = w[(w.n_trades >= 5) & (w.n_games >= 3)].copy()
    ratios = {
        "pregame_trade_share": c.n_pre / c.n_trades,
        "sell_trade_share": c.n_sell / c.n_trades,
        "two_sided_game_share": c.two_sided_games / c.n_games,
        "round_trip_game_share": c.round_trip_games / c.n_games,
        "trades_per_game": c.n_trades / c.n_games,
        "median_trade_notional": c.median_trade_notional,
        "weeks_active": c.weeks_active.astype(float),
    }
    scale = {"log_notional": np.log1p(c.notional), "log_trades": np.log1p(c.n_trades),
             "n_games": c.n_games.astype(float)}
    return {r: {s: round(float(v.corr(sv, method="spearman")), 3) for s, sv in scale.items()}
            for r, v in ratios.items()}


def outliers(w, t):
    tot_v, tot_n = t.notional_usd.sum(), len(t)
    top = w.sort_values("notional", ascending=False).head(10)
    rows = [{"wallet": short(a), "notional_share": round(r.notional / tot_v, 4), "trade_share": round(r.n_trades / tot_n, 4),
             "n_trades": int(r.n_trades), "n_games": int(r.n_games), "weeks": int(r.weeks_active),
             "trades_per_game": round(r.n_trades / r.n_games, 1), "pregame_share": round(r.n_pre / r.n_trades, 3),
             "sell_share": round(r.n_sell / r.n_trades, 3), "median_trade_usd": round(r.median_trade_notional, 2)}
            for a, r in top.iterrows()]
    by_trades = w.sort_values("n_trades", ascending=False).head(10)
    rows_t = [{"wallet": short(a), "n_trades": int(r.n_trades), "trade_share": round(r.n_trades / tot_n, 4),
               "n_games": int(r.n_games), "trades_per_game": round(r.n_trades / r.n_games, 1),
               "median_trade_usd": round(r.median_trade_notional, 2), "sell_share": round(r.n_sell / r.n_trades, 3)}
              for a, r in by_trades.iterrows()]
    lv = np.log10(w.notional)
    iqr = lv.quantile(0.75) - lv.quantile(0.25)
    ln = np.log10(w.n_trades)
    iqr_n = ln.quantile(0.75) - ln.quantile(0.25)
    return {"top10_by_notional": rows, "top10_by_trades": rows_t,
            "log10_notional_above_Q3+3IQR": int((lv > lv.quantile(0.75) + 3 * iqr).sum()),
            "log10_trades_above_Q3+3IQR": int((ln > ln.quantile(0.75) + 3 * iqr_n).sum()),
            "wallets_with_100+_trades_per_game": int((w.n_trades / w.n_games >= 100).sum())}


# ------------------------------------------------------------------ figures

def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, bbox_inches="tight")
    plt.close(fig)


def fig_activity(w):
    fig, axes = plt.subplots(1, 3, figsize=(10, 3))
    for ax, col, label in zip(axes, ("n_trades", "n_games", "notional"),
                              ("Trades per wallet", "Games per wallet", "Notional per wallet (USD)")):
        x = np.sort(w[col].values)
        ccdf = 1 - np.arange(len(x)) / len(x)
        ax.loglog(x, ccdf, color=MAROON, lw=1.6)
        ax.set_xlabel(label)
        ax.set_ylabel("Share of wallets with at least x")
        ax.grid(alpha=0.3, which="both", lw=0.4)
    axes[0].set_title("Heavy tails: most wallets are small")
    save(fig, "01_activity_ccdf.png")


def fig_lorenz(w):
    fig, ax = plt.subplots(figsize=(4.2, 3.6))
    for col, color, label in (("notional", MAROON, "Notional"), ("n_trades", ACCENT, "Trades"), ("n_games", GRAY, "Wallet-games")):
        s = np.sort(w[col].values)
        ax.plot(np.linspace(0, 1, len(s)), np.cumsum(s) / s.sum(), color=color, lw=1.6, label=f"{label} (Gini {gini(s):.2f})")
    ax.plot([0, 1], [0, 1], ls="--", color=LIGHT, lw=1)
    ax.set_xlabel("Cumulative share of wallets (smallest first)")
    ax.set_ylabel("Cumulative share of activity")
    ax.set_title("Activity concentration")
    ax.legend(frameon=False, fontsize=8)
    save(fig, "02_lorenz.png")


def fig_cohort_grid(w, t):
    mgs, mts = (1, 2, 3, 4, 5, 7, 10), (1, 3, 5, 10, 20)
    W = np.array([[((w.n_games >= g) & (w.n_trades >= m)).sum() for m in mts] for g in mgs])
    V = np.array([[w.notional[(w.n_games >= g) & (w.n_trades >= m)].sum() / w.notional.sum() for m in mts] for g in mgs])
    fig, ax = plt.subplots(figsize=(5.6, 3.8))
    ax.imshow(W, cmap="Reds", aspect="auto")
    for i in range(len(mgs)):
        for j in range(len(mts)):
            ax.text(j, i, f"{W[i, j]:,}\n{V[i, j]:.1%}", ha="center", va="center", fontsize=7,
                    color="white" if W[i, j] > W.max() * 0.5 else "black")
    ax.set_xticks(range(len(mts)), [f">={m}" for m in mts])
    ax.set_yticks(range(len(mgs)), [f">={g}" for g in mgs])
    ax.set_xlabel("Minimum trades")
    ax.set_ylabel("Minimum games")
    ax.set_title("Cohort size (wallets) and share of notional kept")
    save(fig, "03_cohort_grid.png")


def fig_missing(miss):
    names = list(DENOMINATORS)
    cohorts_ = ["all", "games>=3 & trades>=5"]
    y = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for k, (c, color) in enumerate(zip(cohorts_, (GRAY, MAROON))):
        vals = [miss[c][n] for n in names]
        ax.barh(y + (k - 0.5) * 0.38, vals, height=0.38, color=color, label=c)
    ax.set_yticks(y, names, fontsize=7.5)
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    ax.set_xlabel("Share of wallets where the feature is undefined (NULL)")
    ax.set_title("Missingness by feature denominator")
    ax.legend(frameon=False, loc="upper right")
    save(fig, "04_missingness.png")


def fig_retention(w, mat):
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4), gridspec_kw={"width_ratios": [1, 1.4]})
    vc = w.weeks_active.value_counts().sort_index()
    axes[0].bar(vc.index, vc.values, color=MAROON)
    axes[0].set_xlabel("Weeks active (of 9)")
    axes[0].set_ylabel("Wallets")
    axes[0].set_title("Most wallets appear in one week")
    m = mat.values.astype(float)
    m[m == 0] = np.nan
    im = axes[1].imshow(np.where(np.arange(m.shape[1]) == 0, np.nan, m), cmap="Reds", vmin=0, vmax=0.5, aspect="auto")
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            if not np.isnan(m[i, j]):
                axes[1].text(j, i, f"{m[i, j]:.0%}", ha="center", va="center", fontsize=6.5)
    axes[1].set_xticks(range(m.shape[1]))
    axes[1].set_yticks(range(m.shape[0]), [f"wk {int(x)}" for x in mat.index])
    axes[1].set_xlabel("Weeks after entry week (k = 0 is the entry week)")
    axes[1].set_title("Share of each entry cohort active k weeks later")
    fig.colorbar(im, ax=axes[1], fraction=0.03)
    save(fig, "05_retention.png")


def fig_prices(t):
    fig, axes = plt.subplots(1, 2, figsize=(10, 3))
    bins = np.linspace(0, 1, 51)
    pre, post = t[t.is_pregame], t[~t.is_pregame]
    for side, color in (("BUY", MAROON), ("SELL", GRAY)):
        axes[0].hist(pre.price[pre.side == side], bins=bins, color=color, alpha=0.7, label=side, density=True)
        axes[1].hist(post.price[post.side == side], bins=bins, color=color, alpha=0.7, label=side, density=True)
    axes[0].set_title("Pregame trade prices")
    axes[1].set_title("Post-kickoff trade prices")
    axes[1].axvline(0.95, color=ACCENT, ls="--", lw=1)
    axes[1].text(0.94, axes[1].get_ylim()[1] * 0.9, "0.95", color=ACCENT, ha="right", fontsize=8)
    for ax in axes:
        ax.set_xlabel("Price (implied probability of the token)")
        ax.legend(frameon=False)
    axes[0].set_ylabel("Density")
    save(fig, "06_prices.png")


def fig_timing(t):
    fig, axes = plt.subplots(1, 2, figsize=(10, 3))
    pre = t[t.is_pregame]
    hours = np.maximum(pre.minutes_before_kickoff, 1) / 60
    axes[0].hist(hours, bins=np.logspace(np.log10(1 / 60), np.log10(hours.max()), 50), color=MAROON)
    axes[0].set_xscale("log")
    for x, lab in ((1, "1h"), (24, "24h"), (168, "7d")):
        axes[0].axvline(x, color=GRAY, ls=":", lw=1)
        axes[0].text(x, axes[0].get_ylim()[1] * 0.92, lab, fontsize=7, color=GRAY)
    axes[0].set_xlabel("Hours before kickoff (log)")
    axes[0].set_ylabel("Pregame trades")
    axes[0].set_title("Pregame timing")
    post = t[~t.is_pregame]
    axes[1].hist(-post.minutes_before_kickoff, bins=60, color=GRAY)
    axes[1].set_xlabel("Minutes after kickoff")
    axes[1].set_ylabel("Post-kickoff trades")
    axes[1].set_title("Post-kickoff trades are in-game (ends near 3.5 h)")
    save(fig, "07_timing.png")


def fig_size_gaps(t):
    fig, axes = plt.subplots(1, 2, figsize=(10, 3))
    axes[0].hist(np.log10(t.notional_usd.clip(lower=0.01)), bins=60, color=MAROON)
    axes[0].set_xlabel("Trade notional, log10 USD")
    axes[0].set_ylabel("Trades")
    axes[0].set_title("Trade size: median about $15")
    g = t.gap_s.dropna()
    axes[1].hist(np.log10(g + 1), bins=60, color=GRAY)
    for s, lab in ((10, "10s"), (60, "1m"), (3600, "1h")):
        axes[1].axvline(np.log10(s + 1), color=ACCENT, ls=":", lw=1)
        axes[1].text(np.log10(s + 1), axes[1].get_ylim()[1] * 0.92, lab, fontsize=7, color=ACCENT)
    axes[1].set_xlabel("Gap to previous trade, same wallet and game: log10(seconds + 1)")
    axes[1].set_title("Within-game pace")
    save(fig, "08_size_gaps.png")


def fig_markets(m):
    fig, axes = plt.subplots(1, 2, figsize=(10, 3))
    axes[0].hist(m.wallets, bins=25, color=MAROON, alpha=0.8, label="all trades")
    axes[0].hist(m.wallets_pre, bins=25, color=GRAY, alpha=0.8, label="pregame")
    axes[0].set_xlabel("Distinct wallets in the market")
    axes[0].set_ylabel("Markets (games)")
    axes[0].set_title("Market crowding")
    axes[0].legend(frameon=False)
    axes[1].hist(m.top_wallet_notional_share, bins=25, color=ACCENT)
    axes[1].set_xlabel("Largest single wallet's share of the market's notional")
    axes[1].set_title("Single-wallet dominance per market")
    save(fig, "09_markets.png")


def fig_scale(leak):
    names = list(leak)
    vals = np.array([[leak[n][s] for s in ("log_notional", "log_trades", "n_games")] for n in names])
    fig, ax = plt.subplots(figsize=(5.2, 3.4))
    im = ax.imshow(vals, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            ax.text(j, i, f"{vals[i, j]:.2f}", ha="center", va="center", fontsize=7.5)
    ax.set_xticks(range(3), ["log notional", "log trades", "games"])
    ax.set_yticks(range(len(names)), names, fontsize=7.5)
    ax.set_title("Scale leakage into behaviour ratios\n(Spearman, games>=3 & trades>=5)")
    fig.colorbar(im, ax=ax, fraction=0.04)
    save(fig, "10_scale_leakage.png")


# ------------------------------------------------------------------ main

def environment():
    import importlib.metadata as md

    pkgs = {}
    for _, dist, _, _ in preflight.ANALYSIS_PACKAGES + preflight.GOLD_PACKAGES:
        try:
            pkgs[dist] = md.version(dist)
        except md.PackageNotFoundError:
            pkgs[dist] = None
    return {"python": sys.version.split()[0], "platform": platform.platform(), "packages": pkgs}


def main():
    parser = argparse.ArgumentParser(description="Phase A profile of 2026 REG trades")
    parser.add_argument("--source", choices=("local", "gold"), default="local")
    args = parser.parse_args()

    trades, wallets, games, meta = data.load_local() if args.source == "local" else data.load_gold()
    week_max = data.SCOPE["week_max"]
    out = OUT / f"summary_{args.source}.json"

    w, t = wallet_table(trades, wallets, week_max)
    m, mk = markets_profile(t)
    miss = missingness(w)
    leak = scale_leakage(w)
    mat = retention_matrix(t, w)
    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": data.SCOPE,
        "environment": environment(),
        "reconciliation": reconcile_summary(w, t, meta),
        "activity": activity(w),
        "cohorts": cohorts(w, t),
        "missingness": miss,
        "trades": trades_profile(t),
        "markets": mk,
        "similarity_feasibility": similarity_feasibility(t, w),
        "retention": retention(w, week_max) | {"cohort_matrix": {int(i): [round(float(x), 4) for x in r] for i, r in mat.iterrows()}},
        "historical_participation": {
            "seen_in_prior_seasons": int(w.seen_in_prior_seasons.sum()),
            "first_seen_before_first_2026_kickoff": int((w.first_seen_utc < games.kickoff_utc.min()).sum()),
            "first_seen_after_first_in_scope_trade": int((w.first_seen_utc > w.first_trade_utc).sum()),
            "min_days_between_prior_and_first_in_scope_trade": round(float(
                ((w.first_trade_utc - w.first_seen_utc).dt.total_seconds() / 86400)[w.seen_in_prior_seasons].min()), 1),
        },
        "scale_leakage_spearman": leak,
        "outliers": outliers(w, t),
    }
    out.write_text(json.dumps(summary, indent=2, default=str))
    print(f"Source: {meta['source']}  wallets {len(w):,}  trades {len(t):,}  ->  {out}")
    if args.source != "local":
        print("Next: python notebooks/trader_intelligence/phase_a_confirm.py")
        return

    FIG.mkdir(parents=True, exist_ok=True)
    fig_activity(w)
    fig_lorenz(w)
    fig_cohort_grid(w, t)
    fig_missing(miss)
    fig_retention(w, mat)
    fig_prices(t)
    fig_timing(t)
    fig_size_gaps(t)
    fig_markets(m)
    fig_scale(leak)
    print(f"Wrote {len(list(FIG.glob('*.png')))} figures to {FIG}")


if __name__ == "__main__":
    main()
