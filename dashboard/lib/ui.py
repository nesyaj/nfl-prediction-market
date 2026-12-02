"""Shared sidebar filters, colors, and small display helpers used by every page."""
import pandas as pd
import streamlit as st

from lib import data

# Palette matched to the visual review deck: near-black navy, panel navy, two blues, cool grays
BG = "#05070D"       # page background
PANEL = "#0B1020"    # chart and card panels
BORDER = "#1A2340"   # panel outlines
GRID = "#1B2440"     # chart gridlines
BLUE = "#3355FF"     # bright accent: panel bars, active tab, bars in charts
LIGHT = "#8AB4F8"    # light accent: section titles, Polymarket line
TEXT = "#E8ECF4"
SUBTEXT = "#9AA3B8"

POLY = LIGHT         # Polymarket
BOOK = "#9AA3B8"     # sportsbook
ACCENT = BLUE        # highlights, upsets, after-kickoff
MUTED = "#5C6580"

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
    axis = dict(gridcolor=GRID, zerolinecolor=GRID, linecolor=BORDER,
                tickfont=dict(color=SUBTEXT), title_font=dict(color=SUBTEXT))
    fig.update_layout(height=height, margin=dict(t=30, b=10, l=10, r=10),
                      paper_bgcolor=PANEL, plot_bgcolor=PANEL,
                      font=dict(color=TEXT, size=12),
                      legend=dict(orientation="h", y=1.08, x=0, bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT)),
                      hoverlabel=dict(bgcolor="#111832", bordercolor=BORDER, font=dict(color=TEXT)),
                      **kw)
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


def apply_style():
    """Page-wide look: dark grid background, square panels with a blue edge, uppercase blue section titles."""
    st.markdown(f"""
    <style>
    .stApp {{
        background-color: {BG};
        background-image: linear-gradient(rgba(42,58,110,.16) 1px, transparent 1px),
                          linear-gradient(90deg, rgba(42,58,110,.16) 1px, transparent 1px);
        background-size: 136px 136px;
    }}
    .stApp::before {{
        content: ""; position: fixed; top: 0; left: 0; width: 200px; height: 6px;
        background: {BLUE}; z-index: 1000001;
    }}
    [data-testid="stHeader"] {{ background: transparent; }}
    [data-testid="stSidebar"] {{ background: #070A14; border-right: 1px solid {BORDER}; }}

    /* titles */
    .stApp h1 {{ color: #FFFFFF !important; font-weight: 800 !important; letter-spacing: -0.01em; }}
    .stApp h3, [data-testid="stSidebar"] h2 {{
        color: {LIGHT} !important; text-transform: uppercase; letter-spacing: 0.07em;
        font-size: 0.95rem !important; font-weight: 700 !important;
    }}
    .stApp h3 {{ margin-top: 1.4rem; }}
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: {SUBTEXT} !important; }}

    /* panels: charts get the bright edge, cards and tables the light edge */
    [data-testid="stPlotlyChart"] {{
        background: {PANEL}; border: 1px solid {BORDER}; border-left: 6px solid {BLUE};
        padding: 14px 14px 6px 14px;
    }}
    [data-testid="stMetric"] {{
        background: {PANEL}; border: 1px solid {BORDER}; border-left: 6px solid {LIGHT};
        padding: 14px 18px;
    }}
    [data-testid="stMetricLabel"] p {{
        color: {LIGHT} !important; text-transform: uppercase; letter-spacing: 0.06em;
        font-size: 0.78rem !important; font-weight: 700 !important;
    }}
    [data-testid="stMetricValue"] {{ color: #FFFFFF; font-weight: 700; }}
    [data-testid="stDataFrame"] {{ border: 1px solid {BORDER}; border-left: 6px solid {LIGHT}; }}
    [data-testid="stExpander"] details {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 0; }}

    /* page menu styled like the deck's tabs */
    [data-testid="stNavSectionHeader"] {{
        color: {LIGHT} !important; text-transform: uppercase; letter-spacing: 0.07em; font-size: 0.75rem;
    }}
    [data-testid="stSidebarNavLink"] {{
        background: {PANEL}; border: 1px solid {BORDER}; border-radius: 0; margin-bottom: 6px;
    }}
    [data-testid="stSidebarNavLink"] span {{ color: {SUBTEXT}; }}
    [data-testid="stSidebarNavLink"][aria-current="page"] {{ background: #111832; border-bottom: 3px solid {BLUE}; }}
    [data-testid="stSidebarNavLink"][aria-current="page"] span {{ color: {LIGHT}; font-weight: 700; }}

    /* square corners like the deck */
    [data-baseweb="select"] > div, [data-baseweb="input"], .stButton button {{ border-radius: 0 !important; }}
    </style>
    """, unsafe_allow_html=True)
