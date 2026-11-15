"""Salvataggio atomico dei dati necessari a recuperare un lavoro non salvato."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from models.document import ComicDocument


class RecoveryError(RuntimeError):
    """Il file di recupero non può essere letto."""


def save_recovery(doc: ComicDocument, path: str | Path) -> None:
    """Scrive una copia indipendente del documento, senza modificarne il percorso."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"document": doc.to_dict(), "document_path": doc.path}
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = temporary.name
            json.dump(payload, temporary, ensure_ascii=False)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, target)
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass


def load_recovery(path: str | Path) -> ComicDocument:
    """Legge un documento di recupero."""
    try:
        with Path(path).open(encoding="utf-8") as recovery_file:
            payload = json.load(recovery_file)
        document_data = payload["document"]
        if not isinstance(document_data, dict):
            raise TypeError("i dati del documento non sono validi")
        doc = ComicDocument.from_dict(document_data)
        doc.path = str(payload.get("document_path", ""))
        return doc
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise RecoveryError(f"Impossibile leggere il file di recupero: {exc}") from exc


def clear_recovery(path: str | Path) -> None:
    """Rimuove la copia di recupero dopo il salvataggio o una chiusura regolare."""
    Path(path).unlink(missing_ok=True)
