"""Principal component analysis for 01_pca, written out with numpy so each step is visible.

    from pipeline.features.pca import fit_pca
    res = fit_pca(prep.X)          # prep from pipeline.features.preprocess
    res.explained                  # one row per component: variance, ratio, cumulative
    res.loadings                   # features x components
    res.scores                     # wallets x components

Method: centre each column at its mean, then a singular value decomposition X = U S V^T. The rows of
V^T are the component directions (loadings), U S are the wallet scores, and S^2 / (n - 1) are the
component variances. The sign of a component is arbitrary in PCA; here each component is flipped so
that its largest absolute loading is positive, which makes results identical across runs and machines.
Deterministic: no randomness is involved.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class PCAResult:
    explained: pd.DataFrame
    loadings: pd.DataFrame
    scores: pd.DataFrame
    column_means: pd.Series


def fit_pca(X):
    if X.isna().any().any():
        raise ValueError("PCA needs a complete matrix; preprocess (fill) first")
    means = X.mean()
    Z = (X - means).to_numpy(dtype=float)
    U, S, Vt = np.linalg.svd(Z, full_matrices=False)
    for i in range(Vt.shape[0]):                       # sign convention
        if Vt[i, np.argmax(np.abs(Vt[i]))] < 0:
            Vt[i] *= -1
            U[:, i] *= -1
    names = [f"PC{i + 1}" for i in range(len(S))]
    var = S ** 2 / (len(Z) - 1)
    explained = pd.DataFrame({"component": names, "variance": var, "ratio": var / var.sum(),
                              "cumulative": np.cumsum(var) / var.sum()})
    loadings = pd.DataFrame(Vt.T, index=X.columns, columns=names)
    scores = pd.DataFrame(U * S, index=X.index, columns=names)
    return PCAResult(explained, loadings, scores, means)


def components_for(explained, share):
    """Smallest number of components whose cumulative variance ratio reaches `share`."""
    return int((explained.cumulative.to_numpy() < share - 1e-12).sum() + 1)


def match_components(load_a, load_b, k):
    """|cosine| between component i of A and the best-matching of the first k of B (loadings are unit vectors).
    Only shared features are compared."""
    common = load_a.index.intersection(load_b.index)
    a, b = load_a.loc[common].iloc[:, :k], load_b.loc[common].iloc[:, :k]
    a = a / np.linalg.norm(a, axis=0)
    b = b / np.linalg.norm(b, axis=0)
    sim = np.abs(a.T.to_numpy() @ b.to_numpy())
    return pd.DataFrame({"component": a.columns, "best_match": [b.columns[j] for j in sim.argmax(axis=1)],
                         "abs_cosine": sim.max(axis=1).round(4)})
