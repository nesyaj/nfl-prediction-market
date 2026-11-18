# Extracts the Neo4j wallet-graph projection from Gold and validates it against Gold.
#
#   python -m pipeline.graph.extract
#
# Read-only: one consistent-snapshot, READ ONLY transaction on RDS; nothing is written to MySQL.
# Output: data/local/graph/<run_id>/ with one .jsonl.gz file per node/relationship type and a
# manifest.json written LAST. The manifest says status "validated" only if every check passes.
# The Neo4j loader (Milestone 3) must refuse any extract whose manifest is not "validated".
# Design and formulas: docs/data_model/graph.md

import argparse
import gzip
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal

SCOPE = {"season": 2026, "game_type": "REG"}   # v1 scope (approved 2026-11-17)
WINDOWS = ("pre", "post")                      # pre = fact_trade.is_pregame
OUTCOMES = ("home", "away")                    # via dim_outcome.is_home_team
SIDES = ("buy", "sell")

TOTAL_PROPS = ["trades", "notional_usd", "tokens_traded", "first_trade_utc", "last_trade_utc"]
WINDOW_PROPS = [f"{w}_{p}" for w in WINDOWS
                for p in ("trades", "notional_usd", "first_trade_utc", "last_trade_utc")]
FLOW_PROPS = [f"{w}_{o}_{s}_{m}" for w in WINDOWS for o in OUTCOMES for s in SIDES
              for m in ("shares", "notional_usd")]
TRADED_PROPS = TOTAL_PROPS + WINDOW_PROPS + FLOW_PROPS          # 29 stored properties

# Shared scope filter. Gold surrogate keys are used only inside these queries (D-026).
SCOPE_WHERE = "g.season = %(season)s AND g.game_type = %(game_type)s"


# ------------------------------------------------------------------ SQL

def traded_sql():
    """One row per wallet x market (= wallet x game in v1), with the 29 TRADED properties."""
    window_cond = {"pre": "ft.is_pregame = 1", "post": "ft.is_pregame = 0"}
    outcome_cond = {"home": "o.is_home_team = 1", "away": "o.is_home_team = 0"}
    measure_col = {"shares": "ft.size_shares", "notional_usd": "ft.notional_usd"}

    cols = []
    for w in WINDOWS:
        c = window_cond[w]
        cols += [
            f"SUM(CASE WHEN {c} THEN 1 ELSE 0 END) AS {w}_trades",
            f"SUM(CASE WHEN {c} THEN ft.notional_usd ELSE 0 END) AS {w}_notional_usd",
            f"MIN(CASE WHEN {c} THEN ft.traded_at_utc END) AS {w}_first_trade_utc",
            f"MAX(CASE WHEN {c} THEN ft.traded_at_utc END) AS {w}_last_trade_utc",
        ]
    for w in WINDOWS:
        for o in OUTCOMES:
            for s in SIDES:
                for m, col in measure_col.items():
                    cond = f"{window_cond[w]} AND {outcome_cond[o]} AND ft.side = '{s.upper()}'"
                    cols.append(f"SUM(CASE WHEN {cond} THEN {col} ELSE 0 END) AS {w}_{o}_{s}_{m}")

    return f"""
SELECT w.proxy_wallet,
       o.condition_id,
       g.game_id,
       COUNT(DISTINCT o.market_id)    AS market_count,
       COUNT(*)                       AS trades,
       SUM(ft.notional_usd)           AS notional_usd,
       COUNT(DISTINCT ft.outcome_key) AS tokens_traded,
       MIN(ft.traded_at_utc)          AS first_trade_utc,
       MAX(ft.traded_at_utc)          AS last_trade_utc,
       {(','+chr(10)+'       ').join(cols)}
FROM gold.fact_trade ft
JOIN gold.dim_outcome o ON o.outcome_key = ft.outcome_key
JOIN gold.dim_game    g ON g.game_key    = ft.game_key
JOIN gold.dim_wallet  w ON w.wallet_key  = ft.wallet_key
WHERE {SCOPE_WHERE}
GROUP BY w.proxy_wallet, o.condition_id, g.game_id
"""


TRADERS_SQL = f"""
SELECT DISTINCT w.proxy_wallet, w.first_seen_utc
FROM gold.agg_wallet_game a
JOIN gold.dim_wallet w ON w.wallet_key = a.wallet_key
JOIN gold.dim_game   g ON g.game_key   = a.game_key
WHERE {SCOPE_WHERE}
"""

