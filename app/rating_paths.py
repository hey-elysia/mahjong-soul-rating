"""Locations shared by the desktop application and the standalone skill."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
OUTPUTS = Path(os.environ.get("MAJSOUL_RATING_OUTPUTS") or PROJECT / "rating_out").resolve()
RUNTIME = Path(os.environ.get("MAJSOUL_RATING_RUNTIME") or PROJECT / ".local-mortal").resolve()
_legacy_root = os.environ.get("MAJSOUL_RATING_LEGACY_HISTORY")
LEGACY_HISTORY = Path(_legacy_root).resolve() if _legacy_root else None


def cache_child(root, *parts):
    """Resolve only ordinary descendants of a configured cache directory."""
    root = root.absolute()
    child = root.joinpath(*parts)
    target = child.resolve()
    if target != child or target == root or not target.is_relative_to(root):
        raise ValueError("缓存路径无效或重定向到了其他位置。")
    return child
