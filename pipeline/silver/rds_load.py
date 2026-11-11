# Connects to RDS and pushes each filled DataFrame into its corresponding MySQL table.

import os

import pandas as pd

from pipeline.common.settings import load_env_file


def load_rds_config():
    """Load the RDS MySQL settings from .env."""
    load_env_file()
    required = ("MYSQL_HOST", "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"Set these values in .env: {', '.join(missing)}")
    return {
        "host": os.environ["MYSQL_HOST"],
        "port": int(os.environ.get("MYSQL_PORT") or 3306),
        "database": os.environ["MYSQL_DATABASE"],
        "user": os.environ["MYSQL_USER"],
        "password": os.environ["MYSQL_PASSWORD"],
    }


def create_rds_engine(config=None):
    """Create the SQLAlchemy connection engine for RDS MySQL."""
    from sqlalchemy import create_engine
    from sqlalchemy.engine import URL

    config = config or load_rds_config()
    url = URL.create(
        "mysql+pymysql",
        username=config["user"],
        password=config["password"],
        host=config["host"],
        port=config["port"],
        database=config["database"],
    )
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 15,
            "charset": "utf8mb4",
            "init_command": "SET time_zone = '+00:00'",
        },
    )


def _database_value(value):
    """Convert pandas and NumPy scalar values to DBAPI-friendly values."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return value.item() if hasattr(value, "item") else value


def upsert_frame(engine, table, frame, chunk_size=1000):
    """Insert new rows and update existing rows from one pandas DataFrame."""
    from sqlalchemy import func
    from sqlalchemy.dialects.mysql import insert

    if frame.empty:
        return 0
    records = [
        {column: _database_value(value) for column, value in row.items()}
        for row in frame.to_dict("records")
    ]
    with engine.begin() as connection:
        for start in range(0, len(records), chunk_size):
            statement = insert(table).values(records[start:start + chunk_size])
            updates = {
                column.name: statement.inserted[column.name]
                for column in table.columns
                if not column.primary_key and column.name != "trade_id"
            }
            if table.name == "wallet":
                updates["first_seen_utc"] = func.least(
                    table.c.first_seen_utc, statement.inserted.first_seen_utc
                )
                updates["pseudonym"] = func.coalesce(
                    statement.inserted.pseudonym, table.c.pseudonym
                )
            connection.execute(statement.on_duplicate_key_update(**updates))
    return len(records)


def insert_ignore_frame(engine, table, frame, chunk_size=5000):
    """Insert immutable fact rows and ignore rows whose unique key already exists."""
    from sqlalchemy.dialects.mysql import insert

    if frame.empty:
        return 0
    records = [
        {column: _database_value(value) for column, value in row.items()}
        for row in frame.to_dict("records")
    ]
    with engine.begin() as connection:
        for start in range(0, len(records), chunk_size):
            statement = insert(table).values(records[start:start + chunk_size])
            connection.execute(statement.prefix_with("IGNORE"))
    return len(records)
