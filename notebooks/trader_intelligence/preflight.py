"""Dependency and environment preflight for the trader intelligence scripts.

    python notebooks/trader_intelligence/preflight.py --source gold    # or --source local

Checks the Python version, the active virtual environment, required packages and their minimum
versions, and the inputs each source needs (.env MySQL values for gold; bronze and a validated
graph extract for local). It only reports: it never installs anything. Exit code 2 on any problem.

Standard library only, so it runs before any third-party import can fail.
"""

import importlib.metadata
import importlib.util
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
INSTALL_HINT = "python -m pip install -r requirements-analysis.txt"
MIN_PYTHON = (3, 10)

# (import name, distribution name on PyPI, minimum version, why)
ANALYSIS_PACKAGES = [
    ("numpy", "numpy", "2.1", "arrays"),
    ("pandas", "pandas", "2.2.3", "data frames"),
    ("scipy", "scipy", "1.14.1", "Spearman correlation inside pandas"),
    ("matplotlib", "matplotlib", "3.9.2", "figures"),
]
GOLD_PACKAGES = [
    ("sqlalchemy", "SQLAlchemy", "2.0", "RDS connection"),
    ("pymysql", "PyMySQL", "1.1", "MySQL driver"),
    ("yaml", "PyYAML", "6.0", "pipeline.common.settings"),
]
GOLD_ENV = ("MYSQL_HOST", "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD")


def version_tuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def check_packages(packages):
    problems = []
    for module, dist, minimum, why in packages:
        if importlib.util.find_spec(module) is None:
            problems.append(f"missing package {dist} (>= {minimum}) - needed for {why}")
            continue
        try:
            installed = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            continue                                  # importable but no metadata; accept
        if version_tuple(installed) < version_tuple(minimum):
            problems.append(f"{dist} {installed} is older than the required {minimum} - needed for {why}")
    return problems


def read_env_keys(path):
    """Names of non-empty KEY=VALUE entries in .env (values are never printed)."""
    keys = set()
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if value.strip().strip('"').strip("'"):
                    keys.add(key.strip())
    return keys


def check(source):
    problems, notes = [], []
    if sys.version_info < MIN_PYTHON:
        problems.append(f"Python {sys.version.split()[0]} is too old; need {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ (project venv uses 3.13)")
    if sys.prefix == sys.base_prefix:
        notes.append("no virtual environment is active (run: source .venv/bin/activate)")
    problems += check_packages(ANALYSIS_PACKAGES)
    if source == "gold":
        problems += check_packages(GOLD_PACKAGES)
        env = read_env_keys(REPO / ".env")
        missing = [k for k in GOLD_ENV if k not in env]
        if not (REPO / ".env").exists():
            problems.append(".env not found in the repository root (copy .env.example and fill the MySQL values)")
        elif missing:
            problems.append(f".env is missing values for: {', '.join(missing)}")
    if source == "local":
        trades = REPO / "data" / "bronze" / "Bronze" / "polymarket_data" / "trades" / "season=2026"
        if not trades.exists():
            problems.append(f"local bronze trades not found: {trades.relative_to(REPO)}")
        extracts = sorted((REPO / "data" / "local" / "graph").glob("graph_extract_*/manifest.json"))
        if not extracts:
            problems.append("no graph extract found (run: python -m pipeline.graph.extract)")
    return problems, notes


def require(source="local"):
    """Exit with a clear message if anything is missing. Call before third-party imports."""
    problems, notes = check(source)
    for n in notes:
        print(f"preflight note: {n}", file=sys.stderr)
    if problems:
        print(f"\nPreflight failed for --source {source} (interpreter: {sys.executable}):", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        if any("package" in p or "older than" in p for p in problems):
            print(f"\nInstall the analysis dependencies with:\n  {INSTALL_HINT}", file=sys.stderr)
        raise SystemExit(2)


def source_from_argv(argv=None, default="local"):
    argv = sys.argv[1:] if argv is None else argv
    for i, a in enumerate(argv):
        if a == "--source" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--source="):
            return a.split("=", 1)[1]
    return default


def report(source):
    print(f"Python      {sys.version.split()[0]}  ({sys.executable})")
    print(f"Virtualenv  {'active' if sys.prefix != sys.base_prefix else 'NOT active'}")
    for module, dist, minimum, _ in ANALYSIS_PACKAGES + (GOLD_PACKAGES if source == "gold" else []):
        try:
            v = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            v = "missing"
        print(f"  {dist:<11} {v:<10} (>= {minimum})")


if __name__ == "__main__":
    src = source_from_argv()
    if src not in ("local", "gold"):
        print("usage: preflight.py --source {local,gold}", file=sys.stderr)
        raise SystemExit(2)
    report(src)
    require(src)
    print(f"Preflight passed for --source {src}.")