# Only games with at least one trade are in the graph (unplayed games have none).
GAMES_SQL = f"""
SELECT g.game_id, g.season, g.week, g.game_type, g.kickoff_utc,
       g.home_score, g.away_score,
       ht.team_code AS home_team_code, awt.team_code AS away_team_code,
       wt.team_code AS winner_team_code
FROM gold.dim_game g
JOIN gold.dim_team ht ON ht.team_key = g.home_team_key
JOIN gold.dim_team awt ON awt.team_key = g.away_team_key
LEFT JOIN gold.dim_team wt ON wt.team_key = g.winner_team_key
WHERE {SCOPE_WHERE}
  AND EXISTS (SELECT 1 FROM gold.agg_wallet_game a WHERE a.game_key = g.game_key)
"""

# Two dim_outcome rows per market, pivoted to home/away. Counts let validation catch bad shapes.
MARKETS_SQL = f"""
SELECT o.condition_id,
       MIN(o.market_id)  AS market_id,
       COUNT(DISTINCT o.market_id) AS market_ids,
       MIN(o.event_slug) AS event_slug,
       MIN(o.question)   AS question,
       g.game_id,
       COUNT(*)          AS tokens,
       SUM(o.is_home_team) AS home_tokens,
       MAX(CASE WHEN o.is_home_team = 1 THEN o.token_id END)         AS home_token_id,
       MAX(CASE WHEN o.is_home_team = 0 THEN o.token_id END)         AS away_token_id,
       MAX(CASE WHEN o.is_home_team = 1 THEN o.settlement_price END) AS home_settlement_price,
       MAX(CASE WHEN o.is_home_team = 0 THEN o.settlement_price END) AS away_settlement_price,
       MAX(CASE WHEN o.is_home_team = 1 THEN t.team_code END)        AS home_team_code,
       MAX(CASE WHEN o.is_home_team = 0 THEN t.team_code END)        AS away_team_code
FROM gold.dim_outcome o
JOIN gold.dim_game g ON g.game_key = o.game_key
JOIN gold.dim_team t ON t.team_key = o.team_key
WHERE {SCOPE_WHERE}
  AND EXISTS (SELECT 1 FROM gold.agg_wallet_game a WHERE a.game_key = g.game_key)
GROUP BY o.condition_id, g.game_id
"""

TEAMS_SQL = "SELECT team_code, team_name, conference, division FROM gold.dim_team"

# Gold reference values that the extract must reproduce exactly.
AGG_SQL = f"""
SELECT w.proxy_wallet, g.game_id, a.trades, a.volume_usd, a.tokens_traded,
       a.first_trade_utc, a.last_trade_utc
FROM gold.agg_wallet_game a
JOIN gold.dim_wallet w ON w.wallet_key = a.wallet_key
JOIN gold.dim_game   g ON g.game_key   = a.game_key
WHERE {SCOPE_WHERE}
"""

FACT_TOTALS_SQL = f"""
SELECT COUNT(*) AS trades, SUM(ft.notional_usd) AS notional_usd,
       COUNT(DISTINCT ft.wallet_key) AS wallets, COUNT(DISTINCT ft.game_key) AS games
FROM gold.fact_trade ft
JOIN gold.dim_game g ON g.game_key = ft.game_key
WHERE {SCOPE_WHERE}
"""


# ------------------------------------------------------------------ pure transforms

def settlement(home_price, away_price, home_team, away_team):
    """Return (settlement_status, winner_team_code) from the two settlement prices."""
    if home_price is None or away_price is None:
        return "unresolved", None
    prices = (Decimal(home_price), Decimal(away_price))
    if prices == (Decimal("0.5"), Decimal("0.5")):
        return "tie", None
    if prices == (Decimal(1), Decimal(0)):
        return "resolved", home_team
    if prices == (Decimal(0), Decimal(1)):
        return "resolved", away_team
    return "invalid", None


def week_id(season, week):
    return f"{int(season)}_W{int(week):02d}"


def build_markets(rows):
    markets = []
    for r in rows:
        status, winner = settlement(r["home_settlement_price"], r["away_settlement_price"],
                                    r["home_team_code"], r["away_team_code"])
        markets.append({**r, "settlement_status": status, "winner_team_code": winner})
    return markets


def build_games(rows):
    games = []
    for r in rows:
        played = r["home_score"] is not None and r["away_score"] is not None
        games.append({**r, "week_id": week_id(r["season"], r["week"]),
                      "is_tie": played and r["home_score"] == r["away_score"]})
    return games


