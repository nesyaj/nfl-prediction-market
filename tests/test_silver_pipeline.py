"""Offline tests for the Silver connections and coordinator."""

from datetime import datetime, timezone
from io import BytesIO

from pipeline.silver.pipeline import incomplete_trade_keys
from pipeline.silver.rds_load import load_rds_config
from pipeline.silver.s3_connection import read_latest_bronze


class FakePaginator:
    def paginate(self, **kwargs):
        assert kwargs == {"Bucket": "bucket", "Prefix": "Bronze/"}
        return [
            {
                "Contents": [
                    {
                        "Key": "Bronze/old.json",
                        "LastModified": datetime(2026, 11, 1, tzinfo=timezone.utc),
                    }
                ]
            },
            {
                "Contents": [
                    {
                        "Key": "Bronze/new.json",
                        "LastModified": datetime(2026, 11, 2, tzinfo=timezone.utc),
                    }
                ]
            },
        ]


class FakeS3:
    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return FakePaginator()

    def get_object(self, **kwargs):
        assert kwargs == {"Bucket": "bucket", "Key": "Bronze/new.json"}
        return {"Body": BytesIO(b'{"ok": true}')}


def test_read_latest_bronze():
    key, data = read_latest_bronze(FakeS3(), "bucket", "Bronze")
    assert key == "Bronze/new.json"
    assert data == b'{"ok": true}'


def test_load_rds_config(monkeypatch):
    monkeypatch.setenv("MYSQL_HOST", "db.example")
    monkeypatch.setenv("MYSQL_DATABASE", "polymarket")
    monkeypatch.setenv("MYSQL_USER", "user")
    monkeypatch.setenv("MYSQL_PASSWORD", "secret")

    config = load_rds_config()
    assert config["host"] == "db.example"
    assert config["port"] == 3306
    assert config["database"] == "polymarket"


def test_incomplete_trade_keys_skips_complete_markets():
    keys = [
        "Bronze/trades/run_id=x/nfl-a-b-2026-01-01/p0000.json",
        "Bronze/trades/run_id=x/nfl-c-d-2026-01-02/p0000.json",
    ]
    expected = {
        "nfl-a-b-2026-01-01": 1000,
        "nfl-c-d-2026-01-02": 500,
    }
    loaded = {
        "nfl-a-b-2026-01-01": 1000,
        "nfl-c-d-2026-01-02": 200,
    }
    assert incomplete_trade_keys(keys, expected, loaded) == [keys[1]]
