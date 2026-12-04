"""Network analysis: who trades which NFL markets (Neo4j), how concentrated and specialized that activity is,
which traders and teams overlap, and how participation changes through the season."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from lib import graph, ui
from lib import network_metrics as nm

st.title("Network analysis")
st.write("Every trade links a trader to a game's betting market. Put all those links together and you get a "
         "network: who bet on which games, how much of the action comes from a few traders, which traders keep "
         "showing up in the same games, and which teams draw the same crowd.")

if not graph.configured():
    st.info("The trader network isn't connected. Add a [connections.neo4j] block to .streamlit/secrets.toml "
            "(see secrets.toml.example) or set the NEO4J_URI, NEO4J_USERNAME, and NEO4J_PASSWORD environment "
            "variables. The other pages don't need it.")
    st.stop()

try:
    cov = graph.coverage().iloc[0]
except Exception as err:
    st.error("Couldn't reach the Neo4j trader network. Check the Neo4j settings, and that the AuraDB instance "
             "isn't paused (AuraDB Free pauses after a few days without use; resume it in the Aura console).")
    st.code(str(err))
    st.stop()

N_GAMES = int(cov["games"])
st.info(f"**Data coverage:** the trader network covers the {int(cov['season'])} regular season, weeks "
        f"{int(cov['first_week'])} to {int(cov['last_week'])}: {N_GAMES} games and {int(cov['traders']):,} traders. "
        "It hasn't been refreshed with later games, so its totals won't match the other pages. The sidebar "
        "filters don't apply here. Trades are recorded from the side that accepted an existing price (the "
        "\"taker\"), so some activity isn't counted. Nothing on this page measures profit or skill.")

WINDOWS = {"Before kickoff only": "pre", "All trades (before and during the game)": "all"}
window = WINDOWS[st.radio("Trades counted", list(WINDOWS), horizontal=True, key="net_window",
                          help="Before kickoff only counts a game for a trader only if they traded it before "
                               "kickoff, and counts only those trades. This is the default used in our research. "
                               "Every chart on the page follows this setting.")]
WIN_TEXT = "before kickoff" if window == "pre" else "before or during the game"


def explain(what: str, tells: str, why: str):
    """The three questions every chart answers, in the same order everywhere."""
    st.markdown(f"**What you're looking at:** {what}  \n**What it tells you:** {tells}  \n"
                f"**Why it can be useful:** {why}")


def game_label(r) -> str:
    return f"Wk {int(r['week'])}: {r['away']} at {r['home']}"


# ---------------------------------------------------------------- season-wide data (cached 10 minutes)
gm = graph.games()
gl = gm.set_index("game_id")
tm = graph.teams()
names = dict(zip(tm["team_code"], tm["team_name"]))
act = graph.trader_activity(window)
ui.require(len(act) > 0, "No trades in the network for this setting.")
tg = nm.with_teams(nm.explode(act), gm)          # traders with at least MIN_DEGREE games, one row per game
weekly = nm.weekly_trends(graph.weekly_activity(window), act)
spec = nm.specialists(tg, graph.MIN_DEGREE)
by_games = act.sort_values(["games", "trades", "wallet"], ascending=[False, False, True])
team_games_total = pd.concat([gm["home"], gm["away"]]).value_counts()

# ---------------------------------------------------------------- headline findings, computed live
st.subheader("What the network shows")
conc = nm.concentration(act)
top1 = conc.iloc[0]
single = spec[spec["single_team"]]
heavy = by_games.head(max(graph.TRADER_LIMITS))
pairs_heavy = nm.pair_overlap(tg[tg["wallet"].isin(heavy["wallet"])])
best_pair = pairs_heavy.sort_values(["shared", "jaccard"], ascending=False).iloc[0] if len(pairs_heavy) else None
w_first, w_last = weekly.iloc[0], weekly.iloc[-1]
tpg_change = w_last["trades_per_game"] / w_first["trades_per_game"] - 1 if w_first["trades_per_game"] else np.nan

c = st.columns(4)
if len(single):
    s0 = single.iloc[0]
    c[0].metric("Team specialization", f"{int(s0['team_games'])} {s0['team']} games",
                help="The trader with the most games who traded only one team's games.")
    c[0].caption(f"One trader ({graph.short(s0['wallet'])}) traded only {names.get(s0['team'], s0['team'])} games: "
                 f"{int(s0['team_games'])} of the team's {int(team_games_total.get(s0['team'], 0))}. "
                 f"{len(single)} traders with {graph.MIN_DEGREE}+ games stuck to a single team.")
else:
    c[0].metric("Team specialization", "None")
    c[0].caption(f"No trader with {graph.MIN_DEGREE}+ games stuck to a single team.")
c[1].metric("Trader concentration", f"{top1['trades_by_trades']:.1%} of trades",
            help="Share of all trades placed by the top 1% of traders, ranked by number of trades.")
c[1].caption(f"The top 1% of traders ({int(top1['traders']):,} of {len(act):,}) placed "
             f"{top1['trades_by_trades']:.1%} of trades {WIN_TEXT}. Ranked by games traded instead, the top 1% "
             f"placed {top1['trades_by_games']:.1%}.")
if best_pair is not None:
    c[2].metric("Behavioral alignment", f"{int(best_pair['shared'])} shared games",
                help=f"Closest pair among the {len(heavy)} traders with the most games.")
    c[2].caption(f"Two traders bet on {int(best_pair['shared'])} of the same games out of {N_GAMES} "
                 f"(they traded {int(best_pair['d_a'])} and {int(best_pair['d_b'])}).")
c[3].metric("Market evolution", f"{tpg_change:+.0%} trades per game",
            help="Trades per game in the last week compared with the first week.")
c[3].caption(f"Week {int(w_first['week'])}: {w_first['trades_per_game']:,.0f} trades per game. Week "
             f"{int(w_last['week'])}: {w_last['trades_per_game']:,.0f}.")

with st.expander("Observed patterns versus untested ideas"):
    st.markdown(
        "**Observed in the data (what this page shows):** which games each trader bet on, how many trades and "
        "dollars they placed, how concentrated activity is, how often traders and teams overlap, and how "
        "participation changes week to week.\n\n"
        "**Not tested here (hypotheses only):** whether any trader has an information edge, whether fans bet "
        "emotionally on their own team, whether any group of traders is profitable, whether traders coordinate, "
        "and whether any of these patterns create a market inefficiency. A pattern on this page can be a reason to "
        "look closer; it is not evidence for any of these ideas on its own, and nothing here is a trading "
        "recommendation.")

# ---------------------------------------------------------------- how the network fits together
KINDS = {  # legend order, color, marker
    "Trader": (ui.LIGHT, "circle"),
    "Market": (ui.BLUE, "circle"),
    "Game": (ui.BOOK, "diamond"),
    "Team": ("#FFFFFF", "square"),
    "Week": (ui.MUTED, "square"),
}
SIZES = {"Trader": 13, "Market": 17, "Game": 17, "Team": 20, "Week": 20}


def draw_schema(nodes: dict, edges: set, height: int, edge_labels: list):
    """The small left-to-right picture of the graph model."""
    cols = sorted({n["col"] for n in nodes.values()})
    y = {}
    for c_ in cols:
        ids = [k for k, n in nodes.items() if n["col"] == c_]
        y.update(zip(ids, [0.5] if len(ids) == 1 else [1 - j / (len(ids) - 1) for j in range(len(ids))]))
    x = {k: cols.index(n["col"]) for k, n in nodes.items()}
    fig = go.Figure()
    ex, ey = [], []
    for a, b in edges:
        ex += [x[a], x[b], None]
        ey += [y[a], y[b], None]
    fig.add_trace(go.Scatter(x=ex, y=ey, mode="lines", line=dict(color="#3A4670", width=1),
                             hoverinfo="skip", showlegend=False))
    last = len(cols) - 1
    for kind, (color, symbol) in KINDS.items():
        ids = [k for k, n in nodes.items() if n["kind"] == kind]
        if ids:
            pos = ["middle left" if x[k] == 0 else "middle right" if x[k] == last else "top center" for k in ids]
            fig.add_trace(go.Scatter(
                x=[x[k] for k in ids], y=[y[k] for k in ids], mode="markers+text", name=kind,
                text=[nodes[k]["label"] for k in ids], textposition=pos, textfont=dict(size=11, color=ui.TEXT),
                hoverinfo="text", marker=dict(color=color, symbol=symbol, size=SIZES[kind],
                                              line=dict(color=ui.PANEL, width=1))))
    for lx, ly, text in edge_labels:
        fig.add_annotation(x=lx, y=ly, text=text, showarrow=False, font=dict(color=ui.SUBTEXT, size=11))
    fig = ui.layout(fig, height)
    fig.update_xaxes(visible=False, range=[-0.9, last + 0.9])
    fig.update_yaxes(visible=False, range=[-0.08, 1.15])
    st.plotly_chart(fig)


st.subheader("How the network fits together")
n_weeks = int(cov["last_week"]) - int(cov["first_week"]) + 1
draw_schema({"T": {"label": f"Traders ({int(cov['traders']):,})", "kind": "Trader", "col": 0},
             "M": {"label": f"Markets ({int(cov['markets']):,})", "kind": "Market", "col": 1},
             "G": {"label": f"Games ({N_GAMES:,})", "kind": "Game", "col": 2},
             "W": {"label": f"Weeks ({n_weeks})", "kind": "Week", "col": 3},
             "H": {"label": "Teams", "kind": "Team", "col": 3}},
            {("T", "M"), ("M", "G"), ("G", "W"), ("G", "H")}, 300,
            [(0.5, 0.56, "traded in"), (1.5, 0.56, "decides"), (2.5, 0.9, "played in"), (2.5, 0.1, "home / away")])
c = st.columns(4)
c[0].markdown("**Trader**: one wallet on Polymarket. Wallets are anonymous, so we show a short ID.")
c[1].markdown("**Market**: the betting market on who wins one game. Each game has exactly one, so the "
              "pictures below draw a game and its market as one dot.")
c[2].markdown("**Game**: one NFL game, linked to its week and its home and away teams.")
c[3].markdown(f"**Links**: {int(cov['links']):,} trader-to-market links, one for each trader in each market "
              "they traded.")
with st.expander("How to read the pictures and measures on this page"):
    st.markdown(f"""
