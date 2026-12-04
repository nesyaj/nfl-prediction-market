"""
Graph layer: every Neo4j query used by the Network analysis page lives here.

The graph is the read-only wallet-participation projection built from gold
(docs/data_model/graph.md): Trader -TRADED-> Market -FOR_GAME-> Game -IN_WEEK-> Week, Game -HOME/AWAY-> Team.
Scope is whatever was last loaded (2026 regular season); coverage() reports it live.

Credentials, first match wins (same pattern as GOLD_DB_URL in lib/data.py):
  1. NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD, NEO4J_DATABASE environment variables (ECS, same names as .env)
  2. [connections.neo4j] in .streamlit/secrets.toml (laptop)
"""
import os
from pathlib import Path

import pandas as pd
import streamlit as st

TTL = 600  # seconds, same as lib/data.py

# Research queries reused as-is from graph/cypher/ (Phase C, D-028). C1v is validation only and not shown.
# C3 (c3_neighbour_markets.cypher) stays in the repository as a research query; the page now shows the
# team-to-team network instead.
RESEARCH_QUERIES = {
    "neighbours": "c1_neighbours.cypher",
    "pair_summary": "c2s_pair_summary.cypher",
    "pair_detail": "c2_pair_detail.cypher",
}
# Approved defaults from pipeline/similarity/params.py SIM (copied because the Docker image holds only
# the dashboard; tests/test_dashboard_network.py checks they still match).
MIN_DEGREE = 3
K = 5

# Network explorer: how many traders a picture may show, and how they are ranked
TRADER_LIMITS = (10, 25, 50, 100)
RANKS = ("games", "trades", "usd")
WALLET_MARKETS = 50          # rows in a trader's game table
PICK_LIST = 25               # traders offered in the pick lists


def _cypher_dir() -> Path:
    """graph/cypher/ next to the dashboard code (Docker image) or at the repo root (laptop)."""
    here = Path(__file__).resolve()
    for base in (here.parents[1], here.parents[2]):
        d = base / "graph" / "cypher"
        if d.is_dir():
            return d
    raise FileNotFoundError("graph/cypher/ not found next to the dashboard or at the repository root.")


def _settings() -> dict | None:
    if os.environ.get("NEO4J_URI"):
        return {"uri": os.environ["NEO4J_URI"], "username": os.environ.get("NEO4J_USERNAME", "neo4j"),
                "password": os.environ.get("NEO4J_PASSWORD", ""),
                "database": os.environ.get("NEO4J_DATABASE") or "neo4j"}
    try:
        s = st.secrets["connections"]["neo4j"]
    except Exception:  # no secrets.toml (ECS) or no [connections.neo4j] block
        return None
    return {"uri": s["uri"], "username": s.get("username", "neo4j"), "password": s["password"],
            "database": s.get("database", "neo4j")}


def configured() -> bool:
    return _settings() is not None


@st.cache_resource
def _driver():
    from neo4j import GraphDatabase
    s = _settings()
    return GraphDatabase.driver(s["uri"], auth=(s["username"], s["password"])), s["database"]


def _plain(v):
    """Neo4j temporal values to pandas-friendly Python values."""
    return v.to_native() if hasattr(v, "to_native") else v


@st.cache_data(ttl=TTL, show_spinner=False)
def run(cypher: str, params: dict | None = None) -> pd.DataFrame:
    """Run one read-only query and return a DataFrame (cached 10 minutes)."""
    from neo4j import RoutingControl
    driver, database = _driver()
    records, _, keys = driver.execute_query(cypher, params or {}, database_=database,
                                            routing_=RoutingControl.READ)
    return pd.DataFrame([[_plain(r[k]) for k in keys] for r in records], columns=keys)


@st.cache_data(show_spinner=False)
def research_query(name: str) -> str:
    return (_cypher_dir() / RESEARCH_QUERIES[name]).read_text()


def short(wallet: str) -> str:
    return f"{wallet[:6]}…{wallet[-4:]}" if isinstance(wallet, str) and len(wallet) > 12 else str(wallet)


# Window rule shared by every query below, identical to the research queries:
# 'pre' counts a market only when the wallet traded it before kickoff (r.pre_trades > 0).
_W = "($window = 'all' OR r.pre_trades > 0)"
_TRADES = "CASE WHEN $window = 'pre' THEN r.pre_trades ELSE r.trades END"
_USD = "CASE WHEN $window = 'pre' THEN r.pre_notional_usd ELSE r.notional_usd END"


