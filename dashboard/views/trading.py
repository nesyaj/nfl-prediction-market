"""Trading activity: when money arrives, which games draw in-game trading, and what trades look like."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from lib import data, metrics, ui

f = ui.filters()
ui.require(len(f["seasons"]) > 0, "Pick at least one season in the sidebar.")

st.title("Trading activity")
st.write("When money arrives, which games attract trading after kickoff, and what a typical trade looks like.")

# ---------------------------------------------------------------- volume by time before kickoff
st.subheader("When does money arrive?")
vb = ui.filter_rows(data.volume_by_bucket(), f)
ui.require(len(vb) > 0, "No trades match these filters.")
include_after = st.toggle("Include trading after kickoff", value=False)
if not include_after:
    vb = vb[vb["bucket_order"] >= 0]
vb = (vb.groupby(["bucket", "bucket_order"], as_index=False)[["volume_usd", "trades"]].sum()
        .sort_values("bucket_order", ascending=False))
vb["share"] = vb["volume_usd"] / vb["volume_usd"].sum()
fig = go.Figure(go.Bar(x=vb["bucket"], y=vb["share"], marker_color=np.where(vb["bucket_order"] < 0, ui.ACCENT, ui.POLY),
                       text=vb["volume_usd"].map(ui.usd), textposition="outside",
                       hovertemplate="%{x}<br>%{y:.1%} of volume<extra></extra>"))
fig.update_xaxes(title="Time before kickoff")
fig.update_yaxes(title="Share of volume", tickformat=".0%")
st.plotly_chart(ui.layout(fig, 360))
st.caption("Buckets come from dim_kickoff_offset and cover different lengths of time. Trades more than "
           "7 days out have no offset_key, so they're grouped as 7d+.")

# ---------------------------------------------------------------- kickoff slots
st.subheader("Do standalone games attract more in-game trading?")
gm = data.games()
gm = gm[gm["season"].isin(f["seasons"])]
res = data.outcome_results()
per_game = (res.groupby("game_key")[["volume_usd_pregame", "volume_usd_total"]].sum()
               .query("volume_usd_total > 0").reset_index().merge(gm, on="game_key"))
per_game["after_share"] = 1 - per_game["volume_usd_pregame"] / per_game["volume_usd_total"]
reg = per_game[per_game["is_playoff"] == 0]
slots = [s for s in metrics.SLOT_ORDER if s in set(reg["slot"])]

left, right = st.columns([3, 1])
with left:
    fs = go.Figure()
    for s in slots:
        d = reg[reg["slot"] == s]
        fs.add_trace(go.Box(y=d["after_share"], name=f"{s}<br>n={len(d)}", boxmean=True, boxpoints="all", jitter=0.4,
                            pointpos=0, marker=dict(size=4, opacity=0.5),
                            marker_color=ui.MUTED if s == "Sunday day slate" else ui.POLY,
                            customdata=d["game_id"], hovertemplate="%{customdata}: %{y:.0%}<extra></extra>"))
    fs.update_yaxes(title="Share of volume traded after kickoff", tickformat=".0%", range=[0, 1])
    st.plotly_chart(ui.layout(fs, 420, showlegend=False))
with right:
    base = reg.loc[reg["slot"] == "Sunday day slate", "after_share"].mean()
    st.metric("Sunday day slate", f"{base:.0%}" if pd.notna(base) else "–", help="Average share traded after kickoff.")
    for s in slots:
        if s != "Sunday day slate":
            v = reg.loc[reg["slot"] == s, "after_share"].mean()
            st.metric(s, f"{v:.0%}", delta=None if pd.isna(base) else f"{(v - base) * 100:+.0f} pts vs. Sunday day",
                      delta_color="off")
st.caption("Regular season only; playoffs are compared separately below. Sunday day slate covers the 1 pm and "
           "4 pm ET windows. International games are matched by game_id from the list in lib/metrics.py, "
           "since gold has no venue column.")

po = per_game.groupby(np.where(per_game["is_playoff"] == 1, "Playoffs", "Regular season"))["after_share"].agg(["mean", "size"])
st.write("**Regular season vs. playoffs:** " + ", ".join(
    f"{k} {v['mean']:.0%} after kickoff ({int(v['size'])} games)" for k, v in po.iterrows()))

# ---------------------------------------------------------------- winner vs loser
st.subheader("Why do winning tokens show more volume?")
tb = ui.filter_rows(data.trade_breakdown(), f).dropna(subset=["is_winner"])
wl = tb.assign(token=np.where(tb["is_winner"] == 1, "Winning token", "Losing token"))
wl = wl.groupby(["token", "phase"], as_index=False)["volume_usd"].sum()
colors = {"Pregame": ui.POLY, "After kickoff, live": ui.BOOK, "After kickoff, near-certain price": ui.ACCENT}
fw = go.Figure()
for ph in data.PHASES:
    d = wl[wl["phase"] == ph].set_index("token").reindex(["Winning token", "Losing token"])
    fw.add_trace(go.Bar(y=d.index, x=d["volume_usd"], name=ph, orientation="h", marker_color=colors[ph],
                        hovertemplate=ph + ": $%{x:,.0f}<extra></extra>"))
fw.update_xaxes(title="Volume (USD)")
fw.update_yaxes(autorange="reversed")
st.plotly_chart(ui.layout(fw, 280, barmode="stack"))
st.caption(f"Gold has no market close time, so trades after kickoff at {data.NEAR_CERTAIN:.0%} or more (or "
           f"{1 - data.NEAR_CERTAIN:.0%} or less) stand in for post-result trading. It's a proxy: a lopsided "
           "fourth quarter can also produce these prices.")

# ---------------------------------------------------------------- trade sizes and sides
st.subheader("What does a typical trade look like?")
l2, r2 = st.columns(2)
with l2:
    sz = tb.groupby("size_label")[["trades", "volume_usd"]].sum().reindex(data.SIZE_BINS).fillna(0)
    sz = sz / sz.sum()
    fz = go.Figure([go.Bar(name="Share of trades", x=sz.index, y=sz["trades"], marker_color=ui.BOOK),
                    go.Bar(name="Share of volume", x=sz.index, y=sz["volume_usd"], marker_color=ui.POLY)])
    fz.update_xaxes(title="Trade size (USD, log-spaced bins)")
    fz.update_yaxes(tickformat=".0%")
    st.plotly_chart(ui.layout(fz, 360, barmode="group"))
with r2:
    sd = tb.groupby(["phase", "side"])["trades"].sum().unstack(fill_value=0).reindex(data.PHASES)
    sd = sd.div(sd.sum(axis=1), axis=0)
    fd = go.Figure([go.Bar(name=s, y=sd.index, x=sd[s], orientation="h", text=sd[s].map("{:.0%}".format),
                           marker_color=ui.POLY if s == "BUY" else ui.ACCENT) for s in sd.columns])
    fd.update_xaxes(tickformat=".0%", title="Share of trades")
    fd.update_yaxes(autorange="reversed")
    st.plotly_chart(ui.layout(fd, 360, barmode="stack"))

# ---------------------------------------------------------------- weekday
st.subheader("Is trading tied to game days?")
wd = ui.filter_rows(data.volume_by_weekday(), f)
days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
wd = wd.groupby("day_of_week")[["volume_usd", "trades"]].sum().reindex(days).fillna(0)
fwd = go.Figure(go.Bar(x=wd.index, y=wd["volume_usd"], text=wd["volume_usd"].map(ui.usd), textposition="outside",
                       marker_color=[ui.ACCENT if d in ("Saturday", "Sunday") else ui.POLY for d in days]))
fwd.update_yaxes(title="Volume (USD)")
st.plotly_chart(ui.layout(fwd, 340))
st.caption("Days are UTC dates from dim_date, so evening ET games (like Sunday and Monday night) spill into the next UTC day.")
ui.source("fact_trade, fact_outcome_result, dim_kickoff_offset, dim_outcome, dim_game, dim_date.")