def build_weeks(games):
    seen = {}
    for g in games:
        seen[g["week_id"]] = {"week_id": g["week_id"], "season": g["season"], "week": g["week"]}
    return sorted(seen.values(), key=lambda w: w["week_id"])


# ------------------------------------------------------------------ validation

def _check(results, name, bad, detail=""):
    results.append({"check": name, "passed": bad == 0, "failures": bad, "detail": detail})


def validate(data, agg_rows, fact_totals, scope=SCOPE):
    """Return (checks, rejections). Every check must pass for the extract to be 'validated'."""
    traded, traders, markets = data["traded"], data["traders"], data["markets"]
    games, weeks, teams = data["games"], data["weeks"], data["teams"]
    checks, rejections = [], []

    def reject(rule, key, detail=""):
        rejections.append({"rule": rule, "key": key, "detail": detail})

    # V1 uniqueness of the TRADED grain, and no market collapse
    pair_counts = Counter((r["proxy_wallet"], r["condition_id"]) for r in traded)
    game_pair_counts = Counter((r["proxy_wallet"], r["game_id"]) for r in traded)
    dup_pairs = sum(1 for c in pair_counts.values() if c > 1)
    dup_game_pairs = sum(1 for c in game_pair_counts.values() if c > 1)
    multi_market = sum(1 for r in traded if r["market_count"] != 1)
    _check(checks, "TRADED unique per wallet x market", dup_pairs)
    _check(checks, "TRADED unique per wallet x game (no market collapse)", dup_game_pairs)
    _check(checks, "each TRADED row covers exactly 1 market_id", multi_market)

    # V2/V3 row-by-row reconciliation with gold.agg_wallet_game
    agg = {(a["proxy_wallet"], a["game_id"]): a for a in agg_rows}
    ext = {(r["proxy_wallet"], r["game_id"]): r for r in traded}
    missing = set(agg) - set(ext)
    extra = set(ext) - set(agg)
    for k in sorted(missing)[:50]:
        reject("missing_vs_agg", list(k))
    for k in sorted(extra)[:50]:
        reject("extra_vs_agg", list(k))
    _check(checks, "TRADED rows = agg_wallet_game rows", abs(len(traded) - len(agg_rows)),
           f"extract {len(traded):,} vs agg {len(agg_rows):,}")
    _check(checks, "every agg_wallet_game row is in the extract", len(missing))
    _check(checks, "every extract row is in agg_wallet_game", len(extra))

    field_pairs = [("trades", "trades"), ("notional_usd", "volume_usd"),
                   ("tokens_traded", "tokens_traded"), ("first_trade_utc", "first_trade_utc"),
                   ("last_trade_utc", "last_trade_utc")]
    for mine, theirs in field_pairs:
        bad = 0
        for k in set(agg) & set(ext):
            if ext[k][mine] != agg[k][theirs]:
                bad += 1
                if bad <= 20:
                    reject(f"{mine}_mismatch", list(k), f"{ext[k][mine]} vs {agg[k][theirs]}")
        _check(checks, f"per-row {mine} = agg_wallet_game.{theirs}", bad)

    # V4 totals against gold.fact_trade
    sum_trades = sum(r["trades"] for r in traded)
    sum_notional = sum((r["notional_usd"] for r in traded), Decimal(0))
    _check(checks, "sum(trades) = fact_trade rows", abs(sum_trades - fact_totals["trades"]),
           f"{sum_trades:,} vs {fact_totals['trades']:,}")
    _check(checks, "sum(notional_usd) = fact_trade notional",
           int(sum_notional != fact_totals["notional_usd"]),
           f"{sum_notional} vs {fact_totals['notional_usd']}")
    _check(checks, "traders = distinct fact_trade wallets",
           abs(len(traders) - fact_totals["wallets"]), f"{len(traders):,} vs {fact_totals['wallets']:,}")
    _check(checks, "games = distinct fact_trade games",
           abs(len(games) - fact_totals["games"]), f"{len(games)} vs {fact_totals['games']}")

    # V5 internal consistency of the 29 properties
    game_by_id = {g["game_id"]: g for g in games}
    bad_split = bad_flow = bad_tokens = bad_window_time = 0
    for r in traded:
        key = [r["proxy_wallet"], r["condition_id"]]
        if (r["pre_trades"] + r["post_trades"] != r["trades"]
                or r["pre_notional_usd"] + r["post_notional_usd"] != r["notional_usd"]):
            bad_split += 1
            reject("window_split", key)
        flow_notional = sum((r[p] for p in FLOW_PROPS if p.endswith("notional_usd")), Decimal(0))
        if flow_notional != r["notional_usd"]:
            bad_flow += 1
            reject("flow_notional", key, f"{flow_notional} vs {r['notional_usd']}")
        outcomes_seen = sum(
            1 for o in OUTCOMES
            if any(r[f"{w}_{o}_{s}_shares"] > 0 for w in WINDOWS for s in SIDES))
        if outcomes_seen != r["tokens_traded"]:
            bad_tokens += 1
            reject("tokens_traded", key)
        kickoff = game_by_id.get(r["game_id"], {}).get("kickoff_utc")
        if kickoff is not None:
            if (r["pre_last_trade_utc"] is not None and r["pre_last_trade_utc"] >= kickoff) or \
               (r["post_first_trade_utc"] is not None and r["post_first_trade_utc"] < kickoff):
                bad_window_time += 1
                reject("window_vs_kickoff", key)
    _check(checks, "pre + post = totals (trades, notional)", bad_split)
    _check(checks, "home/away buy/sell notional sums to notional_usd", bad_flow)
    _check(checks, "tokens_traded matches outcomes with shares", bad_tokens)
    _check(checks, "pre trades before kickoff, post at or after", bad_window_time)

    # V6 referential integrity (every relationship endpoint exists, no orphans)
    trader_ids = {t["proxy_wallet"] for t in traders}
    market_ids = {m["condition_id"] for m in markets}
    team_ids = {t["team_code"] for t in teams}
    week_ids = {w["week_id"] for w in weeks}
    _check(checks, "TRADED wallet exists as Trader",
           sum(1 for r in traded if r["proxy_wallet"] not in trader_ids))
    _check(checks, "TRADED market exists as Market",
           sum(1 for r in traded if r["condition_id"] not in market_ids))
    _check(checks, "no Trader without TRADED",
           len(trader_ids - {r["proxy_wallet"] for r in traded}))
    _check(checks, "no Market without TRADED",
           len(market_ids - {r["condition_id"] for r in traded}))
    _check(checks, "Market game exists as Game",
           sum(1 for m in markets if m["game_id"] not in game_by_id))
    _check(checks, "Game week exists as Week",
           sum(1 for g in games if g["week_id"] not in week_ids))
    _check(checks, "Game home/away teams exist as Team",
           sum(1 for g in games if g["home_team_code"] not in team_ids
               or g["away_team_code"] not in team_ids))

    # V7 market shape and settlement
    bad_shape = [m for m in markets if m["tokens"] != 2 or m["home_tokens"] != 1 or m["market_ids"] != 1]
    for m in bad_shape:
        reject("market_shape", m["condition_id"])
    _check(checks, "each Market has 1 market_id, 2 tokens, 1 home token", len(bad_shape))
    markets_per_game = Counter(m["game_id"] for m in markets)
    _check(checks, "Markets and Games are 1:1",
           sum(1 for c in markets_per_game.values() if c != 1) + abs(len(markets) - len(games)))
    invalid = [m for m in markets if m["settlement_status"] == "invalid"]
    for m in invalid:
        reject("settlement_invalid", m["condition_id"],
               f"{m['home_settlement_price']} / {m['away_settlement_price']}")
    _check(checks, "settlement prices are 1/0, 0/1, 0.5/0.5, or NULL", len(invalid))
    team_mismatch = sum(
        1 for m in markets
        if m["game_id"] in game_by_id and (
            m["home_team_code"] != game_by_id[m["game_id"]]["home_team_code"]
            or m["away_team_code"] != game_by_id[m["game_id"]]["away_team_code"]))
    _check(checks, "Market token teams match Game home/away", team_mismatch)
    winner_mismatch = sum(
        1 for m in markets
        if m["game_id"] in game_by_id and m["settlement_status"] != "unresolved"
        and (m["winner_team_code"] != game_by_id[m["game_id"]]["winner_team_code"]
             or (m["settlement_status"] == "tie") != game_by_id[m["game_id"]]["is_tie"]))
    _check(checks, "Market winner/tie agrees with Game score (D-025)", winner_mismatch)

    # V8 scope
    _check(checks, f"all games are season {scope['season']} {scope['game_type']}",
           sum(1 for g in games if g["season"] != scope["season"]
               or g["game_type"] != scope["game_type"]))
    return checks, rejections


