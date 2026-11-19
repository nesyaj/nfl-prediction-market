"""Randomized null models for participation similarity (D-028, docs/analytics/similarity.md section 4).

    N0  activity only: each wallet keeps its number of markets and draws them uniformly at random
        (market popularity is not preserved). Population-level comparison only.
    N1  global fixed margins: curveball (Strona et al. 2014) on the whole cohort x market matrix.
        Every wallet keeps its degree and every market keeps its cohort size, exactly.
    N2  week-stratified fixed margins (primary): curveball separately inside each week's columns.
        Also keeps each wallet's number of markets in every week.

Reproducibility: every draw has its own seed derived from (base seed, window, null, multiplier, draw)
with SHA-256, and uses only random.Random(seed).random(), whose sequence Python guarantees across
versions and platforms. Pools are sorted before shuffling, so a draw is identical on every machine.

Every null matrix is checked against the observed margins before it is used (VC6).
"""

import hashlib
import random

import numpy as np
from scipy import sparse

from pipeline.similarity.incidence import Incidence

NULLS = ("n0", "n1", "n2")


def draw_seed(base_seed, window, null, multiplier, draw):
    text = f"{base_seed}|{window}|{null}|{multiplier}|{draw}".encode()
    return int.from_bytes(hashlib.sha256(text).digest()[:8], "big")


def row_lists(inc):
    """Sorted market indices per cohort wallet."""
    X = inc.X
    return [X.indices[X.indptr[i]:X.indptr[i + 1]].tolist() for i in range(inc.n)]


def _shuffle(pool, rand):
    """Fisher-Yates using only random() (stable across Python versions)."""
    for t in range(len(pool) - 1, 0, -1):
        u = int(rand() * (t + 1))
        pool[t], pool[u] = pool[u], pool[t]


def curveball(rows, n_trades, rnd):
    """Curveball trades on a list of market lists. Returns new sorted lists; margins are preserved.

    One trade: pick two rows at random, pool the markets that only one of them has, shuffle the pool,
    and give each row back as many as it gave. Rows and column totals cannot change."""
    sets = [set(r) for r in rows]
    n = len(sets)
    if n < 2:
        return [sorted(s) for s in sets]
    rand = rnd.random
    for _ in range(n_trades):
        i = int(rand() * n)
        j = int(rand() * (n - 1))
        if j >= i:
            j += 1
        a, b = sets[i], sets[j]
        only_a = a - b
        if not only_a:
            continue
        only_b = b - a
        if not only_b:
            continue
        pool = sorted(only_a) + sorted(only_b)
        _shuffle(pool, rand)
        k = len(only_a)
        sets[i] = (a - only_a) | set(pool[:k])
        sets[j] = (b - only_b) | set(pool[k:])
    return [sorted(s) for s in sets]


def null_n1(rows, multiplier, rnd):
    return curveball(rows, multiplier * len(rows), rnd)


def null_n2(rows, weeks, multiplier, rnd):
    """Curveball inside each week block. weeks[m] = week of market m."""
    out = [[] for _ in rows]
    for wk in sorted(set(int(w) for w in weeks)):
        in_week = {m for m, w in enumerate(weeks) if int(w) == wk}
        active = [i for i, r in enumerate(rows) if any(m in in_week for m in r)]
        block = [[m for m in rows[i] if m in in_week] for i in active]
        shuffled = curveball(block, multiplier * len(block), rnd)
        for i, r in zip(active, shuffled):
            out[i].extend(r)
    return [sorted(r) for r in out]


def null_n0(degree, n_markets, rnd):
    """Each wallet draws degree[i] distinct markets uniformly (partial Fisher-Yates with random())."""
    rand = rnd.random
    rows = []
    for d in degree:
        pool = list(range(n_markets))
        for t in range(int(d)):
            u = t + int(rand() * (n_markets - t))
            pool[t], pool[u] = pool[u], pool[t]
        rows.append(sorted(pool[:int(d)]))
    return rows


def generate(inc, null, multiplier, seed):
    """One null draw as market lists. multiplier is ignored for N0."""
    rnd = random.Random(seed)
    rows = row_lists(inc)
    if null == "n0":
        return null_n0(inc.degree, len(inc.markets), rnd)
    if null == "n1":
        return null_n1(rows, multiplier, rnd)
    if null == "n2":
        return null_n2(rows, inc.weeks, multiplier, rnd)
    raise ValueError(f"null must be one of {NULLS}")


def to_incidence(inc, rows):
    """Null incidence with the same wallets, markets, and weeks as the observed one."""
    r = np.repeat(np.arange(len(rows)), [len(x) for x in rows])
    c = np.fromiter((m for x in rows for m in x), dtype=np.int64, count=int(r.size))
    X = sparse.csr_matrix((np.ones(r.size, dtype=np.int32), (r, c)), shape=inc.X.shape, dtype=np.int32)
    X.sort_indices()
    return Incidence(inc.window, inc.min_degree, inc.wallets, inc.markets, inc.weeks, X,
                     np.asarray(X.sum(axis=1)).ravel().astype("int64"))


def week_degrees(inc, X=None):
    """wallet x week counts."""
    X = inc.X if X is None else X
    weeks = np.unique(inc.weeks)
    W = sparse.csr_matrix((np.ones(len(inc.weeks), dtype=np.int32),
                           (np.arange(len(inc.weeks)), np.searchsorted(weeks, inc.weeks))),
                          shape=(len(inc.weeks), len(weeks)))
    return (X @ W).toarray()


def check_margins(inc, null_inc, null):
    """VC6: raise if the null draw changed a margin it must preserve."""
    if (null_inc.X.max() if null_inc.nnz else 1) != 1:
        raise AssertionError("null matrix is not 0/1")
    if not np.array_equal(null_inc.degree, inc.degree):
        raise AssertionError(f"{null}: wallet degrees changed")
    if null in ("n1", "n2"):
        if not np.array_equal(np.asarray(null_inc.X.sum(axis=0)).ravel(), np.asarray(inc.X.sum(axis=0)).ravel()):
            raise AssertionError(f"{null}: market sizes changed")
    if null == "n2":
        if not np.array_equal(week_degrees(null_inc), week_degrees(inc)):
            raise AssertionError("n2: wallet x week degrees changed")


def perturbation(inc, null_inc):
    """Share of observed incidences that are absent from the null matrix."""
    if inc.nnz == 0:
        return 0.0
    overlap = inc.X.multiply(null_inc.X).nnz
    return 1.0 - overlap / inc.nnz


def rigid_share(inc):
    """Per wallet: share of its markets in week blocks where it trades every market of the week.
    Those markets cannot move under N2 (the wallet's lift still varies; similarity.md section 4)."""
    wk_deg = week_degrees(inc)
    weeks = np.unique(inc.weeks)
    games_per_week = np.array([(inc.weeks == w).sum() for w in weeks])
    full = (wk_deg == games_per_week[None, :]) & (games_per_week[None, :] > 0)
    fixed = (wk_deg * full).sum(axis=1)
    return np.divide(fixed, inc.degree, out=np.zeros(inc.n), where=inc.degree > 0)
