"""P4.0: write the validated wallet x market incidence to a local snapshot for notebooks 08 and 09.

    python -m pipeline.similarity.snapshot --source gold      # authoritative (Q8)
    python -m pipeline.similarity.snapshot --source local     # development: local bronze rebuild

The notebooks have no database access (catalog 7.1), so they read this snapshot instead. The
command stops, and writes nothing, unless the incidence content hash equals the hash pinned in
config/trader_analysis.yaml (communities.pinned_incidence_sha256), which is the incidence of the
validated Phase C Gold run trader_similarity_20261119T223359Z_2fcbc3. Gold and local have the same
hash (similarity.md 16.1), so either source gives byte-identical analysis inputs.

Writes <snapshot_root>/incidence_<hash12>_<source>/:
    wallet_market.parquet   one row per wallet x market (100,442): proxy_wallet, game_id, week, trades, pre_trades
    manifest.json           written LAST: status, source, hashes, checks, provenance

This is the same frame Phase C reads (sources.run_gold / run_local); it contains no wallet pair.

Loading (used by the notebooks):

    from pipeline.similarity.snapshot import load_snapshot
    snap = load_snapshot(cfg)          # verified: manifest validated, file hash, content hash = pinned
    snap.wm, snap.manifest, snap.source
"""

import argparse
import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from pipeline.similarity import incidence, params, provenance, reconcile

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO / "data" / "local" / "similarity"
SOURCES = ("gold", "local")
FILE = "wallet_market.parquet"


class SnapshotError(Exception):
    pass


@dataclass
class Snapshot:
    path: Path
    source: str
    manifest: dict
    wm: pd.DataFrame


def snapshot_dir(root, sha256, source):
    return Path(root) / f"incidence_{sha256[:12]}_{source}"


def _file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pinned_from_config(cfg):
    c = cfg.raw.get("communities") or {}
    sha = c.get("pinned_incidence_sha256")
    if not sha:
        raise SnapshotError("config has no communities.pinned_incidence_sha256")
    return c.get("pinned_similarity_run"), sha


def root_from_config(cfg):
    value = (cfg.raw.get("communities") or {}).get("snapshot_root", "data/local/similarity")
    p = Path(value)
    return p if p.is_absolute() else REPO / p


def pinned_run_hash(run_id, sim_root=DEFAULT_ROOT):
    """Incidence hash recorded by the pinned similarity run, or None if the run is not on this machine."""
    p = Path(sim_root) / str(run_id) / "manifest.json"
    if not p.exists():
        return None
    return json.loads(p.read_text()).get("incidence_content_sha256")


def checks_for(wm, ref, pinned_sha):
    """Structure and Gold-total checks from C1 (reused unchanged) plus the pinned-hash identity."""
    results = []
    reconcile.structure_checks(wm, results)
    reconcile.gold_total_checks(wm, ref, results)
    sha = incidence.content_sha256(wm)
    reconcile._check(results, "P4.0 incidence content hash = pinned Phase C hash", sha[:16], pinned_sha[:16],
                     passed=sha == pinned_sha, detail=sha)
    return results, sha


def write_snapshot(wm, ref, meta, pinned_run, pinned_sha, root=DEFAULT_ROOT, started=None, seconds=None):
    """Write the snapshot only if every check passes. Returns (path or None, manifest dict)."""
    results, sha = checks_for(wm, ref, pinned_sha)
    ok = all(c["passed"] is True for c in results)
    manifest = {
        "dataset": "wallet_market_incidence_snapshot",
        "status": "validated" if ok else "failed",
        "decision": "D-032 (P4.0)",
        "source": meta,
        "pinned_similarity_run": pinned_run,
        "pinned_incidence_sha256": pinned_sha,
        "incidence_content_sha256": sha,
        "scope": dict(params.SCOPE),
        "rows": int(len(wm)),
        "wallets": int(wm.proxy_wallet.nunique()),
        "markets": int(wm.game_id.nunique()),
        "gold_reference": ref,
        "checks": results,
        **provenance.provenance(REPO),
        "started_utc": started,
        "seconds": seconds,
    }
    if not ok:
        return None, manifest
    out = snapshot_dir(root, sha, meta["source"])
    out.mkdir(parents=True, exist_ok=True)
    wm.to_parquet(out / FILE, index=False)
    manifest["files"] = {FILE: {"sha256": _file_sha256(out / FILE), "bytes": (out / FILE).stat().st_size}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))   # LAST
    return out, manifest