# ------------------------------------------------------------------ IO

def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)                       # exact; the loader converts
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc).isoformat()   # gold DATETIME(6) is UTC
    raise TypeError(f"Cannot serialize {type(value)}")


def write_jsonl_gz(path, rows):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, default=_json_default, sort_keys=True) + "\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"file": path.name, "rows": len(rows), "sha256": digest}


def fetch_all(cursor, sql, params=None):
    cursor.execute(sql, params)
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def normalize_traded(rows):
    """MySQL returns SUM(CASE ... 1) as Decimal; make counts ints so comparisons are exact."""
    for r in rows:
        for p in ("trades", "tokens_traded", "market_count", "pre_trades", "post_trades"):
            r[p] = int(r[p])
    return rows


def extract(raw_conn, scope=SCOPE):
    """Run every query in one READ ONLY, consistent-snapshot transaction."""
    cur = raw_conn.cursor()
    try:
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET time_zone = '+00:00'")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        data = {
            "traded": normalize_traded(fetch_all(cur, traded_sql(), scope)),
            "traders": fetch_all(cur, TRADERS_SQL, scope),
            "games": build_games(fetch_all(cur, GAMES_SQL, scope)),
            "markets": build_markets(fetch_all(cur, MARKETS_SQL, scope)),
            "teams": fetch_all(cur, TEAMS_SQL),
        }
        agg_rows = fetch_all(cur, AGG_SQL, scope)
        for a in agg_rows:
            a["trades"], a["tokens_traded"] = int(a["trades"]), int(a["tokens_traded"])
        totals = fetch_all(cur, FACT_TOTALS_SQL, scope)[0]
        totals = {k: (int(v) if k != "notional_usd" else v) for k, v in totals.items()}
    finally:
        raw_conn.rollback()                     # read-only: nothing to commit
        cur.close()
    # Teams: only those playing in scope games
    used = {g["home_team_code"] for g in data["games"]} | {g["away_team_code"] for g in data["games"]}
    data["teams"] = [t for t in data["teams"] if t["team_code"] in used]
    data["weeks"] = build_weeks(data["games"])
    return data, agg_rows, totals


