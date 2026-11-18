# Defines the permanent MySQL table structure: column names, types, keys, and relationships.

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME


NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)


team = Table(
    "team",
    metadata,
    Column("team_code", String(3), primary_key=True),
    Column("team_name", String(50), nullable=False),
    Column("nickname", String(30), nullable=False),
    Column("conference", String(3), nullable=False),
    Column("division", String(10), nullable=False),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
)


game = Table(
    "game",
    metadata,
    Column("game_id", String(20), primary_key=True),
    Column("season", SmallInteger, nullable=False),
    Column("game_type", String(3), nullable=False),
    Column("week", SmallInteger, nullable=False),
    Column("game_date_local", Date, nullable=False),
    Column("kickoff_utc", DATETIME(fsp=6), nullable=False),
    Column("home_team_code", String(3), ForeignKey("team.team_code"), nullable=False),
    Column("away_team_code", String(3), ForeignKey("team.team_code"), nullable=False),
    Column("home_score", SmallInteger),
    Column("away_score", SmallInteger),
    Column("overtime", Boolean),
    Column("home_moneyline", SmallInteger),
    Column("away_moneyline", SmallInteger),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
    CheckConstraint("home_team_code <> away_team_code", name="different_teams"),
    CheckConstraint(
        "(home_score IS NULL AND away_score IS NULL) OR "
        "(home_score IS NOT NULL AND away_score IS NOT NULL)",
        name="scores_both_null_or_present",
    ),
)
Index("ix_game_season_week", game.c.season, game.c.week)
Index("ix_game_kickoff_utc", game.c.kickoff_utc)


market = Table(
    "market",
    metadata,
    Column("market_id", String(20), primary_key=True),
    Column("game_id", String(20), ForeignKey("game.game_id"), nullable=False),
    Column("event_id", String(20), nullable=False),
    Column("condition_id", String(66), nullable=False, unique=True),
    Column("event_slug", String(255), nullable=False),
    Column("event_title", String(255), nullable=False),
    Column("question", String(500), nullable=False),
    Column("market_type", String(30), nullable=False),
    Column("source_kickoff_utc", DATETIME(fsp=6)),
    Column("trading_opened_at_utc", DATETIME(fsp=6)),
    Column("is_closed", Boolean, nullable=False),
    Column("closed_at_utc", DATETIME(fsp=6)),
    Column("resolution_status", String(30)),
    Column("volume_shares", Numeric(20, 6)),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
)
Index("ix_market_game_id", market.c.game_id)
Index("ix_market_event_id", market.c.event_id)


outcome_token = Table(
    "outcome_token",
    metadata,
    Column("token_id", String(80), primary_key=True),
    Column("market_id", String(20), ForeignKey("market.market_id"), nullable=False),
    Column("outcome_index", SmallInteger, nullable=False),
    Column("outcome_label", String(100), nullable=False),
    Column("team_code", String(3), ForeignKey("team.team_code"), nullable=False),
    Column("settlement_price", Numeric(7, 6)),
    Column("is_winner", Boolean),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
    UniqueConstraint("market_id", "outcome_index", name="uq_outcome_token_market_index"),
    CheckConstraint("outcome_index IN (0, 1)", name="valid_outcome_index"),
    CheckConstraint(
        "settlement_price IS NULL OR settlement_price BETWEEN 0 AND 1",
        name="valid_settlement_price",
    ),
)
Index("ix_outcome_token_market_id", outcome_token.c.market_id)
Index("ix_outcome_token_team_code", outcome_token.c.team_code)


price_observation = Table(
    "price_observation",
    metadata,
    Column("token_id", String(80), ForeignKey("outcome_token.token_id"), primary_key=True),
    Column("price_source", String(30), primary_key=True),
    Column("observed_at_utc", DATETIME(fsp=6), primary_key=True),
    Column("window_seconds", Integer, primary_key=True),
    Column("price", Numeric(7, 6), nullable=False),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
    CheckConstraint("window_seconds >= 0", name="nonnegative_window"),
    CheckConstraint("price BETWEEN 0 AND 1", name="valid_price"),
)
Index("ix_price_observation_time", price_observation.c.observed_at_utc)


wallet = Table(
    "wallet",
    metadata,
    Column("proxy_wallet", String(42), primary_key=True),
    Column("pseudonym", String(100)),
    Column("first_seen_utc", DATETIME(fsp=6), nullable=False),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
)


trade = Table(
    "trade",
    metadata,
    Column("trade_id", BigInteger, primary_key=True, autoincrement=True),
    Column("transaction_hash", String(66)),
    Column("token_id", String(80), ForeignKey("outcome_token.token_id"), nullable=False),
    Column("proxy_wallet", String(42), ForeignKey("wallet.proxy_wallet"), nullable=False),
    Column("side", String(4), nullable=False),
    Column("size_shares", Numeric(20, 6), nullable=False),
    Column("price", Numeric(7, 6), nullable=False),
    Column("traded_at_utc", DATETIME(fsp=6), nullable=False),
    Column("dedup_key", String(64), nullable=False, unique=True),
    Column("run_id", String(64), nullable=False),
    Column("loaded_at_utc", DATETIME(fsp=6), nullable=False),
    CheckConstraint("side IN ('BUY', 'SELL')", name="valid_side"),
    CheckConstraint("size_shares > 0", name="positive_size"),
    CheckConstraint("price BETWEEN 0 AND 1", name="valid_price"),
)
Index("ix_trade_token_time", trade.c.token_id, trade.c.traded_at_utc)
Index("ix_trade_wallet_time", trade.c.proxy_wallet, trade.c.traded_at_utc)


def create_tables(engine):
    """Create the seven Silver tables in dependency order if they do not exist."""
    metadata.create_all(engine)
