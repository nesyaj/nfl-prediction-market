"""Offline tests for the Phase A Gold confirmation comparison."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "notebooks" / "trader_intelligence"))
import phase_a_confirm as confirm  # noqa: E402

BASE = {"generated_utc": "t1", "reconciliation": {"source": "local", "trades": 10},
        "trades": {"share": 0.1234, "notional": 1000.5},
        "outliers": {"top10_by_trades": [{"wallet": "a", "n": 2}, {"wallet": "b", "n": 1}]}}


def test_identical_except_ignored_fields():
    gold = {**BASE, "generated_utc": "t2", "reconciliation": {"source": "gold", "trades": 10, "server_version": "8.0"}}
    assert confirm.compare(BASE, gold)["differences"] == []


def test_float_tolerance_and_exact_ints():
    gold = {**BASE, "trades": {"share": 0.1234, "notional": 1000.5 * (1 + 1e-12)}}
    assert confirm.compare(BASE, gold)["differences"] == []
    gold = {**BASE, "reconciliation": {"source": "gold", "trades": 11}}
    assert [d["path"] for d in confirm.compare(BASE, gold)["differences"]] == ["reconciliation.trades"]


def test_rounded_share_difference_is_reported():
    gold = {**BASE, "trades": {"share": 0.1310, "notional": 1000.5}}
    assert [d["path"] for d in confirm.compare(BASE, gold)["differences"]] == ["trades.share"]


def test_outlier_lists_ignore_row_order_but_not_values():
    swapped = {**BASE, "outliers": {"top10_by_trades": [{"wallet": "b", "n": 1}, {"wallet": "a", "n": 2}]}}
    assert confirm.compare(BASE, swapped)["differences"] == []
    changed = {**BASE, "outliers": {"top10_by_trades": [{"wallet": "a", "n": 3}, {"wallet": "b", "n": 1}]}}
    assert confirm.compare(BASE, changed)["differences"]


def test_missing_key_is_a_difference():
    gold = {k: v for k, v in BASE.items() if k != "trades"}
    assert len(confirm.compare(BASE, gold)["differences"]) == 2