def main():
    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso
    from pipeline.common.settings import REPO_ROOT
    from pipeline.silver.rds_load import create_rds_engine

    parser = argparse.ArgumentParser(description="Extract and validate the Neo4j projection from Gold")
    parser.parse_args()

    run_id = new_run_id("graph_extract")
    log = get_logger(run_id, REPO_ROOT / "data" / "local" / "logs")
    out_dir = REPO_ROOT / "data" / "local" / "graph" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    started = utc_now_iso()

    engine = create_rds_engine()
    raw = engine.raw_connection()
    try:
        data, agg_rows, totals = extract(raw)
    finally:
        raw.close()
        engine.dispose()
    log.info("Extracted: " + ", ".join(f"{k} {len(v):,}" for k, v in data.items()))

    checks, rejections = validate(data, agg_rows, totals)
    failed = [c for c in checks if not c["passed"]]
    for c in checks:
        log.info(f"{'PASS' if c['passed'] else 'FAIL'}  {c['check']}"
                 + (f" ({c['failures']})" if c["failures"] else "")
                 + (f"  [{c['detail']}]" if c["detail"] else ""))

    files = {name: write_jsonl_gz(out_dir / f"{name}.jsonl.gz", rows) for name, rows in data.items()}
    if rejections:
        files["rejections"] = write_jsonl_gz(out_dir / "rejections.jsonl.gz", rejections)

    settlement_counts = Counter(m["settlement_status"] for m in data["markets"])
    manifest = {
        "run_id": run_id,
        "status": "validated" if not failed else "failed",
        "scope": SCOPE,
        "source": "RDS MySQL schema gold (read-only, consistent snapshot)",
        "started_utc": started,
        "finished_utc": utc_now_iso(),
        "traded_properties": TRADED_PROPS,
        "gold_reference": {"agg_wallet_game_rows": len(agg_rows), **totals},
        "week_range": [data["weeks"][0]["week"], data["weeks"][-1]["week"]] if data["weeks"] else None,
        "settlement_status_counts": dict(settlement_counts),
        "pregame_traded_rows": sum(1 for r in data["traded"] if r["pre_trades"] > 0),
        "checks": checks,
        "rejections": len(rejections),
        "files": files,
    }
    # Written last: a manifest only exists once every file is complete.
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=_json_default))
    log.info(f"Manifest: {out_dir / 'manifest.json'} status={manifest['status']}")
    if failed:
        log.error(f"{len(failed)} check(s) failed; this extract must not be loaded.")
        return 1
    log.info(f"All {len(checks)} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
