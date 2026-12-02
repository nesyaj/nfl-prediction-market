"""Market accuracy: are Polymarket closing prices honest, and are they better than the sportsbooks?"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from lib import data, metrics, ui

f = ui.filters()
ui.require(len(f["seasons"]) > 0, "Pick at least one season in the sidebar.")

games_all = data.games()
g = ui.filter_games(games_all, f)
cp = data.checkpoints()

# ---------------------------------------------------------------- closing prices, one row per token
close_raw = cp[(cp["checkpoint_label"] == "close") & cp["game_key"].isin(g["game_key"])]
close, left_out = data.complete_pairs(close_raw)
n_stale_close = int(close.loc[close["is_stale"] == 1, "game_key"].nunique())
if f["exclude_stale"]:
    close = data.drop_stale(close)

both = close.merge(g, on="game_key")
home = both[both["is_home_team"] == 1].copy()                 # one row per game
favorites = (both.sort_values(["game_key", "implied_prob", "is_home_team"], ascending=[True, False, False])
                 .drop_duplicates("game_key"))                  # higher price; a 50/50 tie goes to home

st.title("Market accuracy")
st.write("How well do Polymarket prices at kickoff predict NFL results, and how do they compare with sportsbook odds?")

# ---------------------------------------------------------------- overview numbers
k = data.overview_kpis(f["seasons"], ui.playoff_clause(f))
c = st.columns(5)
c[0].metric("Games", f"{k['games']:,}")
c[1].metric("Markets", f"{k['markets']:,}")
c[2].metric("Trades", f"{k['trades']:,}")
c[3].metric("Volume", ui.usd(k["volume_usd"]))
c[4].metric("Unique wallets", f"{k['wallets']:,}", help="Counted with COUNT(DISTINCT wallet_key), never summed.")

# ---------------------------------------------------------------- data quality
with st.expander("Data quality checks"):
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    played = g[g["kickoff_utc"] + pd.Timedelta(hours=4) < now]
    has_close = set(close_raw["game_key"])
    sums = close_raw.groupby("game_key")["implied_prob"].sum(min_count=2).dropna()
    owt = data.outcomes_without_trades()
    owt = owt[owt["game_key"].isin(g["game_key"])]
    priced = close_raw["game_key"].nunique()
    checks = [
        ("Games in filter", f"{len(g):,}", "Games in dim_game for the selected seasons and game type."),
        ("Finished games with no closing checkpoint", f"{len(set(played['game_key']) - has_close):,}",
         "Games that should have a close price but don't."),
        ("Upcoming or unresolved games", f"{left_out.get('No result yet (unresolved or upcoming)', 0):,}",
         "Have a price but no result yet, so they can't be scored."),
        ("Closing prices with no trade behind them", f"{left_out.get('No price (no trade before the checkpoint)', 0):,}",
         "No trade happened before kickoff for at least one token."),
        ("Stale closing prices", f"{n_stale_close:,} of {priced:,} games ({n_stale_close / max(priced, 1):.1%})",
         "Last trade was too long before kickoff. " + ("Excluded." if f["exclude_stale"] else "Included.")),
        ("Close prices not summing to 100% (±2 pts)", f"{int((sums.sub(1).abs() > 0.02).sum()):,}",
         "Both tokens' prices should add to about 1.00 in a liquid market."),
        ("Outcome tokens with no trades", f"{int(owt['outcomes_no_trades'].sum()):,} of {int(owt['outcomes'].sum()):,}",
         "Tokens that exist in dim_outcome but never traded."),
        ("Games without sportsbook odds", f"{int(g['book_home_prob'].isna().sum()):,}",
         "Left out of the sportsbook comparisons only."),
    ]
    st.dataframe(pd.DataFrame(checks, columns=["Check", "Result", "What it means"]), hide_index=True)

ui.require(len(home) > 0, "No scored games match these filters.")

# ---------------------------------------------------------------- calibration
st.subheader("Are closing prices honest probabilities?")
cc = st.columns([2, 1])
side = cc[0].radio("Count each game from", ["Home team", "Pregame favorite"], horizontal=True,
                   help="The two tokens mirror each other, so each game is counted once.")
n_bins = cc[1].select_slider("Probability bins", [5, 10, 20], value=10)
one = home if side == "Home team" else favorites

edges = np.linspace(0, 1, n_bins + 1)
b = one.assign(bin=np.minimum((one["implied_prob"] * n_bins).astype(int), n_bins - 1))
cal = b.groupby("bin").agg(games=("is_winner", "size"), price=("implied_prob", "mean"),
                           won=("is_winner", "mean")).reset_index()
cal["lo"], cal["hi"] = metrics.wilson(cal["won"], cal["games"])
cal["range"] = [f"{edges[i]:.0%}–{edges[i + 1]:.0%}" for i in cal["bin"]]

fig = go.Figure()
fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", name="Perfect calibration",
                         line=dict(dash="dash", color=ui.MUTED), hoverinfo="skip"))
fig.add_trace(go.Scatter(
    x=cal["price"], y=cal["won"], mode="lines+markers", name="Polymarket at close",
    marker=dict(size=8 + 22 * np.sqrt(cal["games"] / cal["games"].max()), color=ui.POLY, line=dict(width=1, color="white")),
    line=dict(color=ui.POLY), customdata=np.stack([cal["range"], cal["games"]], axis=-1),
    error_y=dict(type="data", symmetric=False, array=cal["hi"] - cal["won"], arrayminus=cal["won"] - cal["lo"], width=0),
    hovertemplate="Bin %{customdata[0]}<br>Average price %{x:.1%}<br>Won %{y:.1%}<br>Games %{customdata[1]}<extra></extra>"))
fig.update_xaxes(title="Closing price (implied probability)", range=[0, 1], tickformat=".0%")
fig.update_yaxes(title="Actual win rate", range=[0, 1], tickformat=".0%")
st.plotly_chart(ui.layout(fig, 480))
st.caption(f"{len(one):,} games, each counted once from the {side.lower()}'s token. Marker size shows games per bin; "
           "bars are 95% confidence intervals, so small bins can sit off the diagonal by chance.")

# ---------------------------------------------------------------- Polymarket vs sportsbook
st.subheader("Is Polymarket better than the sportsbooks?")
hb = home.dropna(subset=["book_home_prob"]).copy()
ui.require(len(hb) > 0, "No games in this filter have sportsbook odds to compare against.")
hb["poly_err"] = (hb["implied_prob"] - hb["is_winner"]) ** 2
hb["book_err"] = (hb["book_home_prob"] - hb["is_winner"]) ** 2
poly_b, book_b = hb["poly_err"].mean(), hb["book_err"].mean()

left, right = st.columns([1, 2])
with left:
    bars = pd.DataFrame({"Source": ["Polymarket", "Sportsbook (no-vig)", "Coin flip"],
                         "Brier": [poly_b, book_b, 0.25], "color": [ui.POLY, ui.BOOK, ui.MUTED]})
    fb = go.Figure(go.Bar(x=bars["Brier"], y=bars["Source"], orientation="h", marker_color=bars["color"],
                          text=bars["Brier"].map("{:.3f}".format), textposition="outside"))
    fb.update_xaxes(range=[0, 0.29], title="Brier score (lower is better)")
    fb.update_yaxes(autorange="reversed")
    st.plotly_chart(ui.layout(fb, 260))
    closer = (hb["poly_err"] < hb["book_err"]).mean()
    st.metric("Games where Polymarket was closer", f"{closer:.0%}", help="Share of games where Polymarket's "
              "closing price ended nearer the actual result than the sportsbook's no-vig line.")
    st.caption(f"Same {len(hb):,} games for both sources. Sportsbook lines are converted to probabilities "
               "with the bookmaker's margin removed.")

with right:
    n_label = st.slider("Label the biggest disagreements", 0, 15, 6)
    hb["gap"] = hb["implied_prob"] - hb["book_home_prob"]
    hb["result"] = np.where(hb["is_winner"] == 1, "Home won", "Home lost")
    hb["score"] = hb["away_code"] + " " + hb["away_score"].fillna(0).astype(int).astype(str) + ", " + \
                  hb["home_code"] + " " + hb["home_score"].fillna(0).astype(int).astype(str)
    fs = go.Figure()
    fs.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", line=dict(dash="dash", color=ui.MUTED),
                            showlegend=False, hoverinfo="skip"))
    for res, color in [("Home won", ui.POLY), ("Home lost", ui.ACCENT)]:
        d = hb[hb["result"] == res]
        fs.add_trace(go.Scatter(
            x=d["book_home_prob"], y=d["implied_prob"], mode="markers", name=res,
            marker=dict(color=color, size=7, opacity=0.75),
            customdata=np.stack([d["game_id"], d["score"]], axis=-1),
            hovertemplate="%{customdata[0]}<br>Sportsbook %{x:.1%}<br>Polymarket %{y:.1%}<br>%{customdata[1]}<extra></extra>"))
    top = hb.reindex(hb["gap"].abs().sort_values(ascending=False).index).head(n_label)
    for r in top.itertuples():
        fs.add_annotation(x=r.book_home_prob, y=r.implied_prob, text=f"{r.label} {r.season}", showarrow=True,
                          arrowhead=0, ax=25, ay=-20, font=dict(size=11))
    fs.update_xaxes(title="Sportsbook home win probability", range=[0, 1], tickformat=".0%")
    fs.update_yaxes(title="Polymarket home win probability (close)", range=[0, 1], tickformat=".0%")
    st.plotly_chart(ui.layout(fs, 440))

if n_label:
    top = top.assign(right=np.where(top["poly_err"] < top["book_err"], "Polymarket", "Sportsbook"))
    st.write(f"Among the {len(top)} biggest disagreements, Polymarket was closer to the result "
             f"in **{(top['right'] == 'Polymarket').sum()}**.")
    st.dataframe(pd.DataFrame({
        "Game": top["game_id"], "Polymarket (home)": top["implied_prob"].map("{:.0%}".format),
        "Sportsbook (home)": top["book_home_prob"].map("{:.0%}".format),
        "Gap": (top["gap"] * 100).map("{:+.0f} pts".format), "Final": top["score"], "Closer": top["right"]}),
        hide_index=True)

# ---------------------------------------------------------------- upsets
st.subheader("Which results surprised the market most?")
names = data.teams().set_index("team_key")["team_code"]
w = both[both["is_winner"] == 1].copy()
w["winner"] = w["team_key"].map(names)
w["book_winner"] = np.where(w["is_home_team"] == 1, w["book_home_prob"], 1 - w["book_home_prob"])
w["score"] = w["away_code"] + " " + w["away_score"].fillna(0).astype(int).astype(str) + ", " + \
             w["home_code"] + " " + w["home_score"].fillna(0).astype(int).astype(str)
w = w.sort_values("implied_prob").head(15)
st.dataframe(pd.DataFrame({
    "Season": w["season"], "Week": w["week"], "Game": w["label"], "Winner": w["winner"],
    "Winner's close price": w["implied_prob"].map("{:.0%}".format),
    "Sportsbook (winner)": w["book_winner"].map(lambda v: "–" if pd.isna(v) else f"{v:.0%}"),
    "Final": w["score"]}), hide_index=True)

# ---------------------------------------------------------------- where the market is sharpest
st.subheader("Where is the market sharpest?")
s_games = games_all[games_all["season"].isin(f["seasons"])]
sp, _ = data.complete_pairs(cp[(cp["checkpoint_label"] == "close") & cp["game_key"].isin(s_games["game_key"])])
if f["exclude_stale"]:
    sp = data.drop_stale(sp)
sp = sp[sp["is_home_team"] == 1].merge(s_games, on="game_key")
sp["book_err"] = (sp["book_home_prob"] - sp["is_winner"]) ** 2
sp["fav_prob"] = np.maximum(sp["implied_prob"], 1 - sp["implied_prob"])
sp["fav_bin"] = pd.cut(sp["fav_prob"], [0.5, 0.6, 0.7, 0.8, 1.0], include_lowest=True,
                       labels=["50–60%", "60–70%", "70–80%", "80%+"])
sp["type"] = np.where(sp["is_playoff"] == 1, "Playoffs", "Regular season")

def split_chart(col, order):
    t = sp.groupby(col, observed=True).agg(n=("brier_score", "size"), poly=("brier_score", "mean"),
                                           book=("book_err", "mean")).reindex(order).dropna(subset=["n"])
    fig = go.Figure([
        go.Bar(name="Polymarket", x=t.index.astype(str), y=t["poly"], marker_color=ui.POLY,
               text=[f"n={int(n)}" for n in t["n"]], textposition="outside"),
        go.Bar(name="Sportsbook", x=t.index.astype(str), y=t["book"], marker_color=ui.BOOK)])
    fig.update_yaxes(title="Brier score (lower is better)", range=[0, 0.3])
    return ui.layout(fig, 340, barmode="group")

l2, r2 = st.columns(2)
with l2:
    st.plotly_chart(split_chart("type", ["Regular season", "Playoffs"]))
    st.caption("Uses the selected seasons with both game types, so the two can be compared.")
with r2:
    st.plotly_chart(split_chart("fav_bin", ["50–60%", "60–70%", "70–80%", "80%+"]))
    st.caption("Brier naturally falls as favorites get bigger, so compare the two sources within a bin, not across bins.")

if left_out:
    with st.expander("Games left out because of missing values"):
        st.dataframe(pd.DataFrame(list(left_out.items()), columns=["Reason", "Games"]), hide_index=True)
ui.source("fact_checkpoint_price (close), dim_outcome, dim_game (moneylines), dim_team, fact_trade, fact_outcome_result.")
