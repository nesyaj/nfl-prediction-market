"""Traders and bots: who participates, how concentrated the money is, and how much looks automated."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from lib import data, metrics, ui

f = ui.filters()
ui.require(len(f["seasons"]) > 0, "Pick at least one season in the sidebar.")

st.title("Traders and bots")
w = data.wallet_profiles(f["seasons"], ui.playoff_clause(f))
ui.require(len(w) > 0, "No trades match these filters.")

# ---------------------------------------------------------------- concentration
st.subheader("Is participation broad or whale-driven?")
x, y, gini = metrics.lorenz(w["volume_usd"])
left, right = st.columns([2, 1])
with left:
    step = max(1, len(x) // 400)  # thin the curve for plotting
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", name="Equal share", line=dict(dash="dash", color=ui.MUTED)))
    fig.add_trace(go.Scatter(x=x[::step], y=y[::step], mode="lines", name="Actual", fill="tozeroy",
                             line=dict(color=ui.POLY, width=3),
                             hovertemplate="Smallest %{x:.0%} of wallets traded %{y:.1%} of volume<extra></extra>"))
    fig.update_xaxes(title="Wallets, smallest to largest", tickformat=".0%")
    fig.update_yaxes(title="Cumulative share of volume", tickformat=".0%")
    st.plotly_chart(ui.layout(fig, 380))
with right:
    st.metric("Gini coefficient", f"{gini:.2f}", help="0 means every wallet traded the same amount; 1 means one wallet traded everything.")
    st.metric("Top 1% of wallets", f"{metrics.top_share(w['volume_usd'], 0.01):.0%} of volume")
    st.metric("Top 10% of wallets", f"{metrics.top_share(w['volume_usd'], 0.10):.0%} of volume")
    st.metric("Wallets", f"{len(w):,}")

# ---------------------------------------------------------------- participation
st.subheader("Are traders one-time visitors or regulars?")
l2, r2 = st.columns(2)
with l2:
    edges, names = [0, 1, 2, 5, 10, 25, 50, np.inf], ["1", "2", "3–5", "6–10", "11–25", "26–50", "51+"]
    w["games_bin"] = pd.cut(w["games"], edges, labels=names)
    gb = w.groupby("games_bin", observed=False).agg(wallets=("wallet_key", "size"), volume=("volume_usd", "sum"))
    gb = gb / gb.sum()
    fg = go.Figure([go.Bar(name="Share of wallets", x=names, y=gb["wallets"], marker_color=ui.BOOK),
                    go.Bar(name="Share of volume", x=names, y=gb["volume"], marker_color=ui.POLY)])
    fg.update_xaxes(title="Games traded per wallet")
    fg.update_yaxes(tickformat=".0%")
    st.plotly_chart(ui.layout(fg, 360, barmode="group"))
with r2:
    ww = data.weekly_wallets()
    ww = ww[ww["season"].isin(f["seasons"])]
    ww["returning"] = (ww["active_wallets"] - ww["new_wallets"]).clip(lower=0)
    fn = go.Figure([go.Bar(name="New wallets", x=ww["week_start"], y=ww["new_wallets"], marker_color=ui.ACCENT),
                    go.Bar(name="Returning wallets", x=ww["week_start"], y=ww["returning"], marker_color=ui.POLY)])
    fn.update_yaxes(title="Wallets trading that week")
    st.plotly_chart(ui.layout(fn, 360, barmode="stack"))
st.caption("A new wallet is one whose first trade in the data falls in that week (dim_wallet.first_seen_utc). "
           "Weekly counts ignore the game-type filter.")

# ---------------------------------------------------------------- bots
st.subheader("How much activity looks automated?")
st.write("No label in the data says which wallets are bots, so this uses a transparent rule you can adjust. "
         "The signal is **rapid game-hopping**: trades on a different game within a few seconds of the previous "
         "trade, which a person clicking through the site rarely does over and over.")
c = st.columns(4)
min_trades = c[0].number_input("Minimum trades", 5, 1000, 20, step=5)
win = c[1].select_slider("Hop window (seconds)", [5, 10, 30], value=10)
min_hop = c[2].slider("Minimum share of trades that are hops", 0.05, 0.95, 0.30, 0.05)
tiny = c[3].toggle("Also require mostly tiny trades (≤ $5)", value=False)

w["hop_share"] = w[f"hop_{win}"] / w["trades"]
w["tiny_share"] = w["size_le_5"] / w["trades"]
rule = (w["trades"] >= min_trades) & (w["hop_share"] >= min_hop)
if tiny:
    rule &= w["tiny_share"] >= 0.5
w["likely_bot"] = rule

m = st.columns(3)
m[0].metric("Wallets flagged", f"{int(rule.sum()):,}", f"{rule.mean():.1%} of wallets", delta_color="off")
m[1].metric("Their share of trades", f"{w.loc[rule, 'trades'].sum() / w['trades'].sum():.1%}")
m[2].metric("Their share of volume", f"{w.loc[rule, 'volume_usd'].sum() / w['volume_usd'].sum():.1%}")

l3, r3 = st.columns(2)
with l3:
    fb = go.Figure()
    for flag, color, name in [(False, ui.MUTED, "Not flagged"), (True, ui.ACCENT, "Likely automated")]:
        d = w[w["likely_bot"] == flag]
        d = d.sample(min(len(d), 3000), random_state=1) if len(d) > 3000 else d
        fb.add_trace(go.Scattergl(x=d["trades"], y=d["hop_share"], mode="markers", name=name,
                                  marker=dict(color=color, size=6, opacity=0.6), customdata=d["proxy_wallet"],
                                  hovertemplate="%{customdata}<br>%{x} trades<br>%{y:.0%} hops<extra></extra>"))
    fb.add_hline(y=min_hop, line=dict(dash="dash", color=ui.ACCENT))
    fb.add_vline(x=min_trades, line=dict(dash="dash", color=ui.ACCENT))
    fb.update_xaxes(type="log", title="Trades (log scale)")
    fb.update_yaxes(title=f"Share of trades that hop games within {win}s", tickformat=".0%", range=[0, 1])
    st.plotly_chart(ui.layout(fb, 380))
with r3:
    grid = np.arange(0.05, 0.96, 0.05)
    base_rule = w["trades"] >= min_trades
    if tiny:
        base_rule &= w["tiny_share"] >= 0.5
    sens = [w.loc[base_rule & (w["hop_share"] >= t), "volume_usd"].sum() / w["volume_usd"].sum() for t in grid]
    fs = go.Figure(go.Scatter(x=grid, y=sens, mode="lines+markers", line=dict(color=ui.ACCENT, width=3),
                              hovertemplate="Cutoff %{x:.0%}: %{y:.1%} of volume flagged<extra></extra>"))
    fs.add_vline(x=min_hop, line=dict(dash="dash", color=ui.MUTED))
    fs.update_xaxes(title="Hop-share cutoff", tickformat=".0%")
    fs.update_yaxes(title="Share of volume flagged", tickformat=".0%", rangemode="tozero")
    st.plotly_chart(ui.layout(fs, 380))
st.caption("Left: each dot is a wallet; flagged wallets sit above and right of the dashed cutoffs. Right: how the "
           "answer changes with the cutoff. A flat stretch means the result doesn't hinge on the exact threshold.")

with st.expander("Check the flagged wallets yourself"):
    st.write("Open a few profiles and look at their trade history. If most look automated, the rule is doing its job; "
             "if not, tighten the cutoffs.")
    top = w[w["likely_bot"]].sort_values("trades", ascending=False).head(25)
    st.dataframe(pd.DataFrame({
        "Wallet": top["proxy_wallet"], "Profile": "https://polymarket.com/profile/" + top["proxy_wallet"],
        "Trades": top["trades"].astype(int), "Games": top["games"].astype(int),
        "Average trade": top["avg_notional"].map(ui.usd), "Hop share": top["hop_share"].map("{:.0%}".format),
        "Trades ≤ $5": top["tiny_share"].map("{:.0%}".format)}),
        hide_index=True, column_config={"Profile": st.column_config.LinkColumn("Profile", display_text="Open")})

# ---------------------------------------------------------------- profit
st.subheader("Who trades well?")
st.write("Approximate profit: buys earn (settlement − price) × shares, sells earn (price − settlement) × shares. "
         "Fees, and shares created or redeemed outside trades, aren't counted.")
pnl = data.wallet_season_pnl()
pnl = pnl[pnl["season"].isin(f["seasons"])]
ui.require(len(pnl) > 0, "No settled trades in these seasons.")
c = st.columns(2)
season = c[0].selectbox("Rank wallets on season", sorted(pnl["season"].unique().astype(int), reverse=True))
min_vol = c[1].number_input("Minimum volume in that season (USD)", 0, 1_000_000, 5000, step=1000,
                            help="Filters out wallets with a few lucky trades, which can show huge returns.")
s = pnl[(pnl["season"] == season) & (pnl["volume_usd"] >= min_vol)].copy()
s["roi"] = s["pnl_usd"] / s["volume_usd"]
s = s.merge(w[["wallet_key", "likely_bot"]], on="wallet_key", how="left")
board = s.sort_values("pnl_usd", ascending=False).head(25)
st.dataframe(pd.DataFrame({
    "Wallet": board["proxy_wallet"], "Approx. profit": board["pnl_usd"].map(ui.usd),
    "Volume": board["volume_usd"].map(ui.usd), "Return on volume": board["roi"].map("{:+.1%}".format),
    "Trades": board["trades"].astype(int), "Games": board["games"].astype(int),
    "Likely automated": board["likely_bot"].map({True: "Yes", False: "No"}).fillna("–")}), hide_index=True)

nxt = pnl[pnl["season"] == season + 1]
if len(nxt):
    top_n = st.slider("Test the top wallets on the next season", 10, 200, 50, step=10)
    leaders = set(s.sort_values("pnl_usd", ascending=False).head(top_n)["wallet_key"])
    nx = nxt.assign(group=np.where(nxt["wallet_key"].isin(leaders), f"Top {top_n} from {season}", "Everyone else"))
    out = nx.groupby("group").agg(pnl=("pnl_usd", "sum"), vol=("volume_usd", "sum"), wallets=("wallet_key", "size"))
    out["roi"] = out["pnl"] / out["vol"]
    ft = go.Figure(go.Bar(x=out.index, y=out["roi"], marker_color=[ui.POLY if "Top" in i else ui.MUTED for i in out.index],
                          text=[f"{r:+.1%} ({int(n)} wallets)" for r, n in zip(out["roi"], out["wallets"])], textposition="outside"))
    ft.update_yaxes(title=f"Return on volume in {season + 1}", tickformat=".1%")
    st.plotly_chart(ui.layout(ft, 320))
    st.caption(f"Ranking on {season} and measuring on {season + 1} checks whether skill persists. If the top group "
               "does no better than everyone else, last season's leaderboard was mostly luck.")
else:
    st.caption(f"No {season + 1} data is in this filter, so the out-of-season test is hidden. Pick an earlier season to run it.")
ui.source("fact_trade, dim_wallet, dim_outcome (settlement_price), dim_game.")
