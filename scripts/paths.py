"""
Project-root anchored paths.

Scripts used to open files like "data/portfolio_state.json" relative to
the current directory, so running one from anywhere but the project root
silently read (or created) the wrong file. Every script now resolves its
default paths through here.
"""

from pathlib import Path
from typing import Union

ROOT = Path(__file__).resolve().parent.parent

CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
RESEARCH_DIR = ROOT / "research"
LOGS_DIR = ROOT / "logs"
API_KEYS_FILE = CONFIG_DIR / "api_keys.json"
PORTFOLIO_FILE = DATA_DIR / "portfolio_state.json"


def project_path(p: Union[str, Path]) -> Path:
    """Absolute paths pass through; relative ones are taken from the
    project root, not the current directory."""
    p = Path(p).expanduser()
    return p if p.is_absolute() else ROOT / p
