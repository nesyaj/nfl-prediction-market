"""Local stand-in for gold: rebuild gold-shaped tables from local bronze + the validated graph extract.

Used for development and tests when RDS is not reachable. The rebuild must reconcile EXACTLY to the
extract manifest's gold reference and to every TRADED row, or it raises. Phase A confirmed that this
rebuild matches gold on all 585 profile values (2026-11-18).

Known difference from gold: gold.fact_checkpoint_price breaks ties between trades at the same
second with the largest gold trade_key (silver load order). Locally the order is bronze page order,
so the close price (and only D3 close_drift_prob) can differ for markets with tied last trades.
Measured against gold on 2026-11-18: 4 markets, 787 wallets, differences of at most 0.01.

No pseudonyms or profile fields are read (gold PII rule).
"""

import glob
import gzip
import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
GRAPH_ROOT = REPO / "data" / "local" / "graph"
BRONZE_TRADES = REPO / "data/bronze/Bronze/polymarket_data/trades/season=2026/*/*/*/p*.json"
Q6 = Decimal("0.000001")


def read_jsonl_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def dedup_key(r):
    # Same key as pipeline/silver/transforms.py::_trade_dedup_key
    vals = (r.get("transaction_hash"), r.get("token_id"), r.get("proxy_wallet"),
            r.get("side"), r.get("size"), r.get("price"), r.get("timestamp"))
    return hashlib.sha256("|".join(str(v) for v in vals).encode()).hexdigest()


def q6(value):
    """Round as silver stores it: bronze prices can carry 10 decimals; silver keeps DECIMAL(7,6)."""
    return Decimal(str(float(value))).quantize(Q6, ROUND_HALF_UP)


def gold_notional(size, price):
    """gold.fact_trade.notional_usd = size_shares * price, stored DECIMAL(20,6)."""
    return (q6(size) * q6(price)).quantize(Q6, ROUND_HALF_UP)


def latest_validated_extract(graph_root=GRAPH_ROOT):
    for path in sorted(graph_root.glob("graph_extract_*/manifest.json"), reverse=True):
        if json.loads(path.read_text()).get("status") == "validated":
            return path.parent
    raise RuntimeError(f"No validated graph extract under {graph_root}")


def read_extract(extract_dir=None):
    extract_dir = extract_dir or latest_validated_extract()
    manifest = json.loads((extract_dir / "manifest.json").read_text())
    if manifest.get("status") != "validated":
        raise RuntimeError(f"{extract_dir.name} is not validated")
    frames = {n: pd.DataFrame(read_jsonl_gz(extract_dir / f"{n}.jsonl.gz"))
              for n in ("markets", "games", "traded", "traders", "teams")}
    return extract_dir, manifest, frames


def rebuild_trades(frames, pattern=BRONZE_TRADES):
    """Gold fact_trade rows (2026 REG) from bronze. Columns include exact Decimal size, price, notional."""
    markets, games = frames["markets"], frames["games"]
    token = {}
    for m in markets.itertuples():
        token[m.home_token_id] = (m.game_id, True)
        token[m.away_token_id] = (m.game_id, False)

    rows = {}
    for page in sorted(glob.glob(str(pattern))):          # sorted = later runs overwrite (keep last)
        data = (json.loads(Path(page).read_text()).get("response") or {}).get("data") or []
        for r in data:
            tok = str(r.get("token_id") or "")
            if tok not in token or not r.get("proxy_wallet") or None in (r.get("size"), r.get("price"), r.get("timestamp")):
                continue
            game_id, is_home = token[tok]
            key = dedup_key(r)
            rows.pop(key, None)                            # keep last, and move it to the end (load order)
            rows[key] = (r["proxy_wallet"], tok, game_id, is_home, str(r["side"]).upper(),
                         q6(r["size"]), q6(r["price"]), gold_notional(r["size"], r["price"]), int(r["timestamp"]))
    t = pd.DataFrame(list(rows.values()), columns=["proxy_wallet", "token_id", "game_id", "is_home_team", "side",
                                                   "size_dec", "price_dec", "notional_dec", "ts"])
    t["load_order"] = np.arange(len(t))
    t = t.merge(games[["game_id", "week", "kickoff_utc"]], on="game_id", how="inner")
    t["traded_at_utc"] = pd.to_datetime(t["ts"], unit="s", utc=True)
    kick = pd.to_datetime(t["kickoff_utc"], utc=True)
    t["is_pregame"] = t["traded_at_utc"] < kick
    # MySQL TIMESTAMPDIFF(MINUTE, traded, kickoff) truncates toward zero
    t["minutes_before_kickoff"] = np.trunc((kick - t["traded_at_utc"]).dt.total_seconds() / 60).astype(int)
    return t.sort_values("load_order").reset_index(drop=True)


