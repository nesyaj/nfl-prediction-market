"""Dependency preflight for the feature pipeline. Reports only; never installs anything."""

import importlib.metadata
import importlib.util
import re
import sys

INSTALL_HINT = "python -m pip install -r requirements-analysis.txt"

# (import name, distribution, minimum, needed for)
COMMON = [("numpy", "numpy", "2.1"), ("pandas", "pandas", "2.2.3"), ("pyarrow", "pyarrow", "18.0")]
BY_SOURCE = {
    "gold": [("sqlalchemy", "SQLAlchemy", "2.0"), ("pymysql", "PyMySQL", "1.1"), ("yaml", "PyYAML", "6.0")],
    "local": [("duckdb", "duckdb", "1.1.1"), ("sqlglot", "sqlglot", "30.0"), ("yaml", "PyYAML", "6.0")],
}


def _version(text):
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def problems(source):
    out = []
    for module, dist, minimum in COMMON + BY_SOURCE[source]:
        if importlib.util.find_spec(module) is None:
            out.append(f"missing package {dist} (>= {minimum})")
            continue
        try:
            if _version(importlib.metadata.version(dist)) < _version(minimum):
                out.append(f"{dist} {importlib.metadata.version(dist)} is older than {minimum}")
        except importlib.metadata.PackageNotFoundError:
            pass
    return out


def require(source):
    found = problems(source)
    if found:
        lines = "\n".join(f"  - {p}" for p in found)
        sys.stderr.write(f"Preflight failed for --source {source} (interpreter: {sys.executable}):\n{lines}\n"
                         f"Install with:\n  {INSTALL_HINT}\n")
        raise SystemExit(2)
