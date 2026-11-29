"""Cartella iniziale condivisa dai dialoghi dei progetti."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings


_LAST_PROJECT_DIRECTORY_KEY = "project/last_directory"


def project_dialog_directory(settings: QSettings | None = None) -> str:
    """Restituisce l'ultima cartella progetto valida, oppure la home."""
    settings = settings or QSettings()
    directory = Path(
        settings.value(_LAST_PROJECT_DIRECTORY_KEY, str(Path.home()), type=str)
    ).expanduser()
    if not directory.is_dir():
        directory = Path.home()
    return str(directory)


def remember_project_path(path: str, settings: QSettings | None = None) -> None:
    """Memorizza la cartella del progetto aperto per il prossimo dialogo."""
    settings = settings or QSettings()
    settings.setValue(
        _LAST_PROJECT_DIRECTORY_KEY,
        str(Path(path).expanduser().resolve().parent),
    )
