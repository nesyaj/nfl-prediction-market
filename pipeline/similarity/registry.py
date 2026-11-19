"""Column registry for wallet_similarity.parquet (docs/analytics/similarity.md section 5).

Every column is set G: participation similarity, never a behavioural clustering input (D-028).
"""

from pipeline.similarity import params

NULL_MODELS = ("n1", "n2")
NULL_TEXT = {"n1": "global fixed-margins null (N1)", "n2": "week-stratified fixed-margins null (N2, primary)"}


def _entries(window):
    w = window
    wtext = "pregame trades only" if w == "pre" else "all trades"
    k, tau, ms, md = (params.SIM[x] for x in ("k", "tau", "min_shared", "min_degree"))
    base = [
        (f"in_sim_cohort_{w}", "flag", "", 0, 1, f"sim_degree_{w} >= {md}",
         f"Wallet is in the {w} similarity cohort ({wtext})"),
        (f"sim_degree_{w}", "count", "", 0, None, f"markets traded ({wtext})",
         "Support for every other similarity column in this window"),
        (f"sim_n_share_any_{w}", "count", f"in_sim_cohort_{w}", 0, None,
         "cohort wallets sharing at least 1 market", "Diagnostic: grows with breadth"),
        (f"sim_coparticipants_{w}", "count", f"in_sim_cohort_{w}", 0, None,
         f"cohort wallets sharing at least {ms} markets", "Diagnostic: mostly a breadth measure"),
        (f"sim_max_jaccard_{w}", "index", f"in_sim_cohort_{w}", 0, 1,
         "max Jaccard over other cohort wallets", "Closest look-alike in market selection; coarse for 3-market wallets"),
        (f"sim_topk_jaccard_{w}", "index", f"in_sim_cohort_{w}", 0, 1,
         f"mean of the {k} largest Jaccard values over all other cohort wallets (zeros included)",
         "Primary similarity measure: embedded among wallets with similar market selections"),
        (f"sim_n_neighbours_{w}", "count", f"in_sim_cohort_{w}", 0, None,
         f"cohort wallets with Jaccard >= {tau} and at least {ms} shared markets",
         "Size of the look-alike set; 3 shared markets is not identity"),
        (f"sim_n_identical_{w}", "count", f"in_sim_cohort_{w}", 0, None,
         "cohort wallets with exactly the same market set", "Common by chance for 3-market wallets"),
    ]
    for x in NULL_MODELS:
        nt = NULL_TEXT[x]
        base += [
            (f"sim_null_topk_{x}_{w}", "index", f"in_sim_cohort_{w}", 0, 1,
             f"mean top-k Jaccard over {params.NULLS['draws']} draws of the {nt}", "Expected top-k under the null"),
            (f"sim_null_topk_se_{x}_{w}", "index", f"in_sim_cohort_{w}", 0, None,
             "Monte Carlo standard error of the null mean", "Simulation uncertainty of the null mean"),
            (f"sim_lift_{x}_{w}", "ratio", f"sim_null_topk_{x}_{w} > 0", 0, None,
             "observed top-k / null mean (NULL if the null mean is 0)", "Ratio to the null; 1 = no excess"),
            (f"sim_pct_{x}_{w}", "share", f"in_sim_cohort_{w}", 0, 1,
             "(#{null < obs} + 0.5 #{null = obs}) / R", "Mid-rank empirical percentile; descriptive"),
            (f"sim_p_{x}_{w}", "p", f"in_sim_cohort_{w}", 1 / (params.NULLS["draws"] + 1), 1,
             "(1 + #{null >= obs}) / (R + 1)",
             "Upper-tail empirical p-value; descriptive only, never a per-wallet significance flag"),
        ]
    return base


def entries(draws=None):
    """List of dicts, one per column, in file order (proxy_wallet first)."""
    rows = [{"name": "proxy_wallet", "window": "-", "unit": "key", "support": "", "min": None, "max": None,
             "set": "key", "definition": "wallet address (source ID, D-026)", "interpretation": ""}]
    for w in params.WINDOWS:
        for name, unit, support, lo, hi, definition, interp in _entries(w):
            if draws is not None and name.startswith("sim_p_"):
                lo = 1 / (draws + 1)
            rows.append({"name": name, "window": w, "unit": unit, "support": support, "min": lo, "max": hi,
                         "set": "G", "definition": definition, "interpretation": interp})
    return rows


def columns():
    return [e["name"] for e in entries()]


def registry_document(draws=None):
    return {"dataset": "trader_wallet_similarity", "similarity_library_version": params.SIMILARITY_LIBRARY_VERSION,
            "decision": "D-028", "design": "docs/analytics/similarity.md", "features": entries(draws)}
