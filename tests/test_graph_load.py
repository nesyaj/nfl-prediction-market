"""Offline tests for the Neo4j loader: manifest gate, conversions, and cleanup guard (no Neo4j)."""

import json
import logging
from datetime import datetime, timezone

import pytest

import pipeline.graph.load_neo4j as loader
from pipeline.graph.extract import TRADED_PROPS, write_jsonl_gz

LOG = logging.getLogger("test_graph_load")


def make_extract(tmp_path, status="validated"):
    files = {}
    for name in loader.FILES:
        files[name] = write_jsonl_gz(tmp_path / f"{name}.jsonl.gz", [{"x": 1}, {"x": 2}])
    manifest = {"run_id": "graph_extract_test", "status": status, "checks": [{"passed": True}],
                "traded_properties": TRADED_PROPS, "files": files,
                "gold_reference": {"trades": 2, "notional_usd": "8.0"}, "pregame_traded_rows": 1}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return manifest


# ---------------- manifest gate

def test_valid_manifest_passes(tmp_path):
    make_extract(tmp_path)
    assert loader.verify_manifest(tmp_path)["status"] == "validated"


def test_failed_manifest_is_refused(tmp_path):
    make_extract(tmp_path, status="failed")
    with pytest.raises(loader.ManifestError, match="not 'validated'"):
        loader.verify_manifest(tmp_path)


def test_missing_manifest_is_refused(tmp_path):
    with pytest.raises(loader.ManifestError, match="did not finish"):
        loader.verify_manifest(tmp_path)


def test_tampered_file_is_refused(tmp_path):
    make_extract(tmp_path)
    write_jsonl_gz(tmp_path / "traded.jsonl.gz", [{"x": 1}, {"x": 999}])
    with pytest.raises(loader.ManifestError, match="SHA-256"):
        loader.verify_manifest(tmp_path)


def test_changed_property_list_is_refused(tmp_path):
    manifest = make_extract(tmp_path)
    manifest["traded_properties"] = TRADED_PROPS[:-1]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(loader.ManifestError, match="29"):
        loader.verify_manifest(tmp_path)


def test_latest_validated_skips_failed(tmp_path):
    good, bad = tmp_path / "graph_extract_20261118T000000Z_a", tmp_path / "graph_extract_20261119T000000Z_b"
    good.mkdir(); bad.mkdir()
    (good / "manifest.json").write_text(json.dumps({"status": "validated"}))
    (bad / "manifest.json").write_text(json.dumps({"status": "failed"}))
    assert loader.latest_validated_extract(tmp_path) == good


# ---------------- conversions and Cypher shape

def test_conversions():
    assert loader.convert("pre_home_buy_shares", "10.500000") == 10.5
    assert loader.convert("notional_usd", "8.000000") == 8.0
    assert loader.convert("home_settlement_price", "0.500000") == 0.5
    assert loader.convert("first_trade_utc", "2026-10-11T12:00:00+00:00") == \
        datetime(2026, 10, 11, 12, tzinfo=timezone.utc)
    assert loader.convert("pre_first_trade_utc", None) is None
    assert loader.convert("trades", 3) == 3


def test_traded_props_are_exactly_the_29():
    row = {p: "0" if p.endswith(("_shares", "_usd")) else 1 for p in TRADED_PROPS}
    row.update({p: None for p in TRADED_PROPS if p.endswith("_utc")})
    row.update({"proxy_wallet": "0xa", "condition_id": "0xc", "game_id": "g", "market_count": 1})
    assert set(loader.props(row, TRADED_PROPS)) == set(TRADED_PROPS)


def test_cypher_overwrites_instead_of_incrementing():
    for label in loader.KEYS:
        assert "SET n = row" in loader.node_cypher(label)
    assert "SET r = row.props" in loader.TRADED_CYPHER
    assert "+=" not in loader.TRADED_CYPHER and "+ " not in loader.TRADED_CYPHER


def test_expected_counts_from_manifest(tmp_path):
    nodes, rels = loader.expected_counts(make_extract(tmp_path))
    assert set(nodes) == {"Team", "Week", "Game", "Market", "Trader"}
    assert set(rels) == {"TRADED", "FOR_GAME", "IN_WEEK", "HOME", "AWAY"}


# ---------------- batch writes and the cleanup guard

class FakeSession:
    def __init__(self, written_override=None):
        self.written_override = written_override

    def execute_write(self, fn):
        class Tx:
            def run(_, cypher, rows=None, **params):
                n = self.written_override if self.written_override is not None else len(rows)
                class R:
                    def single(_):
                        return {"written": n}
                return R()
        return fn(Tx())


def test_short_batch_write_stops_the_load():
    with pytest.raises(loader.LoadValidationError, match="wrote 1 of 2"):
        loader.write_batches(FakeSession(written_override=1), "UNWIND", [{}, {}], "L", "TRADED", LOG)


def _stats():
    return {"timings_seconds": {}, "cleanup_ran": False}


def test_cleanup_skipped_when_post_load_checks_fail(monkeypatch):
    calls = []
    monkeypatch.setattr(loader, "load", lambda *a: calls.append("load"))
    monkeypatch.setattr(loader, "validate_load",
                        lambda *a: [{"check": "x", "passed": False, "actual": 1, "expected": 2}])
    monkeypatch.setattr(loader, "cleanup", lambda *a: calls.append("cleanup"))
    stats = _stats()
    with pytest.raises(loader.LoadValidationError):
        loader.load_validate_cleanup(None, None, {}, "L", LOG, stats)
    assert calls == ["load"] and stats["cleanup_ran"] is False


def test_cleanup_skipped_when_load_raises(monkeypatch):
    calls = []
    def boom(*a):
        raise RuntimeError("connection lost mid-batch")
    monkeypatch.setattr(loader, "load", boom)
    monkeypatch.setattr(loader, "cleanup", lambda *a: calls.append("cleanup"))
    stats = _stats()
    with pytest.raises(RuntimeError):
        loader.load_validate_cleanup(None, None, {}, "L", LOG, stats)
    assert calls == [] and stats["cleanup_ran"] is False


def test_cleanup_runs_after_checks_pass(monkeypatch):
    calls = []
    ok = [{"check": "x", "passed": True, "actual": 1, "expected": 1}]
    monkeypatch.setattr(loader, "load", lambda *a: calls.append("load"))
    monkeypatch.setattr(loader, "validate_load", lambda *a: calls.append("validate") or ok)
    monkeypatch.setattr(loader, "cleanup", lambda *a: calls.append("cleanup") or {"nodes": 0})
    monkeypatch.setattr(loader, "validate_totals", lambda *a: calls.append("totals") or ok)
    stats = _stats()
    loader.load_validate_cleanup(None, None, {}, "L", LOG, stats)
    assert calls == ["load", "validate", "cleanup", "totals"] and stats["cleanup_ran"] is True