def reconcile(t, traded, manifest):
    ref = manifest["gold_reference"]
    g = (t.groupby(["proxy_wallet", "game_id"])
          .agg(trades=("ts", "size"), notional=("notional_dec", "sum"), pre=("is_pregame", "sum"))
          .reset_index())
    m = g.merge(traded[["proxy_wallet", "game_id", "trades", "notional_usd", "pre_trades"]],
                on=["proxy_wallet", "game_id"], how="outer", indicator=True)
    both = m["_merge"] == "both"
    checks = [
        ("trades = gold fact_trade", len(t), ref["trades"]),
        ("notional (exact decimal) = gold", str(sum(t["notional_dec"])), str(Decimal(ref["notional_usd"]))),
        ("wallets = gold", t["proxy_wallet"].nunique(), ref["wallets"]),
        ("games = gold", t["game_id"].nunique(), ref["games"]),
        ("pregame trades = TRADED pre_trades sum", int(t["is_pregame"].sum()), int(traded["pre_trades"].sum())),
        ("wallet-game rows matched to TRADED", int(both.sum()), len(traded)),
        ("wallet-game rows unmatched", int((~both).sum()), 0),
        ("wallet-game trade count mismatches", int((m["trades_x"] != m["trades_y"]).sum()), 0),
        ("wallet-game pregame mismatches", int((m["pre"] != m["pre_trades"]).sum()), 0),
        ("wallet-game notional mismatches (exact)",
         int((m.loc[both, "notional"] != m.loc[both, "notional_usd"].map(Decimal)).sum()), 0),
    ]
    return [{"check": n, "actual": a, "expected": e, "passed": a == e} for n, a, e in checks]


def require_reconciled(checks):
    failed = [c for c in checks if not c["passed"]]
    if failed:
        raise RuntimeError(f"Local rebuild does not match gold: {failed}")


# ------------------------------------------------------------------ gold-shaped tables

def _settled_winner(price):
    """dim_outcome.is_winner: 1 if settled at 1, 0 otherwise (ties 0.5 count as not winning, D-025)."""
    if price is None:
        return None
    return 1 if Decimal(price) == 1 else 0


