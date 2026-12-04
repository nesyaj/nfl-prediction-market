"""
NFL Prediction Market Intelligence Platform
Run:  streamlit run app.py

Pages live in views/. Shared queries are in lib/data.py, calculations in lib/metrics.py.
"""
import streamlit as st

from lib import data, ui

st.set_page_config(page_title="NFL Prediction Market Intelligence", page_icon="🏈", layout="wide")
ui.apply_style()

# Only the connection test sits inside try/except, so data problems surface as data problems.
try:
    data.q("SELECT 1 AS ok")
except Exception as err:
    st.error("Couldn't connect to the gold database. Check the [connections.gold] block in "
             ".streamlit/secrets.toml, and that your IP is allowed in the RDS security group.")
    st.code(str(err))
    st.stop()

pages = {
    "Markets": [
        st.Page("views/accuracy.py", title="Market accuracy", icon="🎯", default=True),
        st.Page("views/price_movement.py", title="Price movement", icon="📈"),
        st.Page("views/game_explorer.py", title="Game explorer", icon="🔎"),
    ],
    "Activity": [
        st.Page("views/trading.py", title="Trading activity", icon="💵"),
        st.Page("views/traders.py", title="Traders and bots", icon="👥"),
    ],
    "Teams": [
        st.Page("views/teams.py", title="Teams", icon="🏈"),
    ],
    "Network": [
        st.Page("views/network.py", title="Network analysis", icon="🕸️"),
    ],
}
nav = st.navigation(pages)
ui.sidebar_filters()
nav.run()
