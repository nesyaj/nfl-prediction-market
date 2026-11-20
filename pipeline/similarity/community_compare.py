"""Package 4: compare co-participation communities with behavioural clusters (notebook 09, catalog 7.4).

    from pipeline.similarity import community_compare as cc
    pair = cc.align(communities, "all", behaviour_labels)     # intersection of the two populations
    a, b = cc.treat(pair, "exclude")                           # noise / isolated handling
    cc.agreement(a, b), cc.permutation_baseline(a, b, 200, seed)

Descriptive only. No threshold "accepts" agreement, and nothing here is used to choose a behavioural
solution or a community solution: the behavioural labels come from the config (clustering.interpretation)
and the communities from notebook 08, each fixed before this comparison.

Populations differ: the behavioural cohort is n_games >= 3 and n_trades >= 5 (6,041 wallets); the
community cohorts are 3+ markets in the window (all 7,367, pre 3,869). Every statistic is computed on
the intersection, and its size is reported.

Labels of -1 mean "not assigned": HDBSCAN noise on the behavioural side, isolated wallets (no edge)
on the community side. Two treatments are reported side by side:
    exclude    wallets with -1 on either side are dropped
    as_label   -1 is kept as one more label on each side
"""

import numpy as np
import pandas as pd
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

from pipeline.similarity.communities import ISOLATED, best_match_fast, display_labels  # noqa: F401

TREATMENTS = ("exclude", "as_label")


def align(communities, window, behaviour, behaviour_cohort=None):
    """Join per-wallet community labels for `window` with behavioural labels.

    communities: 08 output frame (proxy_wallet, community_id_<window>, ...)
    behaviour:   Series indexed by proxy_wallet (behavioural cohort, noise -1 kept)
    Returns a DataFrame indexed by proxy_wallet with columns community, cluster (intersection only)
    and a dict of population counts."""
    col = f"community_id_{window}"
    c = communities.loc[communities[col].notna(), ["proxy_wallet", col]].set_index("proxy_wallet")[col].astype(int)
    b = pd.Series(behaviour).astype(int)
    shared = c.index.intersection(b.index)
    pair = pd.DataFrame({"community": c.loc[shared], "cluster": b.loc[shared]}).sort_index()
    counts = {"window": window, "community_cohort": int(len(c)), "behavioural_cohort": int(len(b)),
              "intersection": int(len(pair)),
              "community_only": int(len(c.index.difference(b.index))),
              "behavioural_only": int(len(b.index.difference(c.index))),
              "intersection_share_of_community_cohort": float(len(pair) / len(c)) if len(c) else 0.0,
              "intersection_share_of_behavioural_cohort": float(len(pair) / len(b)) if len(b) else 0.0,
              "isolated_in_intersection": int((pair.community == ISOLATED).sum()),
              "noise_in_intersection": int((pair.cluster == ISOLATED).sum())}
    if behaviour_cohort is not None:
        counts["behavioural_cohort_reference"] = int(behaviour_cohort)
    return pair, counts


def treat(pair, treatment):
    """(community labels, cluster labels) after the noise / isolated treatment."""
    if treatment == "exclude":
        keep = (pair.community != ISOLATED) & (pair.cluster != ISOLATED)
        p = pair[keep]
    elif treatment == "as_label":
        p = pair
    else:
        raise ValueError(f"treatment must be one of {TREATMENTS}")
    return p.community.to_numpy(), p.cluster.to_numpy()


def agreement(a, b):
    """ARI and NMI (arithmetic normalisation) plus label counts."""
    a, b = np.asarray(a), np.asarray(b)
    if len(a) < 2:
        return {"wallets": int(len(a)), "ari": float("nan"), "nmi": float("nan"),
                "n_communities": int(len(np.unique(a))), "n_clusters": int(len(np.unique(b)))}
    return {"wallets": int(len(a)), "ari": float(adjusted_rand_score(a, b)),
            "nmi": float(normalized_mutual_info_score(a, b)),
            "n_communities": int(len(np.unique(a))), "n_clusters": int(len(np.unique(b)))}


def permutation_baseline(a, b, n_perm, seed):
    """ARI and NMI when community labels are randomly permuted across the same wallets.

    This keeps both label distributions and breaks every link between them, including links that
    come from shared drivers such as activity level and timing. It shows the scale of chance
    agreement; it is not a test of shared behaviour. p uses the finite-simulation correction
    (1 + #{perm >= obs}) / (n_perm + 1)."""
    a, b = np.asarray(a), np.asarray(b)
    rng = np.random.default_rng(seed)
    obs = agreement(a, b)
    aris, nmis = np.empty(n_perm), np.empty(n_perm)
    for i in range(n_perm):
        pa = rng.permutation(a)
        aris[i] = adjusted_rand_score(pa, b)
        nmis[i] = normalized_mutual_info_score(pa, b)
    out = {"permutations": int(n_perm)}
    for name, v in (("ari", aris), ("nmi", nmis)):
        out[f"{name}_perm_mean"] = float(v.mean())
        out[f"{name}_perm_q95"] = float(np.percentile(v, 95))
        out[f"{name}_perm_max"] = float(v.max())
        out[f"{name}_p_upper"] = float((1 + (v >= obs[name]).sum()) / (n_perm + 1))
    return out


def small_ids(communities, window):
    """Community IDs that 08 classed as small (below 1% of the FULL window cohort). Used for display
    grouping so 08 and 09 agree; the intersection is never used to decide what is small."""
    col, st = f"community_id_{window}", f"community_status_{window}"
    m = communities[st] == "small"
    return sorted({int(v) for v in communities.loc[m, col].dropna()})


def mix_tables(pair_a, pair_b, name_a="community", name_b="cluster"):
    """Counts, row shares (each community's mix of clusters), column shares (each cluster's mix of communities)."""
    tab = pd.crosstab(pd.Series(pair_a, name=name_a), pd.Series(pair_b, name=name_b))
    return tab, tab.div(tab.sum(axis=1), axis=0), tab.div(tab.sum(axis=0), axis=1)


def best_matches(a, b):
    """Best-match Jaccard in both directions (communities -> clusters, clusters -> communities)."""
    return (best_match_fast(a, b).rename(columns={"cluster": "community", "best_match": "best_cluster"}),
            best_match_fast(b, a).rename(columns={"best_match": "best_community"}))