- **Dots (nodes)** are traders, games, or teams. A bigger dot means more activity: more trades for a trader,
  more traders for a game or team.
- **Lines (links)** in the explorer join a trader to a game they bet on; thicker lines mean more trades. In the
  trader-to-trader and team-to-team pictures, a line means two traders (or two teams' crowds) overlap, and
  thicker means stronger overlap.
- **Shared games**: games both traders bet on. It doesn't mean they traded with each other or worked together.
- **Overlap score**: shared games divided by all the games either trader bet on. 100% means exactly the same
  games. Busy traders overlap a lot simply because they bet on most games.
- **Compared with expected**: the team picture compares shared traders with what you'd expect if every trader
  picked their games at random, given how many games they trade and how popular each team is. 1.00 means
  "about what you'd expect"; 1.20 means 20% more shared traders than expected.
- **Team-focused trader**: someone with at least {graph.MIN_DEGREE} games where at least 75% of their games
  involved one team. A team plays at most once a week, so this means following one team week after week.
- **Coverage**: {int(cov['season'])} regular season, weeks {int(cov['first_week'])} to {int(cov['last_week'])},
  taker trades only. "Before kickoff only" uses each trader's pregame trades; "All trades" adds in-game trades.
""")

# ---------------------------------------------------------------- network explorer
TRADER_COLORS = {"main": ui.LIGHT, "alt": ui.ACCENT, "pick": "#FFFFFF"}


def _text_side(p) -> str:
    """Put a label on the outside of its dot so labels on a ring don't sit on top of the lines."""
    if p[1] > 0.35:
        return "top center"
    if p[1] < -0.35:
        return "bottom center"
    return "middle left" if p[0] < 0 else "middle right"


def draw_network(nodes: list, edges: list, pos: np.ndarray, height: int = 620, legend: dict | None = None):
    """nodes: [{id, kind, label, hover, size, group}], edges: [{a, b, width, hover}], pos aligned with nodes.
    Only game and team dots carry text; every number lives in the hover text."""
    ix = {n["id"]: i for i, n in enumerate(nodes)}
    fig = go.Figure()
    widths = np.array([e["width"] for e in edges]) if edges else np.array([])
    if len(widths):
        cuts = np.quantile(widths, [0.5, 0.8, 0.95]) if len(widths) > 3 else [np.inf] * 3
        level = np.searchsorted(cuts, widths, side="right")
        for lv, (lw, op) in enumerate([(0.5, 0.14), (1.1, 0.28), (2.2, 0.5), (3.6, 0.75)]):
            ex, ey = [], []
            for e, l_ in zip(edges, level):
                if l_ == lv:
                    a, b = pos[ix[e["a"]]], pos[ix[e["b"]]]
                    ex += [a[0], b[0], None]
                    ey += [a[1], b[1], None]
            if ex:
                fig.add_trace(go.Scatter(x=ex, y=ey, mode="lines", hoverinfo="skip", showlegend=False,
                                         line=dict(color=f"rgba(138,180,248,{op})", width=lw)))
        mids = np.array([(pos[ix[e["a"]]] + pos[ix[e["b"]]]) / 2 for e in edges])
        fig.add_trace(go.Scatter(x=mids[:, 0], y=mids[:, 1], mode="markers", showlegend=False,
                                 marker=dict(size=7, color="rgba(0,0,0,0)"),
                                 hovertext=[e["hover"] for e in edges], hoverinfo="text"))
    groups = legend or {}
    for kind in ["Team", "Game", "Trader"]:
        for grp in sorted({n.get("group", kind) for n in nodes if n["kind"] == kind}):
            sel = [i for i, n in enumerate(nodes) if n["kind"] == kind and n.get("group", kind) == grp]
            name, color = groups.get(grp, (grp, KINDS.get(kind, (ui.LIGHT,))[0]))
            symbol = KINDS[kind][1]
            labelled = kind != "Trader" or grp == "pick"
            fig.add_trace(go.Scatter(
                x=pos[sel, 0], y=pos[sel, 1], mode="markers+text" if labelled else "markers", name=name,
                text=[nodes[i]["label"] for i in sel] if labelled else None,
                textposition=[_text_side(pos[i]) for i in sel],
                textfont=dict(size=10, color=ui.SUBTEXT),
                hovertext=[nodes[i]["hover"] for i in sel], hoverinfo="text",
                marker=dict(color=color, symbol=symbol, size=[nodes[i]["size"] for i in sel],
                            line=dict(color=ui.PANEL, width=1), opacity=0.95)))
    fig = ui.layout(fig, height)
    fig.update_xaxes(visible=False, range=[-1.2, 1.2])
    fig.update_yaxes(visible=False, range=[-1.15, 1.2])
    st.plotly_chart(fig)
    kinds = pd.Series([n["kind"] for n in nodes]).value_counts()
    parts = ", ".join(f"{int(kinds[k])} {k.lower()}{'s' if kinds[k] != 1 else ''}" for k in ["Trader", "Game", "Team"]
                      if k in kinds)
    st.caption(f"Showing **{len(nodes)} dots** ({parts}) and **{len(edges)} lines**. Hover over a dot or the middle "
               "of a line for its numbers.")


def trader_game_picture(rows: pd.DataFrame, anchors: list, anchor_hover: dict, trader_group, trader_hover,
                        legend: dict, focus_game: str | None = None):
    """Shared layout for the team and game views: games pinned on a ring (in week order), traders placed
    by the pull of the games they traded. Traders who bet on every game end up in the middle."""
    gs = game_stats.set_index("game_id")
    nodes = []
    for g_ in anchors:
        traders = int(gs.at[g_, "traders"]) if g_ in gs.index else 0
        nodes.append({"id": g_, "kind": "Game", "label": game_label(gl.loc[g_]).replace("Wk ", "W"), "hover": anchor_hover[g_], "traders": traders,
                      "group": "focus" if g_ == focus_game else "Game"})
    gsize = nm.scale([n["traders"] for n in nodes], 16, 34)
    for n, s_ in zip(nodes, gsize):
        n["size"] = float(s_)
    per = rows.groupby("wallet").agg(trades=("trades", "sum"), usd=("usd", "sum"), shown=("game_id", "nunique"),
                                     season_games=("season_games", "first"))
    tsize = nm.scale(per["trades"], 6, 22)
    for (w, r), s_ in zip(per.iterrows(), tsize):
        nodes.append({"id": w, "kind": "Trader", "label": graph.short(w), "size": float(s_),
                      "group": trader_group(w, r), "hover": trader_hover(w, r)})
    ix = {n["id"]: i for i, n in enumerate(nodes)}
    edges = [{"a": r["wallet"], "b": r["game_id"], "width": float(r["trades"]),
              "hover": f"{graph.short(r['wallet'])} on {nodes[ix[r['game_id']]]['label']}<br>"
                       f"{int(r['trades'])} trades, {ui.usd(r['usd'])}"} for r in rows.to_dict("records")]
    init = np.zeros((len(nodes), 2))
    ring = nm.circle(len(anchors))
    init[:len(anchors)] = ring
    rng = np.random.default_rng(11)
    init[len(anchors):] = rng.uniform(-0.6, 0.6, (len(nodes) - len(anchors), 2))
    pos = nm.spring_layout(len(nodes), [(ix[e["a"]], ix[e["b"]], e["width"]) for e in edges], init=init,
                           fixed=list(range(len(anchors))))
    draw_network(nodes, edges, pos, legend=legend)


def trader_trader_picture(wallets: list, links_per_trader: int, pick: str | None = None):
    """Trader-to-trader overlap: each trader is joined to the traders whose games overlap most with theirs."""
    sub = tg[tg["wallet"].isin(wallets)]
    pairs = nm.pair_overlap(sub)
    links = nm.top_links(pairs, "jaccard", links_per_trader)
    per = act.set_index("wallet").loc[[w for w in wallets if w in set(act["wallet"])]]
    nodes = [{"id": w, "kind": "Trader", "label": "Picked trader" if w == pick else graph.short(w),
              "group": "pick" if w == pick else "main",
              "hover": f"{w}<br>{int(r['games'])} games, {int(r['trades']):,} trades, {ui.usd(r['usd'])}<br>"
                       f"active in {int(r['weeks_active'])} weeks"} for w, r in per.iterrows()]
    sizes = nm.scale(per["trades"], 8, 28)
    for n, s_ in zip(nodes, sizes):
        n["size"] = float(s_)
    ix = {n["id"]: i for i, n in enumerate(nodes)}
    edges = [{"a": r["a"], "b": r["b"], "width": float(r["jaccard"]),
              "hover": f"{graph.short(r['a'])} and {graph.short(r['b'])}<br>{int(r['shared'])} shared games "
                       f"({int(r['d_a'])} and {int(r['d_b'])} in total)<br>overlap score {r['jaccard']:.0%}"}
             for r in links.to_dict("records")]
    pos = nm.spring_layout(len(nodes), [(ix[e["a"]], ix[e["b"]], e["width"]) for e in edges])
    draw_network(nodes, edges, pos, legend={"main": ("Trader", ui.LIGHT), "pick": ("Picked trader", "#FFFFFF")})
    return pairs


st.header("Network explorer")
st.write("Start from a team, a game, or a trader and see who is connected to it. Use the controls to show more "
         "traders; bigger pictures take a few seconds the first time and are then cached for 10 minutes.")
game_stats = graph.game_stats(window)
mode = st.radio("Start from", ["A team", "A game", "A trader", "The most active traders"], horizontal=True, key="net_mode")
c1, c2 = st.columns(2)
limit = c1.selectbox("Traders to show", graph.TRADER_LIMITS, index=1, key="net_limit")
RANK_LABELS = {"A team": {"games": "Games on this team", "trades": "Trades on this team",
                          "usd": "Dollars on this team"},
               "A game": {"games": "Games traded all season", "trades": "Trades on this game",
                          "usd": "Dollars on this game"}}

if mode == "A team":
    rank = c2.selectbox("Rank traders by", graph.RANKS, format_func=lambda r: RANK_LABELS[mode][r])
    team = st.selectbox("Team", list(names), format_func=lambda t: names[t])
    d = graph.team_traders(team, window, limit, rank)
    ui.require(len(d) > 0, "No traders on this team's games for this setting.")
    tgames = gm[(gm["home"] == team) | (gm["away"] == team)].sort_values("week")["game_id"].tolist()
    gs = game_stats.set_index("game_id")
    hover = {g_: f"{game_label(gl.loc[g_])}<br>{int(gs.at[g_, 'traders']):,} traders, "
                 f"{int(gs.at[g_, 'trades']):,} trades, {ui.usd(gs.at[g_, 'usd'])} in this market"
             if g_ in gs.index else game_label(gl.loc[g_]) for g_ in tgames}
    n_team = len(tgames)

    def focus_of(w, r):
        return "alt" if r["shown"] / max(r["season_games"], 1) >= 0.75 and r["season_games"] >= graph.MIN_DEGREE \
            else "main"

    trader_game_picture(
        d, tgames, hover, focus_of,
        lambda w, r: (f"{w}<br>{int(r['shown'])} of {n_team} {team} games, {int(r['season_games'])} games all "
                      f"season<br>{int(r['trades']):,} trades, {ui.usd(r['usd'])} on {team} games"),
        legend={"main": ("Trader who bets on many teams", ui.LIGHT),
                "alt": (f"Trader focused on {team} (75%+ of their games)", ui.ACCENT)})
    per = d.groupby("wallet").agg(shown=("game_id", "nunique"), season=("season_games", "first"))
    every = int((per["shown"] == n_team).sum())
    focused = int(((per["shown"] / per["season"] >= 0.75) & (per["season"] >= graph.MIN_DEGREE)).sum())
    explain(f"the {names[team]}'s {n_team} games on a ring, and the {len(per)} top traders on those games "
            f"(ranked by {RANK_LABELS[mode][rank].lower()}). Each trader is pulled toward the games they bet on, "
            "so traders in the middle bet on most of them.",
            f"{every} of these {len(per)} traders bet on every {team} game, and {focused} are focused on the "
            f"{names[team]} (75% or more of all their games). The rest also bet heavily on other teams.",
            "it separates a team's dedicated followers from broad traders who bet on everything, which matters "
            "when you think about who is setting this team's prices.")

elif mode == "A game":
    rank = c2.selectbox("Rank traders by", graph.RANKS, index=2, format_func=lambda r: RANK_LABELS[mode][r])
    cw, cg = st.columns([1, 3])
    week = cw.selectbox("Week", sorted(gm["week"].unique()))
    gw = gm[gm["week"] == week]
    opts = {r["game_id"]: f"{r['away']} at {r['home']}" for r in gw.to_dict("records")}
    gid = cg.selectbox("Game", list(opts), format_func=lambda k: opts[k], key=f"net_game_{week}")
    d = graph.game_traders(gid, window, limit, rank)
    ui.require(len(d) > 0, "No traders on this game for this setting.")
    slate = [gid] + [g_ for g_ in gw["game_id"] if g_ != gid and g_ in set(d["game_id"])]
    gs = game_stats.set_index("game_id")
    hover = {g_: f"{game_label(gl.loc[g_])}<br>{int(gs.at[g_, 'traders']):,} traders in this market, "
                 f"{int((d['game_id'] == g_).sum())} of the shown traders" for g_ in slate}
    trader_game_picture(
        d, slate, hover, lambda w, r: "alt" if r["shown"] > 1 else "main",
        lambda w, r: (f"{w}<br>{int(r['shown'])} games this week, {int(r['season_games'])} all season<br>"
                      f"{int(r['trades']):,} trades, {ui.usd(r['usd'])} this week"),
        legend={"main": ("Bet only this game this week", ui.LIGHT),
                "alt": ("Also bet other games this week", ui.ACCENT), "focus": ("Selected game", "#FFFFFF")},
        focus_game=gid)
    per = d.groupby("wallet")["game_id"].nunique()
    total = int(gs.at[gid, "traders"]) if gid in gs.index else len(per)
    explain(f"the {len(per)} top traders on {opts[gid]} (out of {total:,}), ranked by "
            f"{RANK_LABELS[mode][rank].lower()}, and the other week {week} games they also bet on.",
            f"{int((per > 1).sum())} of {len(per)} also bet on other games that week; on average they bet "
            f"{per.mean():.1f} games that week.",
            "if a game's biggest traders are mostly people betting the whole slate, its price reflects broad "
            "traders more than fans of these two teams.")

elif mode == "A trader":
    links = c2.selectbox("Lines per trader", [1, 2, 3, 5], index=2,
                         help="Each trader is joined to this many of the traders they overlap with most.")
    pick_opts = by_games.head(graph.PICK_LIST)
    opts = dict(zip(pick_opts["wallet"], pick_opts["games"]))
    cp, ct = st.columns(2)
    pick = cp.selectbox("Most active traders", list(opts), format_func=lambda w: f"{graph.short(w)}  ({opts[w]} games)")
    typed = ct.text_input("Or paste a wallet address", placeholder="0x…").strip().lower()
    wallet = typed or pick
    nb = graph.neighbours(wallet, window, k=limit)
    ui.require(len(nb) > 0, f"This trader has fewer than {graph.MIN_DEGREE} games here (or the address isn't in "
                            "the network), so there's no one to compare with.")
    trader_trader_picture([wallet] + nb["neighbour"].tolist(), links, pick=wallet)
    explain(f"the picked trader and the {len(nb)} traders whose games overlap most with theirs (research query "
            "C1). Lines join each trader to the ones they overlap with most; thicker lines mean more overlap.",
            f"the closest match shares {int(nb.iloc[0]['shared'])} games ({nb.iloc[0]['jaccard']:.0%} overlap). "
            "Tight clusters are traders who keep showing up in the same games.",
            "it shows who else is active in the same markets as a trader, which helps when judging whether a "
            "price move is one trader or a group with the same habits. Shared games don't mean they coordinate.")
    wn = graph.wallet_network(wallet, window)
    if len(wn):
        with st.expander(f"This trader's biggest games ({len(wn)} of {int(wn['total_markets'].iloc[0])})"):
            st.dataframe(pd.DataFrame({"Week": wn["week"].astype(int), "Game": wn["away"] + " at " + wn["home"],
                                       "Trades": wn["trades"].astype(int), "Dollars traded": wn["usd"].map(ui.usd)}),
                         hide_index=True, height=300)

else:
    links = c2.selectbox("Lines per trader", [1, 2, 3, 5], index=2,
                         help="Each trader is joined to this many of the traders they overlap with most.")
    top = by_games.head(limit)["wallet"].tolist()
    pairs = trader_trader_picture(top, links)
    hi = pairs.sort_values("jaccard", ascending=False).iloc[0] if len(pairs) else None
    explain(f"the {len(top)} traders who bet on the most games, joined to the traders they overlap with most.",
            (f"these traders cover most of the schedule, so they overlap heavily: the closest pair has a "
             f"{hi['jaccard']:.0%} overlap score ({int(hi['shared'])} shared games). Clusters show groups with "
             "near-identical game choices." if hi is not None else "No overlaps."),
            "the most active traders take part in most markets, so their habits shape prices across the season, "
            "not just in one game. Identical game choices could be one person with several wallets or automated "
            "strategies; this page can't tell which.")

# ---------------------------------------------------------------- concentration
st.header("Trader concentration")
st.subheader("How much of the action comes from a few traders?")
left, right = st.columns([3, 2])
with left:
    labels = [f"Top {f:.0%}" for f in conc["top"]]
    fc = go.Figure([
        go.Bar(name="Share of trades", x=labels, y=conc["trades_by_trades"], marker_color=ui.POLY,
               text=[f"{v:.0%}" for v in conc["trades_by_trades"]], textposition="outside",
               hovertemplate="%{x} of traders (by trades): %{y:.1%} of trades<extra></extra>"),
        go.Bar(name="Share of dollars", x=labels, y=conc["usd_by_usd"], marker_color=ui.ACCENT,
               text=[f"{v:.0%}" for v in conc["usd_by_usd"]], textposition="outside",
               hovertemplate="%{x} of traders (by dollars): %{y:.1%} of dollars<extra></extra>")])
    fc.update_yaxes(title="Share of the total", tickformat=".0%", range=[0, 1.12])
    st.plotly_chart(ui.layout(fc, 340, barmode="group"))
with right:
    st.metric("Traders in this setting", f"{len(act):,}")
    st.metric("Top 1% by dollars", f"{top1['usd_by_usd']:.0%} of dollars")
    one_game = (act["games"] == 1).mean()
    st.metric("Traded only one game", f"{one_game:.0%} of traders")
explain(f"the share of all trades (and all dollars) placed by the busiest 1%, 5%, and 10% of traders "
        f"{WIN_TEXT}. Each bar ranks traders by the thing it measures.",
        f"a small group places most of the trades: the top 1% ({int(top1['traders']):,} traders) placed "
        f"{top1['trades_by_trades']:.0%} of trades, and money is even more concentrated. Most traders "
        f"({one_game:.0%}) bet on a single game.",
        "when a few traders do most of the trading, prices can reflect a handful of opinions. That is an "
        "observation about who participates, not a claim that those traders are right or wrong.")
st.caption(f"Ranked by number of games instead of number of trades, the top 1% placed {top1['trades_by_games']:.1%} "
           "of trades (the measure used in our preliminary research). The Traders and bots page shows dollar "
           "concentration across all seasons from MySQL.")

# ---------------------------------------------------------------- team specialization and interconnectedness
st.header("Teams: specialists and shared crowds")
st.subheader("Do traders stick to one team?")
tf = nm.team_focus(tg, spec)
n_focus, n_cohort = int(spec["focused"].sum()), len(spec)
left, right = st.columns([3, 2])
with left:
    tfs = tf.sort_values(["focused", "traders"], ascending=[True, True])
    ff = go.Figure(go.Bar(x=tfs["focused"], y=tfs["team"], orientation="h", marker_color=ui.ACCENT,
                          customdata=np.c_[tfs["traders"], tfs["focused_share"] * 100, tfs["single_team"]],
                          hovertemplate="%{y}: %{x} focused traders (%{customdata[2]} only this team)<br>"
                                        "out of %{customdata[0]:,} traders who bet on them "
                                        "(%{customdata[1]:.1f}%)<extra></extra>"))
    ff.update_xaxes(title="Traders focused on this team", dtick=1)
    st.plotly_chart(ui.layout(ff, 620))
with right:
    st.metric("Team-focused traders", f"{n_focus:,} of {n_cohort:,}",
              help=f"Traders with at least {graph.MIN_DEGREE} games where 75%+ of their games involved one team.")
    st.metric("Share of traders", f"{n_focus / n_cohort:.1%}" if n_cohort else "–")
    fs = spec[spec["focused"]].head(12)
    st.markdown("**Most dedicated followers**")
    st.dataframe(pd.DataFrame({
        "Wallet": fs["wallet"].map(graph.short), "Team": fs["team"],
        "Team games": [f"{int(a)} of {int(team_games_total.get(t, 0))}" for a, t in zip(fs["team_games"], fs["team"])],
        "All games": fs["games"].astype(int), "Trades": fs["team_trades"].astype(int)}),
        hide_index=True, height=300)
explain(f"how many traders (with at least {graph.MIN_DEGREE} games) put 75% or more of their games on one team, "
        "by team, and the most dedicated of them.",
        f"team specialists exist but are rare: {n_focus} of {n_cohort:,} traders ({n_focus / max(n_cohort, 1):.1%}). "
        "Almost everyone who bets on several games spreads them across many teams.",
        "a team's market is mostly priced by broad traders, not by its own fans. Whether specialists know more "
        "about their team, or bet with their heart, isn't tested here.")

st.subheader("Which teams draw the same traders?")
pairs_t = nm.team_pairs(tg, graph.MIN_DEGREE)
c1, c2 = st.columns(2)
MEASURES = {"Compared with expected (adjusts for popularity and activity)": "vs_expected",
            "Raw overlap (share of traders in common)": "overlap"}
measure = MEASURES[c1.radio("Measure", list(MEASURES))]
per_team = c2.selectbox("Lines per team", [1, 2, 3], index=1)
links_t = nm.top_links(pairs_t, measure, per_team)
if measure == "vs_expected":
    links_t = links_t[links_t["vs_expected"] > 1]
# teams on a ring grouped by conference and division, so football structure is easy to see
order = tm.sort_values(["conference", "division", "team_code"])
tcodes = [t for t in order["team_code"] if t in set(tf["team"])]
tpos = nm.circle(len(tcodes))
reach = tf.set_index("team")
tnodes = [{"id": t, "kind": "Team", "label": t, "size": 0.0,
           "group": order.set_index("team_code").at[t, "conference"],
           "hover": f"{names.get(t, t)} ({order.set_index('team_code').at[t, 'division']})<br>"
                    f"{int(reach.at[t, 'traders']):,} traders bet on them<br>{int(reach.at[t, 'focused'])} focused "
                    "on this team"} for t in tcodes]
for n, s_ in zip(tnodes, nm.scale([reach.at[t, "traders"] for t in tcodes], 12, 30)):
    n["size"] = float(s_)
tedges = [{"a": r["a"], "b": r["b"], "width": float(r[measure]),
           "hover": f"{r['a']} and {r['b']}: {int(r['shared']):,} traders bet on both<br>"
                    f"expected about {r['expected']:,.0f} ({r['vs_expected']:.2f}x)<br>"
                    f"raw overlap {r['overlap']:.0%}; {int(r['h2h_games'])} head-to-head game(s) left out"}
          for r in links_t.to_dict("records")]
draw_network(tnodes, tedges, tpos, height=600,
             legend={"AFC": ("AFC team", "#FFFFFF"), "NFC": ("NFC team", ui.BOOK)})
if len(links_t):
    st.dataframe(pd.DataFrame({
        "Teams": links_t["a"] + " and " + links_t["b"], "Traders on both": links_t["shared"],
        "Expected": links_t["expected"].round(0).astype(int), "Compared with expected": links_t["vs_expected"].round(2),
        "Raw overlap": (links_t["overlap"] * 100).round(1).astype(str) + "%",
        "Head-to-head games left out": links_t["h2h_games"]}).head(15), hide_index=True)
spread = pairs_t["vs_expected"].describe()
explain("the 32 teams on a ring, grouped by conference and division. A line joins two teams when many of the "
        "same traders bet on both; each team keeps only its strongest lines. Games where the two teams played "
        "each other are left out for that pair, because everyone in that game would count for both.",
        f"once popularity and trader activity are accounted for, most team pairs share about as many traders as "
        f"expected (half fall between {pairs_t['vs_expected'].quantile(.25):.2f}x and "
        f"{pairs_t['vs_expected'].quantile(.75):.2f}x; the highest is {spread['max']:.2f}x). Switch to raw overlap "
        "and the most popular teams dominate instead.",
        "it shows whether a team's market is fed by its own crowd or by the same broad pool of traders as every "
        "other game. The adjustment doesn't remove schedule effects (teams playing in the same week or time slot), "
        "so treat small differences as noise.")

# ---------------------------------------------------------------- market evolution
st.header("Market evolution through the season")
st.subheader("Is participation growing or fading?")
fw = go.Figure([
    go.Bar(name="Returning traders", x=weekly["week"], y=weekly["returning_traders"], marker_color=ui.POLY,
           hovertemplate="Week %{x}: %{y:,} returning traders<extra></extra>"),
    go.Bar(name="New traders", x=weekly["week"], y=weekly["new_traders"], marker_color=ui.MUTED,
           hovertemplate="Week %{x}: %{y:,} first-time traders<extra></extra>"),
    go.Scatter(name="Trades per game", x=weekly["week"], y=weekly["trades_per_game"], yaxis="y2",
               mode="lines+markers", line=dict(color=ui.ACCENT, width=3),
               customdata=np.c_[weekly["games"], weekly["trades_per_trader"]],
               hovertemplate="Week %{x}: %{y:,.0f} trades per game (%{customdata[0]} games, "
                             "%{customdata[1]:.1f} trades per trader)<extra></extra>")])
fw = ui.layout(fw, 380, barmode="stack",
               yaxis2=dict(overlaying="y", side="right", title="Trades per game", showgrid=False,
                           tickfont=dict(color=ui.SUBTEXT), title_font=dict(color=ui.SUBTEXT), rangemode="tozero"))
fw.update_xaxes(title="Week", dtick=1)
fw.update_layout(yaxis_title="Traders that week")
fw.update_yaxes(automargin=True)
st.plotly_chart(fw)
new_late = weekly["new_traders"].iloc[-1] / max(weekly["traders"].iloc[-1], 1)
explain(f"for each week, how many traders bet {WIN_TEXT} (split into returning traders and first-timers), and "
        "the average number of trades per game (line).",
        f"trades per game went from {w_first['trades_per_game']:,.0f} in week {int(w_first['week'])} to "
        f"{w_last['trades_per_game']:,.0f} in week {int(w_last['week'])} ({tpg_change:+.0%}). Every week-1 "
        f"trader counts as new by definition; by week {int(w_last['week'])}, {new_late:.0%} of that week's traders "
        "were still trading here for the first time, so the market keeps drawing newcomers even as activity per "
        "game falls.",
        "a market with fewer trades per game can move on smaller orders. Why activity changed (opening-week "
        "excitement, fewer marquee matchups, traders moving elsewhere) isn't tested here.")

st.subheader("Do the most active traders keep coming back?")
hm_n = st.selectbox("Traders in the heatmap", graph.TRADER_LIMITS, index=1, key="hm_n")
hm_w = by_games.head(hm_n)["wallet"].tolist()
pres = nm.weekly_presence(tg, hm_w)
gpw = gm.groupby("week").size().reindex(pres.columns).fillna(0).astype(int)
share = pres / gpw.values
fh = go.Figure(go.Heatmap(
    z=share.values, x=[f"Wk {w}" for w in pres.columns], y=[graph.short(w) for w in pres.index],
    customdata=np.dstack([pres.values, np.broadcast_to(gpw.values, pres.shape)]),
    colorscale=[[0, ui.PANEL], [0.001, "#1B2A55"], [0.5, ui.BLUE], [1, ui.LIGHT]], zmin=0, zmax=1,
    colorbar=dict(title="Share of<br>that week's<br>games", tickformat=".0%"),
    hovertemplate="%{y}, %{x}: %{customdata[0]} of %{customdata[1]} games<extra></extra>", xgap=1, ygap=1))
fh = ui.layout(fh, max(320, 16 * len(pres) + 110))
fh.update_yaxes(autorange="reversed", tickfont=dict(size=9), automargin=True, showgrid=False)
fh.update_xaxes(side="top", automargin=True, showgrid=False)
st.plotly_chart(fh)
every_week = int((pres > 0).all(axis=1).sum())
star = pres.index[0]
traded, slate_total = int(pres.loc[star].sum()), int(gpw.sum())
share_star = traded / slate_total if slate_total else 0
msg = (f"The most active trader ({graph.short(star)}) bet on **{traded} of {slate_total} games ({share_star:.0%})** "
       f"and was active in {int((pres.loc[star] > 0).sum())} of {len(gpw)} weeks. ")
msg += ("Betting on nearly every game, every week, looks more like a systematic approach than a fan following "
        "favorite teams. It's a pattern worth noticing, not proof of a bot." if share_star >= 0.8
        else "Even the busiest trader skips some of the schedule.")
explain(f"one row per trader (the {len(pres)} with the most games), one column per week. Brighter cells mean they "
        "bet on more of that week's games; dark cells mean they sat the week out.",
        f"{every_week} of these {len(pres)} traders were active every single week. {msg}",
        "regulars who return every week are a steady part of the market; if they leave, liquidity can drop "
        "quickly. The heatmap shows participation only, not how well they did.")

# ---------------------------------------------------------------- trader intelligence
st.header("Trader intelligence")
st.write("Two closer looks: the busiest single games, and how one trader compares with the traders whose games "
         "overlap most with theirs.")

st.subheader("Which games drew the most traders?")
bg = game_stats.head(10).copy()
ui.require(len(bg) > 0, "No games in the network.")
bg["label"] = bg.apply(game_label, axis=1)
left, right = st.columns([3, 2])
with left:
    fb = go.Figure(go.Bar(x=bg["traders"], y=bg["label"], orientation="h", marker_color=ui.POLY,
                          customdata=np.c_[bg["trades"], bg["usd"] / 1e3],
                          hovertemplate="%{y}: %{x:,} traders, %{customdata[0]:,} trades, "
                                        "$%{customdata[1]:,.0f}k<extra></extra>"))
    fb.update_yaxes(autorange="reversed")
    fb.update_xaxes(title="Traders")
    st.plotly_chart(ui.layout(fb, 380))
with right:
    top = bg.iloc[0]
    tb = graph.busiest_game_top_traders(top["game_id"], window)
    st.markdown(f"**Heaviest traders on {top['label']}**")
    st.dataframe(pd.DataFrame({"Wallet": tb["wallet"].map(graph.short), "Trades": tb["trades"].astype(int),
                               "Dollars traded": tb["usd"].map(ui.usd)}), hide_index=True)
heavy5 = tb["trades"].sum() / top["trades"] if top["trades"] else 0
med = game_stats["traders"].median()
explain(f"the 10 games with the most traders {WIN_TEXT}, and the heaviest traders on the busiest one.",
        f"**{top['label']}** drew {int(top['traders']):,} traders (the typical game drew {med:,.0f}). Even there, "
        f"its 5 heaviest traders placed {heavy5:.0%} of its trades.",
        "a crowded market usually means more people are setting the price, so the odds reflect more opinions. A "
        "thin market can move on a handful of bets.")

st.subheader("Pick a trader to compare")
pick_opts = by_games.head(graph.PICK_LIST)
opts = dict(zip(pick_opts["wallet"], pick_opts["games"]))
c1, c2 = st.columns([1, 1])
me = c1.selectbox("Trader", list(opts), format_func=lambda w: f"{graph.short(w)}  ({opts[w]} games)",
                  key="ti_wallet")
typed = c2.text_input("Or paste a wallet address", placeholder="0x…", key="ti_typed").strip().lower()
me = typed or me
st.caption("Shared games mean two traders bet on the same game. It doesn't mean they traded with each other or "
           "worked together. Our trade records come from the side that accepted an existing price, so some "
           f"activity isn't counted. Only traders with at least {graph.MIN_DEGREE} games are compared.")

st.subheader("Which traders bet on the same games?")
nb = graph.neighbours(me, window)
ui.require(len(nb) > 0, f"This trader has fewer than {graph.MIN_DEGREE} games here, so there's no one to compare with.")
fn = go.Figure(go.Bar(x=nb["jaccard"], y=nb["neighbour"].map(graph.short), orientation="h", marker_color=ui.POLY,
                      customdata=nb[["shared", "d_o"]],
                      hovertemplate="%{y}: %{x:.0%} overlap<br>%{customdata[0]} shared games, "
                                    "%{customdata[1]} games in total<extra></extra>"))
fn.update_yaxes(autorange="reversed")
fn.update_xaxes(title="Overlap score", tickformat=".0%", range=[0, 1])
st.plotly_chart(ui.layout(fn, 300))
best = nb.iloc[0]
explain(f"the {len(nb)} traders whose games overlap most with this trader's (research query C1). The overlap score "
        "is shared games divided by all the games either trader bet on: 100% means exactly the same games.",
        f"the closest match, {graph.short(best['neighbour'])}, shares {int(best['shared'])} games for a "
        f"{best['jaccard']:.0%} overlap. High overlap is common among very active traders simply because they bet "
        "on most games, so it says more about coverage than about copying.",
        "it shows who moves in the same markets. In our research, most overlap beyond random game choice came from "
        "traders being active in the same weeks; about a quarter remained after accounting for activity, "
        "popularity, and timing.")

st.subheader("How closely do two traders line up?")
other = st.selectbox("Compare with", nb["neighbour"].tolist(), format_func=graph.short, key=f"ti_other_{me}")
ps = graph.pair_summary(me, other, window).iloc[0]
m = st.columns(4)
m[0].metric("Games, first trader", f"{int(ps['d_a'])}")
m[1].metric("Games, second trader", f"{int(ps['d_b'])}")
m[2].metric("Shared games", f"{int(ps['shared'])}")
m[3].metric("Overlap score", f"{ps['jaccard']:.0%}")
fp = go.Figure([go.Bar(name=f"Only {graph.short(me)}", y=[""], x=[ps["only_a"]], orientation="h", marker_color=ui.BOOK),
                go.Bar(name="Both", y=[""], x=[ps["shared"]], orientation="h", marker_color=ui.POLY),
                go.Bar(name=f"Only {graph.short(other)}", y=[""], x=[ps["only_b"]], orientation="h",
                       marker_color=ui.MUTED)])
fp.update_xaxes(title="Games")
st.plotly_chart(ui.layout(fp, 170, barmode="stack"))
pdl = graph.pair_detail(me, other, window)
if len(pdl):
    st.dataframe(pd.DataFrame({
        "Week": pdl["week"].astype(int), "Game": pdl["away_team"] + " at " + pdl["home_team"],
        "Traders in the market": pdl["n_m"].astype(int),
        "First trader: trades": pdl["a_trades"].astype(int), "Second trader: trades": pdl["b_trades"].astype(int),
        "First trader: first trade": pd.to_datetime(pdl["a_first_trade_utc"], utc=True).dt.strftime("%b %d %H:%M UTC"),
        "Second trader: first trade": pd.to_datetime(pdl["b_first_trade_utc"], utc=True).dt.strftime("%b %d %H:%M UTC"),
    }), hide_index=True, height=300)
explain("two traders side by side (research queries C2s and C2): the games only one of them bet on, the games "
        "both did, and each shared game with how crowded that market was.",
        "trade counts cover the whole game; the trades setting above decides which games count as shared. First "
        "trades minutes apart on many games are a stronger sign of similar habits than shared games alone.",
        "two traders landing on the same games, even at similar times, can simply reflect the same schedule and "
        "the same big matchups, so use it to ask questions, not to draw conclusions.")

ui.source("Neo4j trader network built from the gold layer (2026 regular season, weeks as loaded). Research queries: "
          "graph/cypher/ C1, C2s, C2. Team overlap, concentration, and weekly measures are calculated in "
          "dashboard/lib/network_metrics.py.")
