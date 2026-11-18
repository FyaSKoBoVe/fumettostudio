"""Percorsi degli asset, anche nelle build PyInstaller."""

from __future__ import annotations

import sys
from pathlib import Path


def assets_dir() -> Path:
    """Cartella ``assets`` sia in esecuzione normale sia nel bundle."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "assets"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


def asset_path(relative_path: str) -> Path:
    """Risolve un percorso relativo agli asset e impedisce di uscire dalla cartella."""
    root = assets_dir().resolve()
    path = (root / relative_path).resolve()
    if path != root and root not in path.parents:
        raise ValueError(f"Percorso asset non valido: {relative_path}")
    return path
