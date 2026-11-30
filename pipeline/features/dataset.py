"""Notebook-facing loader for the trader wallet feature dataset.

    import sys; sys.path.insert(0, "../..")          # repository root, from notebooks/trader_intelligence/
    from pipeline.features.dataset import load_features

    ds = load_features()                              # newest validated local run
    ds = load_features("trader_features_2026...")     # a specific run (local, or fetched from S3)
    X_a = ds.inputs("A", cohort=True)                 # activity-inclusive clustering inputs, raw values
    X_b = ds.inputs("B", cohort=True)                 # behaviour-focused inputs (no absolute scale)
    ds.registry                                       # one row per column: unit, set, support, definition
    ds.describe("burst_share")                        # definition and interpretation text

Loads only runs whose manifest says "validated" and whose parquet hash matches the manifest.
Returns raw values with NULLs; transforms and fill rules belong to each notebook.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
FEATURE_ROOT = REPO / "data" / "local" / "features"


class DatasetError(Exception):
    pass


@dataclass
class FeatureDataset:
    run_id: str
    path: Path
    manifest: dict
    registry: pd.DataFrame
    df: pd.DataFrame

    def cohort(self, sensitivity=False):
        flag = "in_cohort_sensitivity" if sensitivity else "in_cohort"
        return self.df[self.df[flag] == 1]

    def inputs(self, experiment, cohort=True, sensitivity=False, with_key=True):
        """Clustering input columns for experiment 'A' or 'B', as listed in this run's manifest."""
        cols = self.manifest["experiment_inputs"][experiment]
        frame = self.cohort(sensitivity) if cohort else self.df
        return frame[(["proxy_wallet"] if with_key else []) + cols]

    def columns(self, set_code=None, role=None):
        r = self.registry
        if set_code is not None:
            r = r[r.set == set_code]
        if role is not None:
            r = r[r.role == role]
        return list(r.name)

    def descriptive(self, cohort=False):
        frame = self.cohort() if cohort else self.df
        return frame[["proxy_wallet"] + self.columns("D") + self.columns("S")]

    def describe(self, name):
        row = self.registry.set_index("name").loc[name]
        return {k: row[k] for k in ("id", "pillar", "set", "unit", "support", "definition", "interpretation")}


def list_runs(root=FEATURE_ROOT, validated_only=True):
    runs = []
    for m in sorted(Path(root).glob("trader_features_*/manifest.json")):
        status = json.loads(m.read_text()).get("status")
        if status == "validated" or not validated_only:
            runs.append(m.parent.name)
    return runs


def load_features(run_id=None, root=FEATURE_ROOT, from_s3=False):
    root = Path(root)
    if run_id is None:
        runs = list_runs(root)
        if not runs:
            raise DatasetError(f"No validated feature run under {root}. Run: python -m pipeline.features.extract")
        run_id = runs[-1]
    path = root / run_id
    if from_s3 and not (path / "manifest.json").exists():
        from pipeline.features.s3 import download_run

        download_run(run_id, root)
    manifest_path = path / "manifest.json"
    if not manifest_path.exists():
        raise DatasetError(f"{path} has no manifest; the run did not finish")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("status") != "validated":
        raise DatasetError(f"{run_id} is not validated (status {manifest.get('status')!r})")
    parquet = path / "wallet_features.parquet"
    if hashlib.sha256(parquet.read_bytes()).hexdigest() != manifest["files"]["wallet_features.parquet"]["sha256"]:
        raise DatasetError(f"{parquet.name} does not match its manifest hash")
    registry = pd.DataFrame(json.loads((path / "registry.json").read_text())["features"])
    return FeatureDataset(run_id, path, manifest, registry, pd.read_parquet(parquet))
