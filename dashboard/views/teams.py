"""Teams: which teams the market misjudges, which draw money, and whether home field is priced right."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from lib import data, metrics, ui

f = ui.filters()
ui.require(len(f["seasons"]) > 0, "Pick at least one season in the sidebar.")
g = ui.filter_games(data.games(), f)
tm = data.teams()

cp = data.checkpoints()
close, _ = data.complete_pairs(cp[(cp["checkpoint_label"] == "close") & cp["game_key"].isin(g["game_key"])])
if f["exclude_stale"]:
    close = data.drop_stale(close)
close = close.merge(tm, on="team_key")
ui.require(len(close) > 0, "No scored games match these filters.")

st.title("Teams")

# ---------------------------------------------------------------- mispricing
st.subheader("Which teams does the market misjudge?")
c = st.columns(2)
conf = c[0].selectbox("Conference", ["All"] + sorted(tm["conference"].unique()))
divs = sorted(tm.loc[tm["conference"] == conf, "division"].unique()) if conf != "All" else sorted(tm["division"].unique())
div = c[1].selectbox("Division", ["All"] + divs)

close["pq"] = close["implied_prob"] * (1 - close["implied_prob"])
t = (close.groupby(["team_code", "team_name", "conference", "division"])
          .agg(games=("implied_prob", "size"), priced=("implied_prob", "mean"), won=("is_winner", "mean"),
               var=("pq", "sum"))
          .reset_index())
# if prices were honest, (wins - prices) averaged over a team's games would have this standard error
t["se"] = np.sqrt(t["var"]) / t["games"]
t["gap"] = t["won"] - t["priced"]
if conf != "All":
    t = t[t["conference"] == conf]
if div != "All":
    t = t[t["division"] == div]
t = t.sort_values("gap")
fm = go.Figure(go.Bar(x=t["gap"] * 100, y=t["team_name"], orientation="h",
                      marker_color=np.where(t["gap"] >= 0, ui.POLY, ui.ACCENT),
                      error_x=dict(type="data", array=1.96 * t["se"] * 100, color=ui.MUTED, width=0),
                      customdata=np.stack([t["games"], t["priced"], t["won"]], axis=-1),
                      hovertemplate="%{y}<br>Won %{customdata[2]:.0%} vs. priced %{customdata[1]:.0%}"
                                    "<br>%{x:+.1f} pts over %{customdata[0]:.0f} games<extra></extra>"))
fm.add_vline(x=0, line=dict(color="gray"))
fm.update_xaxes(title="Actual win rate minus average closing price (percentage points)")
st.plotly_chart(ui.layout(fm, max(320, 24 * len(t) + 80), showlegend=False))
sig = t[(t["gap"].abs() > 1.96 * t["se"])]
st.caption("Positive bars won more often than their prices implied. Error bars show the range expected from "
           f"chance alone if prices were honest; {len(sig)} of {len(t)} teams fall outside it.")

# ---------------------------------------------------------------- attention vs odds
st.subheader("Do popular teams draw money regardless of their odds?")
which = st.radio("Volume", ["Pregame only", "All trading"], horizontal=True)
vcol = "volume_usd_pregame" if which == "Pregame only" else "volume_usd_total"
res = data.outcome_results()
tok = close[["outcome_key", "team_code", "team_name", "implied_prob"]].merge(res[["outcome_key", vcol]], on="outcome_key")
pt = tok.groupby(["team_code", "team_name"]).agg(prob=("implied_prob", "mean"), vol=(vcol, "mean"), games=("outcome_key", "size")).reset_index()
slope, icpt = np.polyfit(pt["prob"], pt["vol"], 1) if len(pt) > 2 else (0, pt["vol"].mean())
pt["expected"] = icpt + slope * pt["prob"]
pt["extra"] = pt["vol"] - pt["expected"]

l2, r2 = st.columns([2, 1])
with l2:
    fv = go.Figure()
    xs = np.linspace(pt["prob"].min(), pt["prob"].max(), 20)
    fv.add_trace(go.Scatter(x=xs, y=icpt + slope * xs, mode="lines", name="Expected from odds",
                            line=dict(dash="dash", color=ui.MUTED)))
    fv.add_trace(go.Scatter(x=pt["prob"], y=pt["vol"], mode="markers+text", text=pt["team_code"], textposition="top center",
                            marker=dict(size=10, color=np.where(pt["extra"] >= 0, ui.POLY, ui.BOOK)), name="Team",
                            customdata=pt["team_name"],
                            hovertemplate="%{customdata}<br>Avg price %{x:.0%}<br>Avg volume per game $%{y:,.0f}<extra></extra>"))
    fv.update_xaxes(title="Average closing price (how likely the team was to win)", tickformat=".0%")
    fv.update_yaxes(title="Average volume per game on the team's token (USD)")
    st.plotly_chart(ui.layout(fv, 440, showlegend=False))
with r2:
    st.write("**Most traded relative to their odds**")
    for r in pt.sort_values("extra", ascending=False).head(5).itertuples():
        st.write(f"{r.team_name}: {ui.usd(r.extra)} above expected")
    st.write("**Least traded relative to their odds**")
    for r in pt.sort_values("extra").head(5).itertuples():
        st.write(f"{r.team_name}: {ui.usd(-r.extra)} below expected")
st.caption("The dashed line is the volume you'd expect from a team's odds alone. Teams above it attract more money "
           "than their chances explain, which is the popularity effect.")

# ---------------------------------------------------------------- home field
st.subheader("Is home-field advantage priced correctly?")
hg = g[~g["is_neutral"]]
home = close[(close["is_home_team"] == 1) & close["game_key"].isin(hg["game_key"])].merge(g[["game_key", "season"]], on="game_key")
hs = home.groupby("season").agg(priced=("implied_prob", "mean"), won=("is_winner", "mean"), games=("game_key", "size"))
hs.loc["All selected"] = [home["implied_prob"].mean(), home["is_winner"].mean(), len(home)]
lo, hi = metrics.wilson(hs["won"], hs["games"])
labels = [str(int(i)) if i != "All selected" else i for i in hs.index]
fh = go.Figure([
    go.Bar(name="Priced at close", x=labels, y=hs["priced"], marker_color=ui.BOOK,
           text=hs["priced"].map("{:.1%}".format), textposition="outside"),
    go.Bar(name="Actually won", x=labels, y=hs["won"], marker_color=ui.POLY, text=hs["won"].map("{:.1%}".format),
           textposition="outside", error_y=dict(type="data", symmetric=False, array=hi - hs["won"],
                                                arrayminus=hs["won"] - lo, width=0, color=ui.MUTED))])
fh.add_hline(y=0.5, line=dict(dash="dot", color=ui.MUTED))
fh.update_yaxes(title="Home team win probability", tickformat=".0%", range=[0, 0.8])
st.plotly_chart(ui.layout(fh, 380, barmode="group"))
n_neutral = int(g["is_neutral"].sum())
st.caption(f"Home teams only, with {n_neutral} neutral-site games (international games and the Super Bowl) removed. "
           "If the green bar sits outside the blue bar's range, the market over- or under-rates home field.")
ui.source("fact_checkpoint_price (close), fact_outcome_result, dim_outcome, dim_team, dim_game.")