# Games a trader traded in the window (same rule as C1's d_o)
_DEG = "COUNT { (t)-[r2:TRADED]->() WHERE $window = 'all' OR r2.pre_trades > 0 }"


def _check(window: str, n: int | None = None, rank: str | None = None):
    """Guard the parameters that size a query, so the page can never ask for an unbounded result."""
    assert window in ("pre", "all"), window
    assert n is None or n in TRADER_LIMITS, n
    assert rank is None or rank in RANKS, rank


# --------------------------------------------------------------------------- coverage and pick lists
def coverage() -> pd.DataFrame:
    return run("""
        MATCH (g:Game)
        WITH min(g.season) AS season, min(g.week) AS first_week, max(g.week) AS last_week, count(g) AS games
        RETURN season, first_week, last_week, games,
               COUNT { (:Trader) } AS traders, COUNT { (:Market) } AS markets,
               COUNT { ()-[:TRADED]->() } AS links
    """)


def teams() -> pd.DataFrame:
    return run("""
        MATCH (t:Team)
        RETURN t.team_code AS team_code, t.team_name AS team_name, t.conference AS conference,
               t.division AS division
        ORDER BY team_name
    """)


def games() -> pd.DataFrame:
    return run("""
        MATCH (g:Game)-[:HOME]->(ht:Team), (g)-[:AWAY]->(at:Team)
        RETURN g.game_id AS game_id, g.week AS week, ht.team_code AS home, at.team_code AS away,
               g.kickoff_utc AS kickoff_utc
        ORDER BY week, kickoff_utc, game_id
    """)


# --------------------------------------------------------------------------- season-wide activity
def game_stats(window: str) -> pd.DataFrame:
    """One row per game: traders, trades, and dollars in its market (136 rows)."""
    _check(window)
    return run(f"""
        MATCH (g:Game)<-[:FOR_GAME]-(:Market)<-[r:TRADED]-(t:Trader)
        WHERE {_W}
        WITH g, count(t) AS traders, sum({_TRADES}) AS trades, sum({_USD}) AS usd
        MATCH (g)-[:HOME]->(ht:Team), (g)-[:AWAY]->(at:Team)
        RETURN g.game_id AS game_id, g.week AS week, ht.team_code AS home, at.team_code AS away,
               traders, trades, usd
        ORDER BY traders DESC, game_id
    """, {"window": window})


def trader_activity(window: str) -> pd.DataFrame:
    """One row per trader in the window (about 13,000 pre / 20,700 all): games, trades, dollars, first week,
    weeks active, and, for traders with at least MIN_DEGREE games, their games as [game_id, trades, usd].
    Feeds concentration, specialization, the team network, the weekly heatmap, and the explorer."""
    _check(window)
    return run(f"""
        MATCH (t:Trader)-[r:TRADED]->(:Market)-[:FOR_GAME]->(g:Game)
        WHERE {_W}
        WITH t, g, {_TRADES} AS n_trades, {_USD} AS n_usd
        WITH t, count(*) AS games, sum(n_trades) AS trades, sum(n_usd) AS usd,
             min(g.week) AS first_week, count(DISTINCT g.week) AS weeks_active,
             collect([g.game_id, n_trades, n_usd]) AS game_rows
        RETURN t.proxy_wallet AS wallet, games, trades, usd, first_week, weeks_active,
               CASE WHEN games >= $min_games THEN game_rows ELSE [] END AS rows
    """, {"window": window, "min_games": MIN_DEGREE})


def weekly_activity(window: str) -> pd.DataFrame:
    """One row per week: games played, distinct traders, trades, dollars."""
    _check(window)
    return run(f"""
        MATCH (w:Week)<-[:IN_WEEK]-(g:Game)
        WITH w, count(g) AS games
        MATCH (w)<-[:IN_WEEK]-(:Game)<-[:FOR_GAME]-(:Market)<-[r:TRADED]-(t:Trader)
        WHERE {_W}
        RETURN w.week AS week, games, count(DISTINCT t) AS traders, sum({_TRADES}) AS trades,
               sum({_USD}) AS usd
        ORDER BY week
    """, {"window": window})


