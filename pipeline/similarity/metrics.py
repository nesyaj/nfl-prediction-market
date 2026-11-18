"""Per-wallet participation similarity summaries (D-028, docs/analytics/similarity.md section 2).

For wallet i in cohort C (window fixed), with s_ij = shared markets and J_ij = s_ij / (d_i + d_j - s_ij):

    max_jaccard     max over other cohort wallets of J_ij (0 if none shares a market)
    topk_jaccard    mean of the k largest J_ij over ALL other cohort wallets, zeros included
    n_neighbours    #{j : J_ij >= tau and s_ij >= min_shared}
    n_identical     #{j : s_ij = d_i = d_j}            (same market set; integer test)
    coparticipants  #{j : s_ij >= min_shared}          (diagnostic)
    n_share_any     #{j : s_ij >= 1}                   (diagnostic, reconciliation)

Computed in row blocks: S = X_block @ X.T, then only per-wallet summaries leave the block. No pair is
stored or returned. J is float64 from integers (correctly rounded), the same double Cypher produces.

brute_force_summaries() is an independent pure-Python reference using exact fractions, for tests.
"""

from fractions import Fraction

import numpy as np
import pandas as pd

SUMMARY_COLUMNS = ["degree", "n_share_any", "coparticipants", "max_jaccard", "topk_jaccard",
                   "n_neighbours", "n_identical"]


def _check_args(n, k, min_degree):
    if min_degree < 1:
        raise ValueError("min_degree must be at least 1")
    if k < 1:
        raise ValueError("k must be at least 1")
    if n <= k:
        raise ValueError(f"cohort has {n} wallets; top-k needs more than k = {k}")


def _blocks(inc, block_rows):
    """Yield (start, stop, S) with S = shared-market counts for rows start:stop vs all cohort wallets,
    self-pairs set to 0."""
    if block_rows < 1:
        raise ValueError("block_rows must be at least 1")
    X = inc.X
    XT = X.T.tocsc()
    for start in range(0, inc.n, block_rows):
        stop = min(inc.n, start + block_rows)
        S = (X[start:stop] @ XT).toarray().astype(np.int32, copy=False)
        rows = np.arange(stop - start)
        S[rows, start + rows] = 0
        yield start, stop, S


def wallet_summaries(inc, k, tau, min_shared, block_rows=1024):
    """DataFrame indexed by proxy_wallet (cohort only) with SUMMARY_COLUMNS."""
    _check_args(inc.n, k, inc.min_degree)
    d = inc.degree.astype(np.int32)
    out = {c: np.zeros(inc.n, dtype=np.int64) for c in ("n_share_any", "coparticipants", "n_neighbours",
                                                        "n_identical")}
    out["max_jaccard"] = np.zeros(inc.n)
    out["topk_jaccard"] = np.zeros(inc.n)
    for start, stop, S in _blocks(inc, block_rows):
        db = d[start:stop, None]
        U = db + d[None, :] - S
        J = np.zeros(S.shape, dtype=np.float64)
        np.divide(S, U, out=J, where=S > 0)
        top = -np.partition(-J, k - 1, axis=1)[:, :k]
        top = -np.sort(-top, axis=1)                        # descending, fixed summation order
        out["topk_jaccard"][start:stop] = top.sum(axis=1) / k
        out["max_jaccard"][start:stop] = top[:, 0]
        out["n_share_any"][start:stop] = (S >= 1).sum(axis=1)
        out["coparticipants"][start:stop] = (S >= min_shared).sum(axis=1)
        out["n_neighbours"][start:stop] = ((J >= tau) & (S >= min_shared)).sum(axis=1)
        out["n_identical"][start:stop] = ((S == db) & (d[None, :] == db)).sum(axis=1)
    df = pd.DataFrame({"degree": inc.degree.astype(np.int64), **out}, index=pd.Index(inc.wallets, name="proxy_wallet"))
    return df[SUMMARY_COLUMNS]


def pair_counts(inc, thresholds=(1, 2, 3), block_rows=1024):
    """Number of unordered cohort pairs sharing at least t markets, for each t. Pairs are counted, never kept."""
    totals = {t: 0 for t in thresholds}
    for _, _, S in _blocks(inc, block_rows):
        for t in thresholds:
            totals[t] += int((S >= t).sum())
    return {t: v // 2 for t, v in totals.items()}


def brute_force_summaries(sets, k, tau, min_shared, min_degree):
    """Independent reference: pure Python over {wallet: set(markets)}, exact fractions.

    Returns a DataFrame like wallet_summaries, with max_jaccard and topk_jaccard as Fractions."""
    cohort = sorted(w for w, s in sets.items() if len(s) >= min_degree)
    _check_args(len(cohort), k, min_degree)
    tau_exact = Fraction(str(tau))
    rows = []
    for i in cohort:
        si = set(sets[i])
        js, share_any, copart, neigh, ident = [], 0, 0, 0, 0
        for j in cohort:
            if j == i:
                continue
            sj = set(sets[j])
            s = len(si & sj)
            jac = Fraction(s, len(si) + len(sj) - s) if s else Fraction(0)
            js.append(jac)
            share_any += s >= 1
            copart += s >= min_shared
            neigh += (jac >= tau_exact) and s >= min_shared
            ident += si == sj
        js.sort(reverse=True)
        rows.append({"proxy_wallet": i, "degree": len(si), "n_share_any": share_any, "coparticipants": copart,
                     "max_jaccard": js[0], "topk_jaccard": sum(js[:k], Fraction(0)) / k,
                     "n_neighbours": neigh, "n_identical": ident})
    return pd.DataFrame(rows).set_index("proxy_wallet")[SUMMARY_COLUMNS]


def brute_force_pair_counts(sets, min_degree, thresholds=(1, 2, 3)):
    cohort = sorted(w for w, s in sets.items() if len(s) >= min_degree)
    out = {t: 0 for t in thresholds}
    for a in range(len(cohort)):
        for b in range(a + 1, len(cohort)):
            s = len(set(sets[cohort[a]]) & set(sets[cohort[b]]))
            for t in thresholds:
                out[t] += s >= t
    return out
