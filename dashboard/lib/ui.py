"""Shared sidebar filters, colors, and small display helpers used by every page."""
import pandas as pd
import streamlit as st

from lib import data

POLY = "#2F7A4A"    # Polymarket
BOOK = "#4D6E9A"    # sportsbook
ACCENT = "#C98A00"  # highlights, upsets, after-kickoff
MUTED = "#8A8F98"

GAME_TYPES = ["All games", "Regular season", "Playoffs"]


def sidebar_filters():
    """Rendered once in app.py so the same filters apply on every page."""
    seasons = data.seasons()
    with st.sidebar:
        st.header("Filters")
        st.multiselect("Season", seasons, default=seasons, key="f_seasons")
        st.radio("Game type", GAME_TYPES, key="f_game_type")
        st.toggle("Exclude stale prices", value=True, key="f_exclude_stale",
                  help="Drops a game at a checkpoint when either token's price came from a trade "
                       "too long before that checkpoint.")


def filters() -> dict:
    return {
        "seasons": tuple(st.session_state.get("f_seasons", data.seasons())),
        "game_type": st.session_state.get("f_game_type", "All games"),
        "exclude_stale": st.session_state.get("f_exclude_stale", True),
    }


def playoff_clause(f: dict) -> str:
    return {"Regular season": "AND g.is_playoff = 0", "Playoffs": "AND g.is_playoff = 1"}.get(f["game_type"], "")


def filter_games(g: pd.DataFrame, f: dict) -> pd.DataFrame:
    g = g[g["season"].isin(f["seasons"])]
    if f["game_type"] == "Regular season":
        g = g[g["is_playoff"] == 0]
    elif f["game_type"] == "Playoffs":
        g = g[g["is_playoff"] == 1]
    return g


def filter_rows(df: pd.DataFrame, f: dict) -> pd.DataFrame:
    """Filter any table that has season and is_playoff columns."""
    df = df[df["season"].isin(f["seasons"])]
    if f["game_type"] == "Regular season":
        df = df[df["is_playoff"] == 0]
    elif f["game_type"] == "Playoffs":
        df = df[df["is_playoff"] == 1]
    return df


def require(condition: bool, message: str):
    if not condition:
        st.info(message)
        st.stop()


def usd(v: float) -> str:
    if pd.isna(v):
        return "–"
    for div, suf in [(1e9, "B"), (1e6, "M"), (1e3, "k")]:
        if abs(v) >= div:
            return f"${v / div:.1f}{suf}"
    return f"${v:,.0f}"


def source(text: str):
    st.caption(f"Source: {text}")


def layout(fig, height=420, **kw):
    fig.update_layout(height=height, margin=dict(t=30, b=10, l=10, r=10),
                      legend=dict(orientation="h", y=1.08, x=0), **kw)
    return fig
