"""Loader for validated similarity runs (refuses unvalidated or modified runs).

    from pipeline.similarity.dataset import load_similarity
    ds = load_similarity()              # newest validated run under data/local/similarity/
    ds.df, ds.summary, ds.manifest, ds.registry

Similarity columns are set G: never inputs to behavioural clustering (D-028).
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from pipeline.similarity import params

REPO = Path(__file__).resolve().parents[2]
SIM_ROOT = REPO / "data" / "local" / "similarity"


class DatasetError(Exception):
    pass


@dataclass
class SimilarityDataset:
    run_id: str
    path: Path
    manifest: dict
    summary: dict
    registry: pd.DataFrame
    df: pd.DataFrame


def list_runs(root=SIM_ROOT, validated_only=True, source=None, allow_provisional=False):
    ok = {"validated", "provisional"} if allow_provisional else {"validated"}
    runs = []
    for m in sorted(Path(root).glob("trader_similarity_*/manifest.json")):
        doc = json.loads(m.read_text())
        if validated_only and doc.get("status") not in ok:
            continue
        if source and doc.get("source", {}).get("source") != source:
            continue
        if doc.get("parameters", {}).get("nulls", {}).get("seed", params.NULLS["seed"]) != params.NULLS["seed"]:
            continue                     # seed-robustness runs are loaded only by explicit run_id
        runs.append(m.parent.name)
    return runs


def load_similarity(run_id=None, root=SIM_ROOT, source=None, allow_provisional=False):
    """allow_provisional: also accept runs whose null criteria differ from D-028 (pending approval).
    Only for tools that use the observed columns (cross-check, benchmark), never for analysis."""
    root = Path(root)
    if run_id is None:
        runs = list_runs(root, source=source, allow_provisional=allow_provisional)
        if not runs:
            raise DatasetError(f"No validated similarity run under {root}. Run: python -m pipeline.similarity.extract")
        run_id = runs[-1]
    path = root / run_id
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest.get("status") not in ({"validated", "provisional"} if allow_provisional else {"validated"}):
        raise DatasetError(f"{run_id} is not validated (status {manifest.get('status')!r})")
    for name, info in manifest["files"].items():
        if hashlib.sha256((path / name).read_bytes()).hexdigest() != info["sha256"]:
            raise DatasetError(f"{name} does not match its manifest hash")
    return SimilarityDataset(run_id, path, manifest, json.loads((path / "similarity_summary.json").read_text()),
                             pd.DataFrame(json.loads((path / "registry.json").read_text())["features"]),
                             pd.read_parquet(path / "wallet_similarity.parquet"))
