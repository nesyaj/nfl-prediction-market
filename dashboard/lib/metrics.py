"""Pure calculations (no Streamlit, no SQL), so each one is easy to check by hand."""
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# International games have no venue column in gold, so list their game_ids here.
# Add every international game in your seasons (see the NFL's international games page).
# These are excluded from home-field analysis and get their own kickoff slot.
# ---------------------------------------------------------------------------
INTERNATIONAL_GAME_IDS = {
    "2024_01_GB_PHI",  # Sao Paulo, Brazil (Friday, Sep 6, 2024)
    "2025_01_KC_LAC",  # Sao Paulo, Brazil (Friday, Sep 5, 2025)
}

SLOT_ORDER = ["Sunday day slate", "Thursday night", "Sunday night", "Monday night",
              "Thanksgiving", "International", "Other standalone"]


def moneyline_to_prob(ml: pd.Series) -> pd.Series:
    """American odds to implied probability (still includes the bookmaker's margin)."""
    ml = pd.to_numeric(ml, errors="coerce")
    return pd.Series(np.where(ml < 0, -ml / (-ml + 100), 100 / (ml + 100)), index=ml.index).where(ml.notna())


def novig_home(home_ml: pd.Series, away_ml: pd.Series) -> pd.Series:
    """Home win probability with the margin removed: normalize the two sides to sum to 1."""
    h, a = moneyline_to_prob(home_ml), moneyline_to_prob(away_ml)
    return h / (h + a)


def wilson(p, n, z=1.96):
    """95% confidence interval for a win rate; wide when n is small."""
    p, n = np.asarray(p, float), np.asarray(n, float)
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return center - half, center + half


def mean_se(x: pd.Series) -> float:
    """Standard error of a mean."""
    x = pd.Series(x).dropna()
    return float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else np.nan


def kickoff_slot(games: pd.DataFrame) -> pd.Series:
    """Classify each game by broadcast window, using kickoff time in US Eastern."""
    et = pd.to_datetime(games["kickoff_utc"]).dt.tz_localize("UTC").dt.tz_convert("America/New_York")
    dow, hour = et.dt.dayofweek, et.dt.hour + et.dt.minute / 60  # Monday = 0
    thanksgiving = (dow == 3) & (et.dt.month == 11) & et.dt.day.between(22, 28)
    conditions = [
        games["is_playoff"] == 1,
        games["game_id"].isin(INTERNATIONAL_GAME_IDS),
        thanksgiving,
        dow == 3,
        (dow == 6) & (hour >= 19),
        dow == 6,
        dow == 0,
    ]
    labels = ["Playoffs", "International", "Thanksgiving", "Thursday night",
              "Sunday night", "Sunday day slate", "Monday night"]
    return pd.Series(np.select(conditions, labels, default="Other standalone"), index=games.index)


def is_neutral_site(games: pd.DataFrame) -> pd.Series:
    """International games and the Super Bowl have no real home team."""
    super_bowl = (games["game_type"].astype(str).str.upper() == "SB") | \
                 ((games["is_playoff"] == 1) & (games["week"] == 22))
    return games["game_id"].isin(INTERNATIONAL_GAME_IDS) | super_bowl


def lorenz(values: pd.Series) -> tuple[np.ndarray, np.ndarray, float]:
    """Lorenz curve points (share of wallets, share of volume) and the Gini coefficient."""
    v = np.sort(np.asarray(values, float))
    v = v[v > 0]
    if len(v) == 0:
        return np.array([0, 1]), np.array([0, 1]), np.nan
    cum = np.concatenate([[0], np.cumsum(v)]) / v.sum()
    x = np.linspace(0, 1, len(cum))
    gini = 1 - 2 * np.trapezoid(cum, x) if hasattr(np, "trapezoid") else 1 - 2 * np.trapz(cum, x)
    return x, cum, float(gini)


def top_share(values: pd.Series, top_frac: float) -> float:
    v = np.sort(np.asarray(values, float))[::-1]
    k = max(1, int(np.ceil(len(v) * top_frac)))
    return float(v[:k].sum() / v.sum()) if v.sum() > 0 else np.nan
