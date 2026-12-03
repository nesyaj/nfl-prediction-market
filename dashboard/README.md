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
    views/accuracy.py       Market accuracy (overview numbers + data checks at the top)
    views/price_movement.py Price movement
    views/game_explorer.py  Game explorer
    views/trading.py        Trading activity
    views/traders.py        Traders and bots
    views/teams.py          Teams

## Rules applied to the gold tables (no gold changes needed)
- fact_price: one row per token per timestamp (duplicate window_seconds removed).
- Game-level accuracy: one outcome per game (home token, or favorite where offered).
- offset_key NULL (more than 7 days out) is shown as "7d+".
- Sportsbook moneylines are converted to no-vig probabilities.
- Kickoff slot comes from kickoff_utc in US Eastern; international games come from
  the explicit international-game list in lib/metrics.py; review it when expanding season coverage.
- Post-result trading is approximated by after-kickoff trades at >= 98% or <= 2%,
  because gold has no market close time.
