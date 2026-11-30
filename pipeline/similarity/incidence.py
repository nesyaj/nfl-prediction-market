"""Wallet x market participation incidence for one window (D-028).

    wm = wallet_market frame from pipeline.similarity.sources (one row per wallet x market)
    inc = build_incidence(wm, "pre", min_degree=3)
    inc.X        cohort x market scipy.sparse CSR matrix (int32, 0/1)
    inc.wallets  cohort wallet IDs, sorted
    inc.markets  every market in scope (game_id), sorted; inc.weeks gives each market's week

Windows: "all" counts every market a wallet traded; "pre" counts a market only when the wallet has
at least one pregame trade in it (pre_trades > 0). Rows and columns are sorted by source ID, so the
matrix is identical on every run and from both sources.
"""

import hashlib
import json
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse

WINDOWS = ("pre", "all")


@dataclass
class Incidence:
    window: str
    min_degree: int
    wallets: np.ndarray       # cohort wallets (str), sorted
    markets: np.ndarray       # all markets in scope (str), sorted
    weeks: np.ndarray         # week per market (int)
    X: sparse.csr_matrix      # len(wallets) x len(markets), int32 0/1
    degree: np.ndarray        # markets per cohort wallet (int64)

    @property
    def n(self):
        return len(self.wallets)

    @property
    def nnz(self):
        return int(self.X.nnz)


def window_rows(wm, window):
    """Wallet x market rows that count as participation in the window."""
    if window == "all":
        return wm
    if window == "pre":
        return wm[wm["pre_trades"] > 0]
    raise ValueError(f"window must be one of {WINDOWS}, got {window!r}")


def degrees(wm, window):
    """Markets per wallet in the window, for every wallet in scope (0 if none in this window)."""
    everyone = pd.Index(sorted(wm["proxy_wallet"].unique()), name="proxy_wallet")
    d = window_rows(wm, window).groupby("proxy_wallet").size()
    return d.reindex(everyone, fill_value=0).astype("int64")


def market_sizes(wm, window):
    """n_m: wallets (all wallets in scope, not only the cohort) active in each market in the window."""
    markets = pd.Index(sorted(wm["game_id"].unique()), name="game_id")
    n = window_rows(wm, window).groupby("game_id")["proxy_wallet"].nunique()
    return n.reindex(markets, fill_value=0).astype("int64")


def build_incidence(wm, window, min_degree):
    """Cohort incidence matrix: wallets with at least min_degree markets in the window."""
    rows = window_rows(wm, window)
    if rows.duplicated(["proxy_wallet", "game_id"]).any():
        raise ValueError("wallet x market rows are not unique")
    markets_frame = wm.groupby("game_id")["week"].min().sort_index()
    markets = markets_frame.index.to_numpy(dtype=object)
    weeks = markets_frame.to_numpy(dtype="int64")

    d = rows.groupby("proxy_wallet").size()
    cohort = np.array(sorted(d.index[d >= min_degree]), dtype=object)
    sub = rows[rows["proxy_wallet"].isin(set(cohort))]

    wallet_pos = pd.Series(np.arange(len(cohort)), index=cohort)
    market_pos = pd.Series(np.arange(len(markets)), index=markets)
    r = wallet_pos.loc[sub["proxy_wallet"].to_numpy()].to_numpy()
    c = market_pos.loc[sub["game_id"].to_numpy()].to_numpy()
    X = sparse.csr_matrix((np.ones(len(sub), dtype=np.int32), (r, c)),
                          shape=(len(cohort), len(markets)), dtype=np.int32)
    X.sort_indices()
    degree = np.asarray(X.sum(axis=1)).ravel().astype("int64")
    return Incidence(window, min_degree, cohort, markets, weeks, X, degree)


def from_sets(sets, markets=None, weeks=None, min_degree=1, window="all"):
    """Incidence from {wallet: set of markets}; used by tests and fixtures."""
    markets = sorted(markets if markets is not None else {m for s in sets.values() for m in s})
    weeks = np.zeros(len(markets), dtype="int64") if weeks is None else np.asarray(weeks, dtype="int64")
    pos = {m: i for i, m in enumerate(markets)}
    cohort = sorted(w for w, s in sets.items() if len(s) >= min_degree)
    r = [i for i, w in enumerate(cohort) for _ in sets[w]]
    c = [pos[m] for w in cohort for m in sets[w]]
    X = sparse.csr_matrix((np.ones(len(r), dtype=np.int32), (r, c)), shape=(len(cohort), len(markets)),
                          dtype=np.int32)
    X.sort_indices()
    return Incidence(window, min_degree, np.array(cohort, dtype=object), np.array(markets, dtype=object),
                     weeks, X, np.asarray(X.sum(axis=1)).ravel().astype("int64"))


def content_sha256(wm):
    """Order-independent hash of the wallet x market rows (sorted by key; integers only)."""
    h = hashlib.sha256()
    cols = ["proxy_wallet", "game_id", "week", "trades", "pre_trades"]
    for row in wm.sort_values(["proxy_wallet", "game_id"])[cols].itertuples(index=False, name=None):
        h.update(json.dumps([row[0], row[1], int(row[2]), int(row[3]), int(row[4])],
                            separators=(",", ":")).encode())
        h.update(b"\n")
    return h.hexdigest()