def find_snapshot(root, pinned_sha, source="auto"):
    """Path of the snapshot to use. auto: Gold if present (authoritative), else local."""
    order = ("gold", "local") if source == "auto" else (source,)
    for s in order:
        p = snapshot_dir(root, pinned_sha, s)
        if (p / "manifest.json").exists():
            return p, s
    raise SnapshotError(f"No validated incidence snapshot for hash {pinned_sha[:12]} under {root} "
                        f"(source {source}). Run: python -m pipeline.similarity.snapshot --source gold "
                        f"(or --source local for development)")


def load_snapshot(cfg=None, root=None, pinned_sha=None, source=None, verify_content=True):
    """Load and verify a snapshot. With cfg, settings come from the config `communities` section."""
    if cfg is not None:
        c = cfg.raw["communities"]
        root = root or root_from_config(cfg)
        pinned_sha = pinned_sha or c["pinned_incidence_sha256"]
        source = source or c.get("snapshot_source", "auto")
    root = Path(root or DEFAULT_ROOT)
    path, src = find_snapshot(root, pinned_sha, source or "auto")
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest.get("status") != "validated":
        raise SnapshotError(f"{path.name} is not validated (status {manifest.get('status')!r})")
    if manifest.get("incidence_content_sha256") != pinned_sha:
        raise SnapshotError(f"{path.name}: manifest hash differs from the pinned hash")
    if _file_sha256(path / FILE) != manifest["files"][FILE]["sha256"]:
        raise SnapshotError(f"{path.name}/{FILE} does not match its manifest hash (file changed)")
    wm = pd.read_parquet(path / FILE)
    if verify_content and incidence.content_sha256(wm) != pinned_sha:
        raise SnapshotError(f"{path.name}: content hash of the loaded rows differs from the pinned hash")
    return Snapshot(path, src, manifest, wm)


def main(argv=None):
    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso
    from pipeline.features import deps
    from pipeline.features.analysis_config import load_config

    parser = argparse.ArgumentParser(description="Write the validated incidence snapshot (Package 4, P4.0)")
    parser.add_argument("--source", choices=SOURCES, default="gold")
    parser.add_argument("--out-root", help="default: communities.snapshot_root in the config")
    parser.add_argument("--extract-dir", help="local source only: graph extract to rebuild from")
    args = parser.parse_args(argv)

    deps.require(args.source)
    cfg = load_config()
    pinned_run, pinned_sha = pinned_from_config(cfg)
    run_id = new_run_id("incidence_snapshot")
    log = get_logger(run_id, REPO / "data" / "local" / "logs")
    recorded = pinned_run_hash(pinned_run)
    if recorded is not None and recorded != pinned_sha:
        log.error(f"Config hash {pinned_sha[:12]} differs from the pinned run's recorded hash {recorded[:12]}")
        return 2
    started = utc_now_iso()
    t0 = time.perf_counter()
    if args.source == "gold":
        from pipeline.similarity.sources import run_gold

        wm, ref, meta = run_gold(dict(params.SCOPE))
    else:
        from pipeline.similarity.sources import run_local

        wm, ref, meta = run_local(dict(params.SCOPE), Path(args.extract_dir) if args.extract_dir else None)
    root = Path(args.out_root) if args.out_root else root_from_config(cfg)
    out, manifest = write_snapshot(wm, ref, meta, pinned_run, pinned_sha, root, started,
                                   round(time.perf_counter() - t0, 2))
    for c in manifest["checks"]:
        log.info(f"{'PASS' if c['passed'] else 'FAIL'}  {c['check']}: {c['actual']}")
    if out is None:
        log.error(f"Snapshot NOT written: hash {manifest['incidence_content_sha256'][:12]} "
                  f"vs pinned {pinned_sha[:12]}, or a check failed. Investigate before any Package 4 analysis.")
        return 1
    log.info(f"Snapshot written: {out} ({manifest['rows']:,} rows, source {args.source}, hash {pinned_sha[:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
