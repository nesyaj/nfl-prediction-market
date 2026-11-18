"""Tests for the one-command Ingest coordinator."""

from pipeline.ingest.run_all import ingest_commands, run_all


def test_ingest_commands_are_in_required_order():
    commands = ingest_commands([2025, 2026])
    modules = [command[2] for command in commands]
    assert modules == [
        "pipeline.ingest.nflverse",
        "pipeline.ingest.gamma_events",
        "pipeline.ingest.trades",
        "pipeline.ingest.trades",
        "pipeline.ingest.prices_history",
        "pipeline.ingest.prices_history",
        "pipeline.ingest.prices_fine_2026",
    ]


def test_fine_prices_only_run_when_2026_is_selected():
    modules = [command[2] for command in ingest_commands([2025])]
    assert "pipeline.ingest.prices_fine_2026" not in modules


def test_run_all_executes_every_command(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "pipeline.ingest.run_all.subprocess.run",
        lambda command, check: calls.append((command, check)),
    )
    expected = ingest_commands([2025])
    run_all([2025])
    assert calls == [(command, True) for command in expected]
