# NFL Prediction Market Intelligence Platform

Streamlit dashboard on the gold layer (MySQL on RDS).

## Run

From the repository root:

    cd dashboard
    pip install -r requirements.txt
    cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then fill in
    streamlit run app.py

Set `database = "gold"` and enter your RDS connection details in the local
`secrets.toml`. Alternatively, set `GOLD_DB_URL` to the SQLAlchemy connection URL;
that environment variable takes precedence. Never commit credentials.

AWS deployment and GitHub Actions setup: [deployment README](../infra/README.md).
The dashboard queries Gold directly; it does not currently load the feature or
similarity datasets used by the research notebooks.

## Layout
    app.py                  entry point: connection check, page menu, sidebar filters
    lib/data.py             every SQL query (cached 10 minutes) and cleaning rules
    lib/metrics.py          calculations: no-vig odds, Wilson intervals, kickoff slots, Gini
    lib/ui.py               shared filters, colors, formatting
    lib/graph.py            every Neo4j query for the Network page (reuses graph/cypher/ C1, C2s, C2)
    lib/network_metrics.py  Network page calculations: concentration, team focus, team overlap, layout
    views/accuracy.py       Market accuracy (overview numbers + data checks at the top)
    views/price_movement.py Price movement
    views/game_explorer.py  Game explorer
    views/trading.py        Trading activity
    views/traders.py        Traders and bots
    views/teams.py          Teams
    views/network.py        Network analysis (Neo4j trader network, 2026 regular season)

## Network analysis page (optional Neo4j)
The Network page reads the Neo4j trader network (`docs/data_model/graph.md`), read-only.
Add `[connections.neo4j]` to `secrets.toml`, or set `NEO4J_URI`, `NEO4J_USERNAME`,
`NEO4J_PASSWORD`, `NEO4J_DATABASE` (these take precedence, like `GOLD_DB_URL`). Without them,
only that page shows a "not connected" message. The graph covers what was last loaded
(2026 regular season); the page reports its weeks live and ignores the sidebar filters.

Sections: live headline findings (team specialization, concentration, closest trader pair,
change in trades per game), the network explorer (team, game, trader, or most active traders;
10 / 25 / 50 / 100 traders), trader concentration, team focus and the team-to-team network,
weekly participation and the trader-by-week heatmap, and the trader comparison (C1, C2s, C2).
Season-wide panels share one cached query (`trader_activity`, one row per trader) and do the
rest in pandas. Team overlap leaves out head-to-head games for each pair and compares shared
traders with the number expected if each trader picked games at random given their activity
and each team's popularity; schedule timing is not removed. C3 (`c3_neighbour_markets.cypher`)
stays in `graph/cypher/` as a research query but is no longer shown.

## Rules applied to the gold tables (no gold changes needed)
- fact_price: one row per token per timestamp (duplicate window_seconds removed).
- Game-level accuracy: one outcome per game (home token, or favorite where offered).
- offset_key NULL (more than 7 days out) is shown as "7d+".
- Sportsbook moneylines are converted to no-vig probabilities.
- Kickoff slot comes from kickoff_utc in US Eastern; international games come from
  the explicit international-game list in lib/metrics.py; review it when expanding season coverage.
- Post-result trading is approximated by after-kickoff trades at >= 98% or <= 2%,
  because gold has no market close time.
