"""Price movement: does accuracy improve toward kickoff, and when does the market move and trade?"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from lib import data, metrics, ui

f = ui.filters()
ui.require(len(f["seasons"]) > 0, "Pick at least one season in the sidebar.")

g = ui.filter_games(data.games(), f)
cp_all = data.checkpoints()
cp_all = cp_all[cp_all["game_key"].isin(g["game_key"])]
order = data.checkpoint_order(cp_all)
mins = (cp_all[["checkpoint_label", "minutes_before_kickoff"]].drop_duplicates()
        .set_index("checkpoint_label")["minutes_before_kickoff"].reindex(order))

clean, _ = data.complete_pairs(cp_all)
ui.require(len(clean) > 0, "No scored games match these filters.")
st.title("Price movement")
st.write("How Polymarket's view of each game changes over the last 24 hours before kickoff.")

same_games = st.toggle("Only games priced at every checkpoint", value=True,
                       help="Keeps the same set of games in every column, so changes reflect the market getting "
                            "sharper rather than different games dropping in and out.")

work = data.drop_stale(clean) if f["exclude_stale"] else clean
home = work[work["is_home_team"] == 1].merge(g, on="game_key")
if same_games:
    counts = home.groupby("game_key")["checkpoint_label"].nunique()
    home = home[home["game_key"].isin(counts[counts == len(order)].index)]
ui.require(len(home) > 0, "No games have prices at every checkpoint in this filter. Turn off the toggle above.")

# ---------------------------------------------------------------- information curve
st.subheader("Does accuracy improve toward kickoff?")
info = (home.groupby("checkpoint_label")
            .agg(brier=("brier_score", "mean"), se=("brier_score", metrics.mean_se), games=("game_key", "nunique"))
            .reindex(order).dropna(subset=["brier"]))
book = home.drop_duplicates("game_key").dropna(subset=["book_home_prob"])
book_brier = ((book["book_home_prob"] - book["is_winner"]) ** 2).mean() if len(book) else np.nan

fig = go.Figure()
fig.add_trace(go.Scatter(x=info.index, y=info["brier"], mode="lines+markers", name="Polymarket",
                         line=dict(color=ui.POLY, width=3), marker=dict(size=9),
                         error_y=dict(type="data", array=1.96 * info["se"], width=0, color=ui.POLY),
                         customdata=info["games"], hovertemplate="%{x}: Brier %{y:.4f}<br>%{customdata} games<extra></extra>"))
if pd.notna(book_brier):
    fig.add_hline(y=book_brier, line=dict(color=ui.BOOK, dash="dash"),
                  annotation_text=f"Sportsbook line {book_brier:.3f}", annotation_position="top right")
fig.update_xaxes(title="Checkpoint (time before kickoff)")
fig.update_yaxes(title="Average Brier score (lower is better)")
st.plotly_chart(ui.layout(fig, 400))
first, last = info["brier"].iloc[0], info["brier"].iloc[-1]
st.caption(f"{int(info['games'].max()):,} games, each scored from the home token. From {info.index[0]} to "
           f"{info.index[-1]}, the average Brier score moved from {first:.4f} to {last:.4f} "
           f"({'better' if last < first else 'worse' if last > first else 'no change'}). "
           "Bars are 95% confidence intervals, so overlapping points may not be a real difference.")

# ---------------------------------------------------------------- movement vs volume
st.subheader("When does the market move, and how much is traded?")
pos = {lab: i for i, lab in enumerate(order)}
mv = home.assign(pos=home["checkpoint_label"].map(pos)).sort_values(["game_key", "pos"])
mv["prev_pos"] = mv.groupby("game_key")["pos"].shift()
mv["move"] = mv.groupby("game_key")["implied_prob"].diff().abs()
# only count changes between neighboring checkpoints; interval i sits between checkpoint i and i+1
mv = mv[(mv["pos"] - mv["prev_pos"]) == 1]
moves = mv.groupby(mv["prev_pos"].astype(int))["move"].agg(["mean", "size"])

vol = data.checkpoint_interval_volume(tuple(int(x) for x in mins.values))
vol = vol[vol["game_key"].isin(home["game_key"].unique())]
n_games = home["game_key"].nunique()
vol_i = vol.groupby("interval_idx")["volume_usd"].sum().reindex(range(len(order) - 1), fill_value=0) / n_games
hours = np.array([(mins.iloc[i] - mins.iloc[i + 1]) / 60 for i in range(len(order) - 1)])
labels = [f"{order[i]} → {order[i + 1]}" for i in range(len(order) - 1)]
tbl = pd.DataFrame({"Window": labels, "hours": hours,
                    "move": moves["mean"].reindex(range(len(labels))).values * 100,
                    "vol_game": vol_i.values, "vol_hour": vol_i.values / hours})

per_hour = st.radio("Show volume as", ["Per hour (fair across windows)", "Total in window"], horizontal=True)
ycol = "vol_hour" if per_hour.startswith("Per hour") else "vol_game"
fm = make_subplots(specs=[[{"secondary_y": True}]])
fm.add_trace(go.Bar(x=tbl["Window"], y=tbl[ycol], name="Volume per game", marker_color=ui.BOOK, opacity=0.6,
                    hovertemplate="%{x}<br>$%{y:,.0f}<extra></extra>"), secondary_y=False)
fm.add_trace(go.Scatter(x=tbl["Window"], y=tbl["move"], name="Average price change", mode="lines+markers",
                        line=dict(color=ui.POLY, width=3), hovertemplate="%{x}<br>%{y:.2f} pts<extra></extra>"),
             secondary_y=True)
fm.update_yaxes(title_text="USD per game" + (" per hour" if ycol == "vol_hour" else ""), secondary_y=False)
fm.update_yaxes(title_text="Average absolute change (percentage points)", secondary_y=True, rangemode="tozero")
st.plotly_chart(ui.layout(fm, 400))
st.caption("The line is the average absolute change in the home token's price between consecutive checkpoints. "
           "Windows have different lengths (12 hours vs. 15 minutes), so the per-hour view is the fair comparison.")
with st.expander("Numbers behind this chart"):
    st.dataframe(pd.DataFrame({"Window": tbl["Window"], "Hours": tbl["hours"].round(2),
                               "Avg change (pts)": tbl["move"].round(2),
                               "Volume per game": tbl["vol_game"].map(ui.usd),
                               "Volume per game per hour": tbl["vol_hour"].map(ui.usd)}), hide_index=True)

# ---------------------------------------------------------------- liquidity
st.subheader("How thin is trading at each checkpoint?")
liq = clean[clean["is_home_team"] == 1]
if same_games:
    liq = liq[liq["game_key"].isin(home["game_key"].unique())]
lq = (liq.groupby("checkpoint_label")
         .agg(stale=("is_stale", "mean"), age=("price_age_minutes", "median"), games=("game_key", "nunique"))
         .reindex(order))
fl = make_subplots(specs=[[{"secondary_y": True}]])
fl.add_trace(go.Bar(x=lq.index, y=lq["stale"], name="Stale share", marker_color=ui.ACCENT,
                    text=lq["stale"].map("{:.0%}".format), textposition="outside"), secondary_y=False)
fl.add_trace(go.Scatter(x=lq.index, y=lq["age"], name="Median price age", mode="lines+markers",
                        line=dict(color=ui.MUTED, width=3)), secondary_y=True)
fl.update_yaxes(title_text="Share of games with a stale price", tickformat=".0%", rangemode="tozero", secondary_y=False)
fl.update_yaxes(title_text="Median minutes since last trade", rangemode="tozero", secondary_y=True)
st.plotly_chart(ui.layout(fl, 360))
st.caption("A price is stale when the last trade before the checkpoint happened too long earlier. "
           "This chart always includes stale prices, since they're what it measures.")
ui.source("fact_checkpoint_price, fact_trade (pregame volume between checkpoints), dim_game.")
