"""Feature registry: the single description of every column in wallet_features.parquet.

Notebooks select inputs from here; the dashboard reads interpretation text from here; validation
reads units, ranges, and supports from here. Definitions: docs/analytics/trader_features.md.

role:  key | feature | indicator | support | cohort
set:   A  = activity-inclusive experiment only (absolute scale)
       AB = both clustering experiments (scale-free behaviour)
       D  = descriptive only, never a clustering input
       S  = stratifier or label, never a clustering input
       -  = not applicable (keys, supports, cohort flags)
Similarity features (set G) are an independent workstream and are not in this dataset.
"""

from dataclasses import asdict, dataclass

from pipeline.features.params import FEATURE_LIBRARY_VERSION

UNITS = {"id", "count", "USD", "share", "prob", "index", "min", "sec", "days", "weeks", "flag", "label", "ln-USD/week"}
SETS = {"A", "AB", "D", "S", "-"}
ROLES = {"key", "feature", "indicator", "support", "cohort"}


@dataclass(frozen=True)
class Feature:
    id: str
    name: str
    pillar: str
    role: str
    set: str
    unit: str
    support: str          # column whose value decides whether the feature exists ("" = always defined)
    min: float = None
    max: float = None
    definition: str = ""
    interpretation: str = ""
    query: str = ""
    support_min: int = 1  # feature is NULL exactly when support < support_min


def F(*args, **kw):
    return Feature(*args, **kw)


