"""Code provenance for similarity reports (D-028): commit, dirty-tree flag, peak memory.

Dirty means: any modified or staged tracked file, or any untracked file under a code directory
(pipeline/, sql/, graph/, tests/). Untracked notes elsewhere (for example docs/reviews/) do not
count. Uses read-only `git --no-optional-locks status`; never writes to the repository.
"""

import resource
import subprocess
import sys

from pipeline.features.extract import git_commit  # reads .git files, no git command

CODE_DIRS = ("pipeline/", "sql/", "graph/", "tests/")


def dirty_paths(repo):
    """List of paths that make the tree dirty, or None if git is unavailable."""
    try:
        out = subprocess.run(
            ["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=all"],
            cwd=repo, capture_output=True, text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return classify_status(out)


def classify_status(porcelain):
    paths = []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        code, path = line[:2], line[3:]
        if code == "??":
            if path.startswith(CODE_DIRS):
                paths.append(path)
        else:
            paths.append(path)
    return paths


def provenance(repo):
    paths = dirty_paths(repo)
    return {"git_commit": git_commit(repo), "git_dirty": None if paths is None else bool(paths),
            "git_dirty_paths": paths}


def peak_memory_mb(children=False):
    """Peak resident memory of this process, or of the largest finished child process (worker)
    when children=True. ru_maxrss is KB on Linux, bytes on macOS."""
    peak = resource.getrusage(resource.RUSAGE_CHILDREN if children else resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024, 1)
