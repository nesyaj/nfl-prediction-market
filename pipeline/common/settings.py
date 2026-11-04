"""Load shared settings from config/settings.yaml and secrets from .env.

Usage:
    from pipeline.common.settings import load_settings, REPO_ROOT
    settings = load_settings()
    settings["sources"]["polymarket_data"]["base_url"]
"""

import os
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = REPO_ROOT / "config" / "settings.yaml"
ENV_PATH = REPO_ROOT / ".env"


def load_env_file(path=ENV_PATH):
    """Read KEY=VALUE lines from .env into os.environ. Existing variables win.

    Kept dependency-free on purpose. Blank lines and # comments are skipped.
    """
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_settings(path=SETTINGS_PATH):
    """Return settings.yaml as a dict, after loading .env into the environment."""
    load_env_file()
    with open(path) as f:
        return yaml.safe_load(f)