W = "wallet_activity"
FEATURES = [
    F("K0", "proxy_wallet", "key", "key", "-", "id", "", definition="Polymarket proxy wallet address (source ID, D-026)", query=W),

    # ---- 4.0 activity base
    F("A1", "n_trades", "activity", "feature", "A", "count", "", 1, None, "number of in-scope taker fills", "How often the wallet takes liquidity", W),
    F("A2", "n_games", "activity", "feature", "A", "count", "", 1, None, "distinct games traded", "Breadth of participation", W),
    F("A3a", "buy_notional_usd", "activity", "feature", "A", "USD", "", 0, None, "sum of size * price over BUY fills", "Scale of taker BUY activity", W),
    F("A3b", "sell_notional_usd", "activity", "feature", "A", "USD", "", 0, None, "sum of size * price over SELL fills", "Scale of taker SELL activity", W),
    F("A3c", "total_notional_usd", "activity", "feature", "A", "USD", "", 0, None, "BUY + SELL notional", "Overall scale (not money at risk, not profit)", W),
    F("A4", "trades_per_game", "activity", "feature", "AB", "count", "n_games", 1, None, "n_trades / n_games", "Depth of activity within a game", W),
    F("A5", "median_trade_notional", "activity", "feature", "A", "USD", "n_trades", 0, None, "median notional per fill", "Typical ticket size (a scale measure)", "trade_rows"),
    F("A6", "active_span_days", "activity", "feature", "S", "days", "n_trades", 0, None, "last minus first in-scope trade time", "Length of engagement (right-censored)", W),
    F("A7", "game_coverage_rate", "activity", "feature", "AB", "share", "games_available", 0, 1, "n_games / games in scope during active weeks", "Selectivity among available games", "wallet_week"),
    F("A8a", "has_pre", "activity", "indicator", "AB", "flag", "", 0, 1, "n_pre > 0", "Ever traded before kickoff", W),
    F("A8b", "has_post", "activity", "indicator", "AB", "flag", "", 0, 1, "n_post > 0", "Ever traded after kickoff", W),
    F("A8c", "has_sell", "activity", "indicator", "AB", "flag", "", 0, 1, "n_sell > 0", "Ever sold as taker", W),
    F("A8d", "has_gaps", "activity", "indicator", "AB", "flag", "", 0, 1, "n_gaps > 0", "Ever traded twice in one game", "trade_rows"),
    F("A8e", "has_multi_week", "activity", "indicator", "AB", "flag", "", 0, 1, "weeks_active > 1", "Active in more than one week", "wallet_week"),

    # ---- 4.1 specialization
    F("S1", "team_buy_hhi", "specialization", "feature", "AB", "index", "n_buy", 1 / 32, 1, "sum over teams of (BUY notional on that team's tokens / BUY notional)^2", "Concentration of BUY activity on few teams' tokens", "wallet_game_token"),
    F("S2", "team_sell_hhi", "specialization", "feature", "AB", "index", "n_sell", 1 / 32, 1, "as S1 over SELL notional", "Concentration of SELL activity on few teams' tokens", "wallet_game_token"),
    F("S3", "team_buy_entropy_norm", "specialization", "feature", "AB", "index", "n_buy", 0, 1, "entropy of BUY notional by team / ln(teams playing in the wallet's games)", "Spread of BUY activity over the teams available", "wallet_game_token"),
    F("S4a", "top_buy_team_share", "specialization", "feature", "AB", "share", "n_buy", 0, 1, "largest team share of BUY notional", "How much BUY activity goes to one team's token", "wallet_game_token"),
    F("S4b", "top_buy_team_code", "specialization", "feature", "S", "label", "n_buy", definition="team with the largest share of BUY notional (ties: alphabetical)", interpretation="Which team's token is bought most (not a loyalty claim)", query="wallet_game_token"),
    F("S5a", "home_buy_share", "specialization", "feature", "AB", "share", "n_buy", 0, 1, "BUY notional on home tokens / BUY notional", "Lean toward home tokens when buying", W),
    F("S5b", "home_sell_share", "specialization", "feature", "AB", "share", "n_sell", 0, 1, "SELL notional on home tokens / SELL notional", "Lean toward home tokens when selling", W),
    F("S6", "max_game_share", "specialization", "feature", "AB", "share", "n_games", 0, 1, "largest game notional / total notional; NULL if n_games < 2", "One dominant game vs spread out", "wallet_game_token", support_min=2),
    F("S7", "slot_entropy_norm", "specialization", "feature", "AB", "index", "n_games", 0, 1, "entropy of trades over 6 kickoff slots / ln(min(6, n_games)); NULL if n_games < 2", "Trades one broadcast slot or all slots", "market_context", support_min=2),
    F("S8", "primetime_share", "specialization", "feature", "AB", "share", "n_trades", 0, 1, "trades in TNF, SNF, MNF games / n_trades", "Preference for national-TV games", "market_context"),
    F("S9a", "niche_selection_all", "specialization", "feature", "AB", "index", "n_games", 0, 1, "mean over games traded of 1 - percent_rank(wallets in market, all trades)", "Picks less crowded games", "market_context"),
    F("S9b", "niche_selection_pre", "specialization", "feature", "AB", "index", "n_games_pre", 0, 1, "mean over pregame games of 1 - percent_rank(pregame wallets in market)", "Picks less crowded games before kickoff", "market_context"),

    # ---- 4.3 retention
    F("R1", "first_week", "retention", "feature", "S", "weeks", "", definition="first active week", interpretation="Entry cohort (stratifier)", query="wallet_week"),
    F("R2", "last_week", "retention", "feature", "S", "weeks", "", definition="last active week", interpretation="Most recent activity (censored)", query="wallet_week"),
    F("R3", "weeks_active", "retention", "feature", "A", "count", "", 1, None, "number of active weeks", "Persistence (correlates with breadth)", "wallet_week"),
    F("R4", "active_week_ratio", "retention", "feature", "AB", "share", "eligible_weeks", 0, 1, "weeks_active / eligible_weeks; NULL if eligible_weeks < 2", "Consistency after entry", "wallet_week", support_min=2),
    F("R5", "longest_streak_weeks", "retention", "feature", "A", "weeks", "", 1, None, "longest run of consecutive active weeks", "Habitual weekly participation", "wallet_week"),
    F("R6", "return_rate", "retention", "feature", "AB", "share", "eligible_weeks", 0, 1, "share of active weeks before week_max followed by an active week", "Comes back the next week", "wallet_week", support_min=2),
    F("R7", "mean_gap_weeks", "retention", "feature", "AB", "weeks", "weeks_active", 1, None, "mean gap between consecutive active weeks; NULL if weeks_active < 2", "Intermittent vs steady", "wallet_week", support_min=2),
    F("R8a", "weeks_since_last", "retention", "feature", "S", "weeks", "", 0, None, "week_max - last_week", "Recency (calendar position)", "wallet_week"),
    F("R8b", "is_censored", "retention", "feature", "S", "flag", "", 0, 1, "last_week >= week_max - 1", "Absence cannot be claimed", "wallet_week"),
    F("R9", "activity_trend", "retention", "feature", "AB", "ln-USD/week", "eligible_weeks", None, None, "OLS slope of ln(1 + weekly notional) from first_week to week_max, zeros included; NULL if eligible_weeks < 4", "Ramping up or tapering off", "wallet_week", support_min=4),
    F("R10", "seen_in_prior_seasons", "retention", "feature", "D", "flag", "", 0, 1, "dim_wallet.first_seen_utc < first in-scope trade", "Appears in our dataset before this scope", W),

    # ---- 4.4 trading style
    F("Y1", "pregame_trade_share", "style", "feature", "AB", "share", "n_trades", 0, 1, "n_pre / n_trades", "Before kickoff vs in-game", W),
    F("Y2", "pregame_notional_share", "style", "feature", "AB", "share", "n_trades", 0, 1, "pregame notional / total notional", "Before kickoff vs in-game, by notional", W),
    F("Y3", "median_mins_before_kickoff", "style", "feature", "AB", "min", "n_pre", 0, None, "median minutes before kickoff over pregame fills", "How far ahead pregame trades are", "trade_rows"),
    F("Y4", "final_hour_share", "style", "feature", "AB", "share", "n_pre", 0, 1, "pregame notional with offset_key = 0 / pregame notional", "Last-hour pregame activity", W),
    F("Y5", "early_share", "style", "feature", "AB", "share", "n_pre", 0, 1, "pregame notional at least 1,440 min before kickoff / pregame notional", "Acting a day or more ahead", W),
    F("Y6a", "near_cert_buy_share", "style", "feature", "AB", "share", "n_post_buy", 0, 1, "post-kickoff BUY notional with price >= 0.95 / post-kickoff BUY notional", "In-game buying near 1.0", W),
    F("Y6b", "near_cert_sell_share", "style", "feature", "AB", "share", "n_post_sell", 0, 1, "post-kickoff SELL notional with price >= 0.95 / post-kickoff SELL notional", "In-game selling near 1.0", W),
    F("Y7", "trade_size_cv", "style", "feature", "AB", "index", "n_trades", 0, None, "population std / mean of fill notional; NULL if n_trades < 2", "Consistent vs variable ticket size", "trade_rows", support_min=2),
    F("Y8", "max_trade_share", "style", "feature", "AB", "share", "n_trades", 0, 1, "largest fill / total notional; NULL if n_trades < 2", "One dominant ticket vs many similar", W, support_min=2),
    F("Y9", "sell_trade_share", "style", "feature", "AB", "share", "n_trades", 0, 1, "n_sell / n_trades", "How often the wallet sells as taker", W),
    F("Y10", "sell_notional_share", "style", "feature", "AB", "share", "n_trades", 0, 1, "SELL notional / total notional", "Selling as taker, by notional", W),
    F("Y11", "two_sided_game_share", "style", "feature", "AB", "share", "n_games", 0, 1, "games with both tokens traded / n_games", "Trades both sides of a game", "wallet_game_token"),
    F("Y12", "round_trip_game_share", "style", "feature", "AB", "share", "n_games", 0, 1, "games where some token has BUY and SELL / n_games", "BUYs and SELLs the same token in a game", "wallet_game_token"),
    F("Y13", "token_flow_balance", "style", "feature", "D", "index", "n_tokens_traded", 0, 1, "sum |BUY shares - SELL shares| / sum (BUY + SELL shares) over wallet x game x token", "Within-token traded flow: 1 one-way, 0 balanced (not a holding)", "wallet_game_token"),
    F("Y14a", "pre_buy_vwap", "style", "feature", "AB", "prob", "n_pre_buy", 0, 1, "pregame BUY notional / pregame BUY shares", "Price level bought before kickoff", W),
    F("Y14b", "pre_sell_vwap", "style", "feature", "AB", "prob", "n_pre_sell", 0, 1, "pregame SELL notional / pregame SELL shares", "Price level sold before kickoff", W),
    F("Y15", "longshot_buy_share", "style", "feature", "AB", "share", "n_pre_buy", 0, 1, "pregame BUY notional with price < 0.35 / pregame BUY notional", "Appetite for low-priced tokens", W),
    F("Y16", "favourite_buy_share", "style", "feature", "AB", "share", "n_pre_buy", 0, 1, "pregame BUY notional with price >= 0.65 / pregame BUY notional", "Preference for the priced favourite", W),
    F("Y17", "median_intertrade_secs", "style", "feature", "AB", "sec", "n_gaps", 0, None, "median seconds between consecutive fills of the wallet in the same game", "Pace within a game", "trade_rows"),
    F("Y18", "burst_share", "style", "feature", "AB", "share", "n_gaps", 0, 1, "gaps <= 10 s / n_gaps", "Rapid repeated taking", "trade_rows"),

    # ---- 4.6 descriptive only
    F("D1", "winner_token_buy_share", "descriptive", "feature", "D", "share", "n_pre_buy", 0, 1, "pregame BUY notional on tokens that won / pregame BUY notional (ties = not won)", "Outcome-linked; not P&L, not skill", W),
    F("D2", "winner_token_sell_share", "descriptive", "feature", "D", "share", "n_pre_sell", 0, 1, "pregame SELL notional on tokens that won / pregame SELL notional", "Outcome-linked; not P&L", W),
    F("D3", "close_drift_prob", "descriptive", "feature", "D", "prob", "n_close_drift_buys", -1, 1, "notional-weighted mean of (close implied prob - price) over pregame BUYs > 60 min before kickoff", "Price movement after buying; not profit", "wallet_close_drift"),

    # ---- supports
    *[F(f"N{i}", n, "support", "support", "-", "count", "", 0, None, d, "", q) for i, (n, d, q) in enumerate([
        ("n_games_pre", "distinct games with pregame trades", W),
        ("n_buy", "BUY fills", W), ("n_sell", "SELL fills", W),
        ("n_pre", "pregame fills", W), ("n_post", "post-kickoff fills", W),
        ("n_pre_buy", "pregame BUY fills", W), ("n_pre_sell", "pregame SELL fills", W),
        ("n_post_buy", "post-kickoff BUY fills", W), ("n_post_sell", "post-kickoff SELL fills", W),
        ("n_gaps", "consecutive same-wallet same-game fill pairs", "trade_rows"),
        ("n_tokens_traded", "wallet x game x token combinations traded", "wallet_game_token"),
        ("n_teams_available", "distinct teams playing in the wallet's games", "market_context"),
        ("games_available", "games in scope during the wallet's active weeks", "wallet_week"),
        ("eligible_weeks", "week_max - first_week + 1", "wallet_week"),
        ("n_close_drift_buys", "pregame BUYs > 60 min before kickoff with a close price", "wallet_close_drift"),
    ], start=1)],

    # ---- cohort flags
    F("C1", "in_cohort", "cohort", "cohort", "-", "flag", "", 0, 1, "n_games >= 3 and n_trades >= 5", "Clustering cohort (approved 2026-11-18)"),
    F("C2", "in_cohort_sensitivity", "cohort", "cohort", "-", "flag", "", 0, 1, "n_games >= 5 and n_trades >= 10", "Sensitivity cohort"),
]

BY_NAME = {f.name: f for f in FEATURES}


def columns():
    return [f.name for f in FEATURES]


def experiment_inputs(experiment):
    """Clustering inputs. 'A' = activity-inclusive (sets A + AB); 'B' = behaviour-focused (set AB)."""
    allowed = {"A": {"A", "AB"}, "B": {"AB"}}[experiment]
    return [f.name for f in FEATURES if f.role in ("feature", "indicator") and f.set in allowed]


def by_set(code):
    return [f.name for f in FEATURES if f.set == code]


def to_records():
    return [asdict(f) for f in FEATURES]


def registry_document():
    return {"feature_library_version": FEATURE_LIBRARY_VERSION, "features": to_records()}
