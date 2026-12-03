# Uses pandas to clean the raw data and create filled DataFrames.

import hashlib
import io
import math
import json
from datetime import datetime, timezone

import pandas as pd

from pipeline.common.gamma import is_moneyline, moneyline_games, parse_utc
from pipeline.common.settings import REPO_ROOT


SEED_DIR = REPO_ROOT / "config" / "seeds"
GAME_TYPES = {"REG", "WC", "DIV", "CON", "SB"}


def loaded_at_utc():
    """Return a naive UTC datetime for MySQL DATETIME(6)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _mysql_datetime(value):
    parsed = parse_utc(value)
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed else None


def _json_list(value):
    if isinstance(value, list):
        return value
    try:
        return json.loads(value or "[]")
    except (TypeError, ValueError):
        return []


def _normalize_alias(value):
    return " ".join(str(value or "").split()).lower()


def team_aliases():
    """Build the in-memory outcome-label map. It is not an RDS table."""
    teams = pd.read_csv(SEED_DIR / "teams.csv", dtype=str).fillna("")
    aliases = {}
    for row in teams.to_dict("records"):
        for value in (
            row["team_code"],
            row["team_name"],
            row["nickname"],
            row["pm_abbreviation"],
        ):
            aliases[_normalize_alias(value)] = row["team_code"]
    extras = pd.read_csv(SEED_DIR / "team_aliases_extra.csv", dtype=str).fillna("")
    for row in extras.to_dict("records"):
        aliases[_normalize_alias(row["alias_raw"])] = row["team_code"]
    return aliases


def build_team_frame(run_id, loaded_at=None):
    """Build the 32-row team DataFrame from the maintained seed."""
    loaded_at = loaded_at or loaded_at_utc()
    frame = pd.read_csv(SEED_DIR / "teams.csv", dtype=str)
    frame = frame[["team_code", "team_name", "nickname", "conference", "division"]]
    frame["run_id"] = run_id
    frame["loaded_at_utc"] = loaded_at
    return frame


def build_game_frame(csv_bytes, seasons, run_id, loaded_at=None, reject=None):
    """Build typed NFL games from the latest NFLverse Bronze CSV."""
    loaded_at = loaded_at or loaded_at_utc()
    frame = pd.read_csv(io.BytesIO(csv_bytes), dtype={"game_id": str})
    frame = frame[
        frame["season"].isin(seasons) & frame["game_type"].isin(GAME_TYPES)
    ].copy()
    frame = _drop_logged(frame, frame.duplicated("game_id", keep="last"), reject, "game", "duplicate_key")

    local = pd.to_datetime(
        frame["gameday"].astype(str) + " " + frame["gametime"].astype(str),
        errors="coerce",
    )
    frame["kickoff_utc"] = (
        local.dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT")
        .dt.tz_convert("UTC")
        .dt.tz_localize(None)
    )
    frame["game_date_local"] = pd.to_datetime(frame["gameday"], errors="coerce").dt.date
    frame = _drop_logged(frame, frame[["game_id", "kickoff_utc", "home_team", "away_team"]].isna().any(axis=1), reject, "game", "missing_required")

    for column in ("season", "week", "home_score", "away_score", "home_moneyline", "away_moneyline"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Int64")
    frame["overtime"] = pd.to_numeric(frame["overtime"], errors="coerce").map(
        lambda value: None if pd.isna(value) else bool(value)
    )
    frame = frame.rename(
        columns={"home_team": "home_team_code", "away_team": "away_team_code"}
    )
    frame["run_id"] = run_id
    frame["loaded_at_utc"] = loaded_at
    columns = [
        "game_id", "season", "game_type", "week", "game_date_local", "kickoff_utc",
        "home_team_code", "away_team_code", "home_score", "away_score", "overtime",
        "home_moneyline", "away_moneyline", "run_id", "loaded_at_utc",
    ]
    return frame[columns].reset_index(drop=True)


def events_from_envelopes(envelopes):
    """Flatten Gamma event pages while leaving each raw event unchanged."""
    events = []
    for envelope in envelopes:
        response = envelope.get("response") or {}
        events.extend(response.get("events") or [])
    return events


def _match_gamma_games(events, games):
    """Match Gamma markets to NFLverse using unordered teams and kickoff time."""
    gamma_games = moneyline_games(events)
    matches = {}
    for gamma in gamma_games:
        gamma_time = gamma["kickoff_utc"]
        if gamma_time is None:
            continue
        gamma_naive = gamma_time.astimezone(timezone.utc).replace(tzinfo=None)
        pair = {gamma["home"], gamma["away"]}
        candidates = games[
            games.apply(
                lambda row: {row["home_team_code"], row["away_team_code"]} == pair,
                axis=1,
            )
        ].copy()
        if candidates.empty:
            continue
        candidates["difference"] = (candidates["kickoff_utc"] - gamma_naive).abs()
        candidates = candidates[candidates["difference"] <= pd.Timedelta(hours=48)]
        if len(candidates) == 1:
            matches[gamma["slug"]] = candidates.iloc[0]["game_id"]
    return matches


def build_market_frames(events, games, run_id, loaded_at=None, reject=None):
    """Build market and outcome-token DataFrames from Gamma event pages."""
    loaded_at = loaded_at or loaded_at_utc()
    matches = _match_gamma_games(events, games)
    aliases = team_aliases()
    market_rows, token_rows = [], []

    for event in events:
        slug = event.get("slug", "")
        game_id = matches.get(slug)
        if not game_id:
            if reject and any(is_moneyline(item, slug) for item in event.get("markets") or []):
                reject("market", "game_unmatched", {"event_id": event.get("id"), "slug": slug})
            continue
        market = next(
            (item for item in event.get("markets") or [] if is_moneyline(item, slug)),
            None,
        )
        if market is None:
            continue
        outcomes = _json_list(market.get("outcomes"))
        token_ids = [str(value) for value in _json_list(market.get("clobTokenIds"))]
        prices = _json_list(market.get("outcomePrices"))
        if len(outcomes) != 2 or len(token_ids) != 2 or not all(token_ids):
            if reject:
                reject("market", "invalid_outcomes", market)
            continue
        if not market.get("id") or not market.get("conditionId"):
            if reject:
                reject("market", "missing_required", market)
            continue
        game_row = games.loc[games["game_id"] == game_id].iloc[0]
        expected_teams = {game_row["home_team_code"], game_row["away_team_code"]}
        if {aliases.get(_normalize_alias(o)) for o in outcomes} != expected_teams:
            if reject:
                reject("market", "outcome_team_unmapped", market)
            continue
        if any(not _valid_number(v, 0, 1) for v in prices):
            if reject:
                reject("market", "settlement_out_of_range", market)
            continue
        market_id = str(market.get("id"))
        market_rows.append(
            {
                "market_id": market_id,
                "game_id": game_id,
                "event_id": str(event.get("id")),
                "condition_id": market.get("conditionId"),
                "event_slug": slug,
                "event_title": event.get("title") or slug,
                "question": market.get("question") or event.get("title") or slug,
                "market_type": market.get("sportsMarketType") or "moneyline",
                "source_kickoff_utc": _mysql_datetime(
                    market.get("gameStartTime") or event.get("startTime")
                ),
                "trading_opened_at_utc": _mysql_datetime(
                    market.get("acceptingOrdersTimestamp")
                    or market.get("startDate")
                    or market.get("createdAt")
                ),
                "is_closed": bool(market.get("closed")),
                "closed_at_utc": _mysql_datetime(
                    market.get("closedTime") or event.get("closedTime")
                ),
                "resolution_status": market.get("umaResolutionStatus"),
                "volume_shares": pd.to_numeric(market.get("volumeNum"), errors="coerce"),
                "run_id": run_id,
                "loaded_at_utc": loaded_at,
            }
        )
        for index, (outcome, token_id) in enumerate(zip(outcomes, token_ids)):
            price = pd.to_numeric(prices[index], errors="coerce") if index < len(prices) else None
            team_code = aliases.get(_normalize_alias(outcome))
            if not team_code:
                continue
            settled = None if pd.isna(price) else float(price)
            token_rows.append(
                {
                    "token_id": token_id,
                    "market_id": market_id,
                    "outcome_index": index,
                    "outcome_label": str(outcome),
                    "team_code": team_code,
                    "settlement_price": settled,
                    "is_winner": settled == 1.0 if market.get("closed") and settled is not None else None,
                    "run_id": run_id,
                    "loaded_at_utc": loaded_at,
                }
            )

    markets = pd.DataFrame(market_rows, columns=[column.name for column in _market_columns()])
    tokens = pd.DataFrame(token_rows, columns=[column.name for column in _token_columns()])
    if not markets.empty:
        markets = _drop_logged(markets, markets.duplicated("market_id", keep="last"), reject, "market", "duplicate_key")
    if not tokens.empty:
        tokens = _drop_logged(tokens, tokens.duplicated("token_id", keep="last"), reject, "outcome_token", "duplicate_key")
        complete_markets = set(tokens.groupby("market_id").size().loc[lambda x: x == 2].index)
        markets = _drop_logged(markets, ~markets["market_id"].isin(complete_markets), reject, "market", "incomplete_outcomes").reset_index(drop=True)
        tokens = tokens[tokens["market_id"].isin(complete_markets)].reset_index(drop=True)
    return markets, tokens


def _market_columns():
    from pipeline.silver.tables import market

    return market.columns


def _token_columns():
    from pipeline.silver.tables import outcome_token

    return outcome_token.columns


def build_price_frame(envelope, price_source, run_id, loaded_at=None, reject=None):
    """Build price observations from one Bronze price-history page."""
    loaded_at = loaded_at or loaded_at_utc()
    params = envelope.get("params") or {}
    token_id = str(params.get("token_id") or "")
    rows = []
    for point in (envelope.get("response") or {}).get("data") or []:
        timestamp = pd.to_datetime(point.get("timestamp"), unit="s", utc=True, errors="coerce")
        price = pd.to_numeric(point.get("price"), errors="coerce")
        window = point.get("resolution_seconds") or params.get("bucket_seconds") or 0
        if not token_id or pd.isna(timestamp) or pd.isna(price):
            if reject:
                reject("price_observation", "missing_required", {"token_id": token_id, **point})
            continue
        if not _valid_number(price, 0, 1) or not _valid_number(window, 0) or float(window) != int(float(window)):
            if reject:
                reject("price_observation", "out_of_range", {"token_id": token_id, **point})
            continue
        rows.append(
            {
                "token_id": token_id,
                "price_source": price_source,
                "observed_at_utc": timestamp.tz_localize(None),
                "window_seconds": int(float(window)),
                "price": float(price),
                "run_id": run_id,
                "loaded_at_utc": loaded_at,
            }
        )
    frame = pd.DataFrame(rows, columns=[column.name for column in _price_columns()])
    keys = ["token_id", "price_source", "observed_at_utc", "window_seconds"]
    return _drop_logged(frame, frame.duplicated(keys, keep="last"), reject, "price_observation", "duplicate_key")


def _price_columns():
    from pipeline.silver.tables import price_observation

    return price_observation.columns


def _trade_dedup_key(row):
    values = (
        row.get("transaction_hash"), row.get("token_id"), row.get("proxy_wallet"),
        row.get("side"), row.get("size"), row.get("price"), row.get("timestamp"),
    )
    return hashlib.sha256("|".join(str(value) for value in values).encode()).hexdigest()


def build_trade_frames(envelope, run_id, loaded_at=None, reject=None):
    """Build wallet and trade DataFrames from one Bronze trade page."""
    loaded_at = loaded_at or loaded_at_utc()
    trade_rows = []
    for row in (envelope.get("response") or {}).get("data") or []:
        wallet = row.get("proxy_wallet")
        token_id = str(row.get("token_id") or "")
        timestamp = pd.to_datetime(row.get("timestamp"), unit="s", utc=True, errors="coerce")
        size = pd.to_numeric(row.get("size"), errors="coerce")
        price = pd.to_numeric(row.get("price"), errors="coerce")
        if not wallet or not token_id or not row.get("transaction_hash") or pd.isna(timestamp) or pd.isna(size) or pd.isna(price):
            if reject:
                reject("trade", "missing_required", row)
            continue
        if not _valid_number(price, 0, 1) or not _valid_number(size, 0) or str(row.get("side") or "").upper() not in {"BUY", "SELL"}:
            if reject:
                reject("trade", "invalid_range_or_side", row)
            continue
        trade_rows.append(
            {
                "transaction_hash": row.get("transaction_hash"),
                "token_id": token_id,
                "proxy_wallet": wallet,
                "side": str(row.get("side") or "").upper(),
                "size_shares": float(size),
                "price": float(price),
                "traded_at_utc": timestamp.tz_localize(None),
                "dedup_key": _trade_dedup_key(row),
                "run_id": run_id,
                "loaded_at_utc": loaded_at,
                "pseudonym": row.get("pseudonym") or None,
            }
        )
    trades = pd.DataFrame(trade_rows)
    if trades.empty:
        return (
            pd.DataFrame(columns=[column.name for column in _wallet_columns()]),
            pd.DataFrame(columns=[column.name for column in _trade_columns() if column.name != "trade_id"]),
        )
    trades = _drop_logged(trades, trades.duplicated("dedup_key", keep="last"), reject, "trade", "duplicate_key")
    wallets = (
        trades.sort_values("traded_at_utc")
        .groupby("proxy_wallet", as_index=False)
        .agg(first_seen_utc=("traded_at_utc", "min"), pseudonym=("pseudonym", "last"))
    )
    wallets["run_id"] = run_id
    wallets["loaded_at_utc"] = loaded_at
    wallets = wallets[[column.name for column in _wallet_columns()]]
    trades = trades.drop(columns="pseudonym")
    trades = trades[[column.name for column in _trade_columns() if column.name != "trade_id"]]
    return wallets, trades


def _wallet_columns():
    from pipeline.silver.tables import wallet

    return wallet.columns


def _trade_columns():
    from pipeline.silver.tables import trade

    return trade.columns


def _valid_number(value, minimum, maximum=None):
    try:
        number = float(value)
        return math.isfinite(number) and number >= minimum and (maximum is None or number <= maximum)
    except (ValueError, TypeError, OverflowError):
        return False


def _drop_logged(frame, mask, reject, entity, rule):
    if reject:
        for row in frame.loc[mask].to_dict("records"):
            # Pandas missing values are represented as JSON null in the log.
            row = {k: None if pd.isna(v) else v for k, v in row.items()}
            reject(entity, rule, row)
    return frame.loc[~mask].copy()
