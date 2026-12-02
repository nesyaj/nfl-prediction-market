"""Game explorer: how one game's odds evolved, and how much was traded around each checkpoint."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from lib import data, ui

f = ui.filters()
ui.require(len(f["seasons"]) > 0, "Pick at least one season in the sidebar.")
g = ui.filter_games(data.games(), f)
cp_all = data.checkpoints()
g = g[g["game_key"].isin(cp_all["game_key"])].sort_values(["season", "week", "kickoff_utc"])
ui.require(len(g) > 0, "No games with prices match these filters.")

st.title("Game explorer")
c1, c2, c3 = st.columns([1, 1, 3])
season = c1.selectbox("Season", sorted(g["season"].unique(), reverse=True))
gs = g[g["season"] == season]
week = c2.selectbox("Week", sorted(gs["week"].unique()))
gw = gs[gs["week"] == week]
opts = {r.game_key: f"{r.label}  ({r.kickoff_utc:%a %b %d}, {r.slot})" for r in gw.itertuples()}
gk = c3.selectbox("Game", list(opts), format_func=lambda k: opts.get(k, str(k)), key=f"game_{season}_{week}")
game = gw[gw["game_key"] == gk].iloc[0]

prices = data.game_prices(gk)
trades = data.game_trades(gk)
cp = cp_all[cp_all["game_key"] == gk].sort_values("minutes_before_kickoff", ascending=False)
order = data.checkpoint_order(cp)

# ---------------------------------------------------------------- headline numbers
home_close = cp[(cp["checkpoint_label"] == "close") & (cp["is_home_team"] == 1)]["implied_prob"]
pre = trades.loc[trades["is_pregame"] == 1, "notional_usd"].sum()
tot = trades["notional_usd"].sum()
m = st.columns(4)
if game["played"]:
    m[0].metric("Final", f"{game['away_code']} {int(game['away_score'])}, {game['home_code']} {int(game['home_score'])}")
else:
    m[0].metric("Final", "Not played yet")
m[1].metric(f"{game['home_code']} at close", "–" if home_close.empty or home_close.isna().all() else f"{home_close.iloc[0]:.0%}")
m[2].metric(f"{game['home_code']} sportsbook (no-vig)", "–" if pd.isna(game["book_home_prob"]) else f"{game['book_home_prob']:.0%}")
m[3].metric("Traded before kickoff", f"{pre / tot:.0%}" if tot else "–", help=f"{ui.usd(pre)} of {ui.usd(tot)} total volume")

window = st.radio("Time range", ["Last 7 days and the game", "Last 24 hours and the game", "Full history"], horizontal=True)
lo_h = {"Last 7 days and the game": -168, "Last 24 hours and the game": -24, "Full history": -1e9}[window]

# ---------------------------------------------------------------- volume around each checkpoint
pre_t = trades[trades["is_pregame"] == 1]
cp_vol = []
for i, lab in enumerate(order):
    mm = cp.loc[cp["checkpoint_label"] == lab, "minutes_before_kickoff"].iloc[0]
    prev = cp.loc[cp["checkpoint_label"] == order[i - 1], "minutes_before_kickoff"].iloc[0] if i else None
    since = pre_t[(pre_t["minutes_before_kickoff"] >= mm) &
                  ((pre_t["minutes_before_kickoff"] < prev) if prev is not None else True)]["notional_usd"].sum()
    cum = pre_t.loc[pre_t["minutes_before_kickoff"] >= mm, "notional_usd"].sum()
    cp_vol.append((lab, mm, since if i else np.nan, cum))
cp_vol = pd.DataFrame(cp_vol, columns=["checkpoint_label", "m", "since_prev", "cumulative"])

# ---------------------------------------------------------------- chart
prices = prices.assign(h=-prices["minutes_before_kickoff"] / 60)
prices = prices[prices["h"] >= lo_h]
trades = trades.assign(hour=np.floor(-trades["minutes_before_kickoff"] / 60))
hourly = trades[trades["hour"] >= lo_h].groupby("hour")["notional_usd"].sum()

fig = make_subplots(specs=[[{"secondary_y": True}]])
fig.add_trace(go.Bar(x=hourly.index + 0.5, y=hourly.values, width=0.9, name="Volume per hour",
                     marker_color=ui.MUTED, opacity=0.35, hovertemplate="%{x:.0f}h: $%{y:,.0f}<extra></extra>"),
              secondary_y=True)
for is_home, color in [(1, ui.POLY), (0, ui.ACCENT)]:
    code = game["home_code"] if is_home else game["away_code"]
    p = prices[prices["is_home_team"] == is_home]
    fig.add_trace(go.Scatter(x=p["h"], y=p["price"], mode="lines", name=f"{code} price", line=dict(color=color, width=2.5),
                             hovertemplate=f"{code}: " + "%{y:.1%} at %{x:.1f}h<extra></extra>"), secondary_y=False)
    c = cp[cp["is_home_team"] == is_home].merge(cp_vol, on="checkpoint_label")
    c = c[-c["minutes_before_kickoff"] / 60 >= lo_h]
    fig.add_trace(go.Scatter(
        x=-c["minutes_before_kickoff"] / 60, y=c["implied_prob"], mode="markers", name=f"{code} checkpoints",
        marker=dict(color=color, size=11, symbol="diamond", line=dict(width=1.5, color="white")),
        customdata=np.stack([c["checkpoint_label"], c["price_age_minutes"].fillna(-1),
                             c["since_prev"].fillna(0), c["cumulative"]], axis=-1),
        hovertemplate=(f"<b>{code} at " + "%{customdata[0]}</b><br>Price %{y:.1%}<br>Last trade %{customdata[1]:.0f} min earlier"
                       "<br>Volume since previous checkpoint $%{customdata[2]:,.0f}"
                       "<br>Pregame volume so far $%{customdata[3]:,.0f}<extra></extra>")), secondary_y=False)
if pd.notna(game["book_home_prob"]):
    fig.add_hline(y=game["book_home_prob"], line=dict(color=ui.BOOK, dash="dot"),
                  annotation_text=f"{game['home_code']} sportsbook {game['book_home_prob']:.0%}", annotation_position="bottom left")
fig.add_vline(x=0, line=dict(color="gray", width=2))
fig.add_annotation(x=0, y=1.02, yref="paper", text="Kickoff", showarrow=False)
fig.update_xaxes(title="Hours relative to kickoff (negative = before)")
fig.update_yaxes(title_text="Price (implied probability)", range=[0, 1], tickformat=".0%", secondary_y=False)
fig.update_yaxes(title_text="USD traded per hour", secondary_y=True, showgrid=False, tickformat="$,.0f")
st.plotly_chart(ui.layout(fig, 520))
st.caption("Lines come from fact_price (one row per timestamp after removing the duplicate window). Diamonds are "
           "the checkpoint prices; hover them for the volume traded around each one. Prices after kickoff follow "
           "the score, so they're shown for context but never used for accuracy.")

# ---------------------------------------------------------------- checkpoint table
wide = cp.pivot_table(index="checkpoint_label", columns="is_home_team", values=["implied_prob", "price_age_minutes", "is_stale"],
                      aggfunc="first").reindex(order)
tbl = pd.DataFrame({
    "Checkpoint": order,
    f"{game['home_code']} price": wide[("implied_prob", 1)].map(lambda v: "–" if pd.isna(v) else f"{v:.1%}").values,
    f"{game['away_code']} price": wide[("implied_prob", 0)].map(lambda v: "–" if pd.isna(v) else f"{v:.1%}").values,
    "Minutes since last trade": wide[("price_age_minutes", 1)].values,
    "Stale": wide[("is_stale", 1)].map({1: "Yes", 0: "No"}).fillna("–").values,
    "Volume since previous checkpoint": cp_vol["since_prev"].map(ui.usd).values,
    "Pregame volume so far": cp_vol["cumulative"].map(ui.usd).values,
})
st.dataframe(tbl, hide_index=True)
ui.source("fact_price, fact_checkpoint_price, fact_trade, dim_game.")
