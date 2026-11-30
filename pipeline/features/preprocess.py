"""Reproducible preprocessing for the clustering-input matrices (00_eda, 01_pca, later notebooks).

    from pipeline.features.preprocess import preprocess
    prep = preprocess(ds.cohort(), cfg.experiment_inputs("B"), cfg.preprocessing)
    prep.X            # wallets x features, transformed, filled, robust-scaled (index = proxy_wallet)
    prep.params       # one row per feature: transform, null share, fill value, center, scale
    prep.to_manifest()

Three steps, in this order, each fitted on the rows passed in (the analysis cohort):

1. Transform per feature: by registry unit (config transform_by_unit), with per-feature overrides.
   log1p for non-negative heavy-tailed values; logit (after clipping to [eps, 1 - eps]) only if
   configured; none otherwise.
2. Robust scale: (x - median) / (q_hi - q_lo), where q_lo and q_hi are the configured quantiles
   (`quantile_range`; default 5th and 95th). Medians and quantiles are not moved by the heaviest
   wallets. They are fitted on the wallets where the feature is DEFINED, before any fill.
   Why not the usual IQR (25th to 75th)? Many shares are piled at 0 (for example burst_share,
   longshot_buy_share), so their IQR is tiny and dividing by it inflates them: with the IQR, one
   feature held 95% of the total variance of the experiment B matrix (00_eda section 6). The 5 to 95
   range keeps every feature's variance within a factor of about 4 of the others. If the range is
   0, the standard deviation is used and recorded. A feature with no spread is an error.
3. Fill NULLs: "median" puts undefined values at the centre (0 after scaling); "zero" fills the
   transformed value 0 before scaling. NULLs are structural: the feature's support is below its
   minimum. The A8 indicators carry "never did this".

Pure function of its inputs: the same rows and settings always give the same matrix. The stored
feature data are never modified.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from pipeline.features import registry

TRANSFORMS = ("none", "log1p", "logit")
FILLS = ("median", "zero")


class PreprocessError(Exception):
    pass


def transform_for(name, settings):
    overrides = settings.get("transform_overrides") or {}
    if name in overrides:
        t = overrides[name]
    else:
        t = settings["transform_by_unit"].get(registry.BY_NAME[name].unit, "none")
    if t not in TRANSFORMS:
        raise PreprocessError(f"{name}: unknown transform {t!r}")
    return t


def apply_transform(s, kind, eps=1e-3):
    s = s.astype(float)
    if kind == "none":
        return s
    if kind == "log1p":
        if (s.dropna() < 0).any():
            raise PreprocessError(f"{s.name}: log1p needs non-negative values")
        return np.log1p(s)
    if kind == "logit":
        if ((s.dropna() < 0) | (s.dropna() > 1)).any():
            raise PreprocessError(f"{s.name}: logit needs values in [0, 1]")
        c = s.clip(eps, 1 - eps)
        return np.log(c / (1 - c))
    raise PreprocessError(kind)


@dataclass
class Preprocessed:
    X: pd.DataFrame
    params: pd.DataFrame
    settings: dict

    def to_manifest(self):
        return {"settings": self.settings, "rows": int(len(self.X)), "columns": list(self.X.columns),
                "features": self.params.to_dict(orient="records")}


def preprocess(frame, cols, settings, key="proxy_wallet"):
    """Transform, robust-scale (fitted on defined values), and fill `cols` of `frame` (one row per wallet)."""
    fill = settings.get("fill", "median")
    if fill not in FILLS:
        raise PreprocessError(f"unknown fill {fill!r}")
    if settings.get("scaling", "robust") != "robust":
        raise PreprocessError("only robust scaling is implemented")
    eps = float(settings.get("logit_eps", 1e-3))
    q_lo, q_hi = (float(q) for q in settings.get("quantile_range", (5, 95)))
    if not 0 <= q_lo < q_hi <= 100:
        raise PreprocessError(f"quantile_range must satisfy 0 <= low < high <= 100, got {(q_lo, q_hi)}")
    missing = [c for c in cols if c not in frame.columns]
    if missing:
        raise PreprocessError(f"columns not in the frame: {missing}")

    out, rows = {}, []
    for c in cols:
        kind = transform_for(c, settings)
        t = apply_transform(frame[c], kind, eps)
        null_share = float(t.isna().mean())
        defined = t.dropna()
        if defined.empty:
            raise PreprocessError(f"{c}: no defined values")
        center = float(defined.median())
        scale = float(defined.quantile(q_hi / 100) - defined.quantile(q_lo / 100))
        scale_kind = f"q{q_lo:g}-q{q_hi:g}"
        if scale == 0:
            scale, scale_kind = float(defined.std(ddof=0)), "std (quantile range = 0)"
        if scale <= 1e-12 * max(1.0, abs(center)):          # float noise counts as no spread
            raise PreprocessError(f"{c}: no spread among defined values; remove it from the inputs")
        fill_value = center if fill == "median" else 0.0
        out[c] = (t.fillna(fill_value) - center) / scale
        rows.append({"feature": c, "unit": registry.BY_NAME[c].unit, "transform": kind,
                     "null_share": round(null_share, 4), "fill": fill, "fill_value": fill_value,
                     "center": center, "scale": scale, "scale_kind": scale_kind})
    X = pd.DataFrame(out)
    X.index = frame[key].to_numpy()
    X.index.name = key
    return Preprocessed(X, pd.DataFrame(rows), dict(settings))