# --------------------------------------------------------------------------- network explorer
def team_traders(team: str, window: str, n: int, rank: str) -> pd.DataFrame:
    """The team's top n traders (by games on this team, trades, or dollars), one row per trader per team game,
    with each trader's games across the whole season (for specialization)."""
    _check(window, n, rank)
    return run(f"""
        MATCH (:Team {{team_code: $team}})<-[:HOME|AWAY]-(:Game)<-[:FOR_GAME]-(:Market)<-[r:TRADED]-(t:Trader)
        WHERE {_W}
        WITH t, count(*) AS team_games, sum({_TRADES}) AS team_trades, sum({_USD}) AS team_usd
        ORDER BY CASE $rank WHEN 'trades' THEN team_trades WHEN 'usd' THEN team_usd ELSE team_games END DESC,
                 team_trades DESC, t.proxy_wallet
        LIMIT $n
        WITH t, {_DEG} AS season_games
        MATCH (t)-[r:TRADED]->(:Market)-[:FOR_GAME]->(g:Game)-[:HOME|AWAY]->(:Team {{team_code: $team}})
        WHERE {_W}
        RETURN t.proxy_wallet AS wallet, season_games, g.game_id AS game_id, {_TRADES} AS trades, {_USD} AS usd
    """, {"team": team, "window": window, "n": n, "rank": rank})


def game_traders(game_id: str, window: str, n: int, rank: str) -> pd.DataFrame:
    """The game's top n traders (by season games, trades on this game, or dollars on this game), one row per
    trader per game they traded in the same week, so the picture shows who also bet the rest of the slate."""
    _check(window, n, rank)
    return run(f"""
        MATCH (g:Game {{game_id: $game_id}})<-[:FOR_GAME]-(:Market)<-[r:TRADED]-(t:Trader)
        WHERE {_W}
        WITH g, t, {_TRADES} AS g_trades, {_USD} AS g_usd, {_DEG} AS season_games
        ORDER BY CASE $rank WHEN 'trades' THEN g_trades WHEN 'usd' THEN g_usd ELSE season_games END DESC,
                 g_usd DESC, t.proxy_wallet
        LIMIT $n
        MATCH (t)-[r:TRADED]->(:Market)-[:FOR_GAME]->(g2:Game)
        WHERE {_W} AND g2.week = g.week
        RETURN t.proxy_wallet AS wallet, season_games, g2.game_id AS game_id, {_TRADES} AS trades, {_USD} AS usd
    """, {"game_id": game_id, "window": window, "n": n, "rank": rank})


def wallet_network(wallet: str, window: str) -> pd.DataFrame:
    """One trader's biggest markets (by dollars traded) and the games they belong to."""
    _check(window)
    return run(f"""
        MATCH (t:Trader {{proxy_wallet: $wallet}})-[r:TRADED]->(m:Market)-[:FOR_GAME]->(g:Game)
        WHERE {_W}
        MATCH (g)-[:HOME]->(ht:Team), (g)-[:AWAY]->(at:Team)
        WITH g, m, ht, at, {_TRADES} AS trades, {_USD} AS usd
        ORDER BY usd DESC, g.game_id
        WITH collect({{game_id: g.game_id, week: g.week, home: ht.team_code, away: at.team_code,
                       market: m.condition_id, question: m.question, trades: trades, usd: usd}}) AS rows
        UNWIND rows[0..$n] AS x
        RETURN x.game_id AS game_id, x.week AS week, x.home AS home, x.away AS away, x.market AS market,
               x.question AS question, x.trades AS trades, x.usd AS usd, size(rows) AS total_markets
    """, {"wallet": wallet, "window": window, "n": WALLET_MARKETS})


# --------------------------------------------------------------------------- trader intelligence
def busiest_game_top_traders(game_id: str, window: str, n: int = 5) -> pd.DataFrame:
    """Console query A, step 2: the heaviest traders on one game (by trades in the window)."""
    _check(window)
    return run(f"""
        MATCH (:Game {{game_id: $game_id}})<-[:FOR_GAME]-(:Market)<-[r:TRADED]-(t:Trader)
        WHERE {_W}
        RETURN t.proxy_wallet AS wallet, {_TRADES} AS trades, {_USD} AS usd
        ORDER BY trades DESC, wallet
        LIMIT $n
    """, {"game_id": game_id, "window": window, "n": n})


def neighbours(wallet: str, window: str, k: int = K) -> pd.DataFrame:
    """Research query C1: the k cohort traders whose games overlap most with this trader's."""
    _check(window)
    assert k == K or k in TRADER_LIMITS, k
    return run(research_query("neighbours"),
               {"wallet": wallet, "window": window, "min_degree": MIN_DEGREE, "k": k})


def pair_summary(wallet: str, other: str, window: str) -> pd.DataFrame:
    return run(research_query("pair_summary"), {"wallet": wallet, "other": other, "window": window})


def pair_detail(wallet: str, other: str, window: str) -> pd.DataFrame:
    return run(research_query("pair_detail"), {"wallet": wallet, "other": other, "window": window})
