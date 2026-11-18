"""Offline validation for the Silver SQLAlchemy schema."""

from sqlalchemy.dialects.mysql import dialect
from sqlalchemy.schema import CreateTable

from pipeline.silver.tables import metadata


EXPECTED_TABLES = {
    "team",
    "game",
    "market",
    "outcome_token",
    "price_observation",
    "wallet",
    "trade",
}


def test_exactly_seven_dashboard_tables_are_defined():
    assert set(metadata.tables) == EXPECTED_TABLES


def test_long_token_ids_are_stored_as_strings():
    assert metadata.tables["outcome_token"].c.token_id.type.length == 80
    assert metadata.tables["price_observation"].c.token_id.type.length == 80
    assert metadata.tables["trade"].c.token_id.type.length == 80


def test_every_loaded_row_keeps_its_run_id():
    for table in metadata.tables.values():
        assert table.c.run_id.type.length == 64
        assert table.c.run_id.nullable is False
        assert table.c.loaded_at_utc.type.fsp == 6
        assert table.c.loaded_at_utc.nullable is False


def test_expected_foreign_keys_are_defined():
    foreign_keys = {
        str(foreign_key.column)
        for table in metadata.tables.values()
        for foreign_key in table.foreign_keys
    }
    assert foreign_keys == {
        "team.team_code",
        "game.game_id",
        "market.market_id",
        "outcome_token.token_id",
        "wallet.proxy_wallet",
    }


def test_every_table_compiles_for_mysql():
    for table in metadata.sorted_tables:
        sql = str(CreateTable(table).compile(dialect=dialect()))
        assert f"CREATE TABLE {table.name}" in sql
