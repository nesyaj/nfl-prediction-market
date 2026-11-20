"""Shared settings for the Package 2 analysis (Phase D, 00_eda, 01_pca): config/trader_analysis.yaml.

    from pipeline.features.analysis_config import load_config
    cfg = load_config()                      # or load_config("path/to/other.yaml")
    full = cfg.load_run("full")              # FeatureDataset for the authoritative run
    early = cfg.load_run("early")            # "auto": newest validated run with the early scope
    cfg.experiment_inputs("B")               # proposed inputs, checked against the registry

The environment variable TRADER_ANALYSIS_CONFIG overrides the default path (used for tests and
for running the notebooks on another set of runs). Nothing here reads a database.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

from pipeline.features import registry
from pipeline.features.dataset import DatasetError, load_features

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "config" / "trader_analysis.yaml"
ALLOWED_INPUT_SETS = {"A": {"A", "AB"}, "B": {"AB"}}


class ConfigError(Exception):
    pass


def _path(value):
    p = Path(value)
    return p if p.is_absolute() else REPO / p


def scope_of(manifest):
    s = manifest["parameters"]["scope"]
    return {"week_min": s["week_min"], "week_max": s["week_max"], "week_step": s.get("week_step", 1)}


@dataclass
class AnalysisConfig:
    path: Path
    raw: dict

    @property
    def feature_root(self):
        return _path(self.raw["feature_root"])

    @property
    def analysis_root(self):
        return _path(self.raw["analysis_root"])

    @property
    def seed(self):
        return int(self.raw["seed"])

    @property
    def thresholds(self):
        return dict(self.raw["thresholds"])

    @property
    def preprocessing(self):
        return dict(self.raw["preprocessing"])

    @property
    def pca(self):
        return dict(self.raw.get("pca", {}))

    def run_id(self, role):
        """Resolve a run role (full, early, late, odd, even) to a run ID."""
        value = self.raw["runs"].get(role)
        if value in (None, ""):
            return None
        if value != "auto":
            return value
        if role == "full":
            raise ConfigError("runs.full must be an explicit run ID")
        want = {"week_step": 1, **self.raw["splits"][role]}
        full_source = self._manifest(self.run_id("full"))["source"]["source"]
        matches = []
        for m in sorted(self.feature_root.glob("trader_features_*/manifest.json")):
            man = json.loads(m.read_text())
            if (man.get("status") == "validated" and scope_of(man) == want
                    and man["source"]["source"] == full_source):
                matches.append(man["run_id"])
        return matches[-1] if matches else None

    def _manifest(self, run_id):
        p = self.feature_root / run_id / "manifest.json"
        if not p.exists():
            raise DatasetError(f"No manifest for {run_id} under {self.feature_root}")
        return json.loads(p.read_text())

    def load_run(self, role):
        run_id = self.run_id(role)
        if run_id is None:
            return None
        return load_features(run_id, root=self.feature_root)

    def experiment_inputs(self, experiment):
        """Configured inputs for experiment A or B; rejects anything outside the allowed sets."""
        cols = list(self.raw["experiments"][experiment])
        problems = []
        for c in cols:
            f = registry.BY_NAME.get(c)
            if f is None:
                problems.append(f"{c}: not in the feature registry (similarity and other columns are not allowed)")
            elif f.role not in ("feature", "indicator") or f.set not in ALLOWED_INPUT_SETS[experiment]:
                problems.append(f"{c}: set {f.set} is not allowed in experiment {experiment}")
        if len(set(cols)) != len(cols):
            problems.append("duplicate columns")
        if problems:
            raise ConfigError(f"experiments.{experiment}: " + "; ".join(problems))
        return cols

    @property
    def experiment_status(self):
        return self.raw["experiments"].get("status", "proposed")


def output_dir(cfg, notebook, run_id):
    """data/local/analysis/<notebook>/<feature_run_id>/ (catalog 7.1)."""
    d = cfg.analysis_root / notebook / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_manifest(out_dir, notebook, cfg, ds, extra=None):
    """Small output manifest: input run, config values, seed, library versions, file hashes. Written last."""
    import hashlib
    import platform
    from datetime import datetime, timezone

    import matplotlib
    import numpy as np
    import pandas as pd

    from pipeline.features.extract import git_commit

    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(Path(out_dir).iterdir()) if p.is_file() and p.name != "manifest.json"}
    manifest = {
        "notebook": notebook,
        "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "feature_run_id": ds.run_id,
        "feature_source": ds.manifest["source"]["source"],
        "feature_content_sha256": ds.manifest["content_sha256"],
        "config_path": str(cfg.path),
        "config": cfg.raw,
        "seed": cfg.seed,
        "git_commit": git_commit(REPO),
        "versions": {"python": platform.python_version(), "numpy": np.__version__,
                     "pandas": pd.__version__, "matplotlib": matplotlib.__version__},
        "files": files,
        **(extra or {}),
    }
    (Path(out_dir) / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest


def load_config(path=None):
    path = Path(path or os.environ.get("TRADER_ANALYSIS_CONFIG") or DEFAULT_CONFIG)
    if not path.exists():
        raise ConfigError(f"Config not found: {path}")
    return AnalysisConfig(path, yaml.safe_load(path.read_text()))
