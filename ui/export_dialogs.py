"""Cartella iniziale condivisa dai dialoghi di esportazione."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings


_LAST_EXPORT_DIRECTORY_KEY = "export/last_directory"


def export_dialog_path(filename: str, settings: QSettings | None = None) -> str:
    """Percorso iniziale per esportare, usando l'ultima cartella valida."""
    settings = settings or QSettings()
    directory = Path(settings.value(_LAST_EXPORT_DIRECTORY_KEY, str(Path.home()), type=str)).expanduser()
    if not directory.is_dir():
        directory = Path.home()
    return str(directory / filename)


def remember_export_path(path: str, settings: QSettings | None = None) -> None:
    """Memorizza la cartella scelta in modo che resti disponibile al prossimo avvio."""
    settings = settings or QSettings()
    settings.setValue(_LAST_EXPORT_DIRECTORY_KEY, str(Path(path).expanduser().resolve().parent))