def build_gold_tables(extract_dir=None):
    """dict of gold-shaped DataFrames (only the columns the feature SQL uses) + meta."""
    extract_dir, manifest, frames = read_extract(extract_dir)
    t = rebuild_trades(frames)
    checks = reconcile(t, frames["traded"], manifest)
    require_reconciled(checks)

    teams = frames["teams"].sort_values("team_code").reset_index(drop=True)
    teams["team_key"] = np.arange(1, len(teams) + 1)
    tk = dict(zip(teams.team_code, teams.team_key))

    games = frames["games"].sort_values("game_id").reset_index(drop=True)
    games["game_key"] = np.arange(1, len(games) + 1)
    games["home_team_key"] = games.home_team_code.map(tk)
    games["away_team_key"] = games.away_team_code.map(tk)
    games["kickoff_utc"] = pd.to_datetime(games.kickoff_utc, utc=True).dt.tz_localize(None)
    gk = dict(zip(games.game_id, games.game_key))

    outcomes = []
    for m in frames["markets"].itertuples():
        for side, opp in (("home", "away"), ("away", "home")):
            outcomes.append({
                "token_id": getattr(m, f"{side}_token_id"), "game_key": gk[m.game_id],
                "team_key": tk[getattr(m, f"{side}_team_code")], "opponent_team_key": tk[getattr(m, f"{opp}_team_code")],
                "is_home_team": 1 if side == "home" else 0,
                "settlement_price": getattr(m, f"{side}_settlement_price"),
                "is_winner": _settled_winner(getattr(m, f"{side}_settlement_price")),
            })
    dim_outcome = pd.DataFrame(outcomes).sort_values("token_id").reset_index(drop=True)
    dim_outcome["outcome_key"] = np.arange(1, len(dim_outcome) + 1)
    ok = dict(zip(dim_outcome.token_id, dim_outcome.outcome_key))

    wallets = frames["traders"].sort_values(["first_seen_utc", "proxy_wallet"]).reset_index(drop=True)
    wallets["wallet_key"] = np.arange(1, len(wallets) + 1)
    wallets["first_seen_utc"] = pd.to_datetime(wallets.first_seen_utc, utc=True).dt.tz_localize(None)
    wk = dict(zip(wallets.proxy_wallet, wallets.wallet_key))

    mins = t["minutes_before_kickoff"]
    fact = pd.DataFrame({
        "trade_key": np.arange(1, len(t) + 1),                 # load order
        "outcome_key": t.token_id.map(ok), "game_key": t.game_id.map(gk), "wallet_key": t.proxy_wallet.map(wk),
        "side": t.side, "size_shares": t.size_dec.astype(str), "price": t.price_dec.astype(str),
        "notional_usd": t.notional_dec.astype(str),
        "traded_at_utc": t.traded_at_utc.dt.tz_localize(None),
        "minutes_before_kickoff": mins, "is_pregame": t.is_pregame.astype(int),
        # gold: FLOOR(minutes / 60) when pregame and less than 169 h before kickoff, else NULL
        "offset_key": np.where(t.is_pregame & (mins < 169 * 60), mins // 60, np.nan),
    })
    fact["offset_key"] = fact["offset_key"].astype("Int64")

    tables = {
        "dim_team": teams[["team_key", "team_code"]],
        "dim_game": games[["game_key", "game_id", "season", "game_type", "week", "kickoff_utc",
                           "home_team_key", "away_team_key"]],
        "dim_outcome": dim_outcome[["outcome_key", "token_id", "game_key", "team_key", "opponent_team_key",
                                    "is_home_team", "is_winner", "settlement_price"]],
        "dim_wallet": wallets[["wallet_key", "proxy_wallet", "first_seen_utc"]],
        "fact_trade": fact,
        "fact_checkpoint_price": close_checkpoint(fact, dim_outcome),
    }
    meta = {"source": "local", "extract": extract_dir.name, "reconciliation": checks,
            "note": "gold-shaped tables rebuilt from local bronze; see pipeline/features/local_source.py"}
    return tables, meta


def close_checkpoint(fact, dim_outcome):
    """gold.fact_checkpoint_price rows for checkpoint 'close' (D-017): last pregame trade in the market
    (either token) at or before kickoff; the other token's trade counts as 1 - price."""
    f = fact[fact.is_pregame == 1].merge(dim_outcome[["outcome_key", "game_key"]], on=["outcome_key", "game_key"])
    f = f.sort_values(["game_key", "traded_at_utc", "trade_key"])
    last = f.groupby("game_key").tail(1)[["game_key", "outcome_key", "price"]].rename(
        columns={"outcome_key": "src_outcome", "price": "src_price"})
    rows = dim_outcome[["outcome_key", "game_key"]].merge(last, on="game_key", how="left")
    src = rows.src_price.map(lambda x: None if pd.isna(x) else Decimal(x))
    rows["implied_prob"] = [None if s is None else (s if o == so else Decimal(1) - s)
                            for s, o, so in zip(src, rows.outcome_key, rows.src_outcome)]
    rows["implied_prob"] = rows.implied_prob.map(lambda x: None if x is None else str(x))
    rows["checkpoint_label"] = "close"
    return rows[["outcome_key", "checkpoint_label", "implied_prob"]]
