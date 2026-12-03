"""Offline evidence for rejection records and existing text logging."""
import json
from contextlib import nullcontext

from pipeline.common.run_context import RejectionLog, get_logger
from pipeline.gold import build
from pipeline.silver.transforms import build_price_frame, build_trade_frames


def test_silver_rejects_bad_prices_and_duplicates(tmp_path):
    quality = RejectionLog(tmp_path, "silver_test", "silver")
    token = "1" * 77
    point = {"timestamp": 1757031600, "price": 0.6}
    envelope = {"params": {"token_id": token}, "response": {"data": [
        point, point, {**point, "price": 1.1}, {**point, "price": None},
        {**point, "price": float("inf")},
    ]}}
    frame = build_price_frame(envelope, "history_long", "silver_test", reject=quality.reject)
    records = [json.loads(line) for line in quality.path.read_text().splitlines()]
    assert len(frame) == 1 and frame.iloc[0].token_id == token
    assert len(records) == 4
    assert {r["rule"] for r in records} == {"out_of_range", "missing_required", "duplicate_key"}
    assert all(r["run_id"] == "silver_test" for r in records)
    assert records[2]["record"]["price"] is None  # valid JSON for infinity


def test_silver_trade_rejections(tmp_path):
    quality = RejectionLog(tmp_path, "trades_test", "silver")
    row = {"proxy_wallet": "0x1", "token_id": "2" * 77, "side": "BUY",
           "size": 2, "price": 0.4, "timestamp": 1757031600, "transaction_hash": "0xabc"}
    envelope = {"response": {"data": [row, row, {**row, "size": -1},
                                       {**row, "proxy_wallet": None}]}}
    wallets, trades = build_trade_frames(envelope, "trades_test", reject=quality.reject)
    assert len(wallets) == len(trades) == 1
    assert quality.counts == {"trade.invalid_range_or_side": 1,
                              "trade.missing_required": 1, "trade.duplicate_key": 1}


def test_gold_retains_failed_check_report(tmp_path, monkeypatch):
    class Connection:
        def execute(self, statement):
            pass

    class Engine:
        def begin(self):
            return nullcontext(Connection())

    monkeypatch.setattr(build, "table_counts", lambda conn: {"dim_game": 1})
    monkeypatch.setattr(build, "run_checks", lambda conn: {"trade reconciliation": -2, "other": 0})
    log = get_logger("gold_test", tmp_path)
    _, failed = build.build_gold(Engine(), tmp_path, log=log.info,
                                checks_only=True)
    assert failed == {"trade reconciliation": -2}
    text = (tmp_path / "gold_test.log").read_text()
    assert "FAIL  trade reconciliation (-2)" in text
    assert "PASS  other" in text
    assert not list(tmp_path.glob("*_rejections.jsonl"))


def test_rejections_share_directory_and_run_id_with_existing_logger(tmp_path):
    log = get_logger("silver_log_test", tmp_path)
    log.info("Existing progress message")
    rejections = RejectionLog(tmp_path, "silver_log_test", "silver")
    rejections.reject("trade", "missing_required", {"token_id": "1" * 77}, source="page.json")
    assert "Existing progress message" in (tmp_path / "silver_log_test.log").read_text()
    assert rejections.path == tmp_path / "silver_log_test_rejections.jsonl"
    entry = json.loads(rejections.path.read_text())
    assert entry["run_id"] == "silver_log_test" and entry["source"] == "page.json"
    assert not list(tmp_path.glob("*/summary.json"))
