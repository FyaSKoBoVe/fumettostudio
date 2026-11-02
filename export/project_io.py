"""Progetto su disco: JSON + cartella immagini (portabile) oppure incorporato.

Formato su disco::

    mio_fumetto.fum
    mio_fumetto.assets/
        foto_ab12cd.jpg     (copie delle immagini usate, per non rompere i link)
        font/…              (opzionale)

Nel JSON (``project.json`` dentro il file .fum, che è uno ZIP) le foto hanno sia
il percorso originale (``path``) sia il percorso relativo nella cartella assets
(``rel_path``): all'apertura si prova prima ``rel_path`` e, se manca, ``path``.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from models.document import ComicDocument

PROJECT_SUFFIX = ".fum"
PROJECT_JSON = "project.json"
ASSETS_DIR = "assets"


class ProjectError(RuntimeError):
    """Errore di salvataggio/apertura del progetto."""


def _iter_photos(doc: ComicDocument):
    for page in doc.pages:
        for panel in page.panels:
            if panel.photo is not None and panel.photo.path:
                yield panel.photo


def _iter_images(doc: ComicDocument):
    yield from _iter_photos(doc)
    for page in doc.pages:
        if page.settings.background_image_path:
            yield page.settings


def save_project(doc: ComicDocument, path: str, embed_images: bool = False) -> str:
    """Salva il documento in ``path`` (estensione ``.fum``).

    Args:
        doc: documento da salvare.
        path: file di destinazione.
        embed_images: se vero salva anche le immagini dentro lo ZIP (progetto
            autoconsistente, più pesante); altrimenti crea una cartella
            ``<nome>.assets`` accanto al file con le copie usate.

    Returns:
        Il percorso del file salvato.

    Raises:
        ProjectError: se il file non è scrivibile o una foto è illeggibile.
    """
    target = Path(path)
    if target.suffix.lower() != PROJECT_SUFFIX:
        target = target.with_suffix(PROJECT_SUFFIX)
    data = doc.to_dict()
    assets: dict[str, bytes] = {}
    copied = 0
    for image in _iter_images(doc):
        src = Path(image.background_image_path if hasattr(image, "background_image_path") else image.path)
        if not src.exists():
            continue
        rel = f"{ASSETS_DIR}/{copied:03d}_{src.name}"
        if hasattr(image, "background_image_path"):
            image.background_image_rel_path = rel
        else:
            image.rel_path = rel
        copied += 1
        if embed_images:
            try:
                assets[rel] = src.read_bytes()
            except OSError as exc:  # pragma: no cover
                raise ProjectError(f"Impossibile leggere l'immagine {src.name}: {exc}") from exc
    data["project_path"] = str(target)
    try:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON, json.dumps(data, indent=1, ensure_ascii=False))
            for name, blob in assets.items():
                zf.writestr(name, blob)
        if not embed_images:
            assets_dir = target.with_suffix(".assets")
            assets_dir.mkdir(exist_ok=True)
            for image in _iter_images(doc):
                path = image.background_image_path if hasattr(image, "background_image_path") else image.path
                rel_path = (
                    image.background_image_rel_path
                    if hasattr(image, "background_image_path")
                    else image.rel_path
                )
                src = Path(path)
                if src.exists() and rel_path:
                    dest = assets_dir / Path(rel_path).name
                    if not dest.exists() or dest.stat().st_size != src.stat().st_size:
                        shutil.copy2(src, dest)
            # aggiorna i rel_path alla cartella esterna
            for image in _iter_images(doc):
                is_background = hasattr(image, "background_image_path")
                rel_path = image.background_image_rel_path if is_background else image.rel_path
                if rel_path:
                    value = f"{assets_dir.name}/{Path(rel_path).name}"
                    if is_background:
                        image.background_image_rel_path = value
                    else:
                        image.rel_path = value
            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(PROJECT_JSON, json.dumps(doc.to_dict(), indent=1, ensure_ascii=False))
    except OSError as exc:
        raise ProjectError(f"Impossibile salvare il progetto: {exc}") from exc
    doc.path = str(target)
    return str(target)


def load_project(path: str) -> ComicDocument:
    """Apre un progetto ``.fum`` e ripristina i percorsi delle foto.

    Raises:
        ProjectError: file inesistente, danneggiato o JSON non valido.
    """
    target = Path(path)
    if not target.exists():
        raise ProjectError(f"Progetto non trovato: {target}")
    try:
        with zipfile.ZipFile(target, "r") as zf:
            raw = zf.read(PROJECT_JSON)
            data = json.loads(raw.decode("utf-8"))
            # immagini incorporate: estrarre accanto al progetto
            embedded = [n for n in zf.namelist() if n.startswith(ASSETS_DIR + "/")]
            if embedded:
                out_dir = target.with_suffix(".assets")
                out_dir.mkdir(exist_ok=True)
                for name in embedded:
                    dest = out_dir / Path(name).name
                    dest.write_bytes(zf.read(name))
    except (KeyError, json.JSONDecodeError, zipfile.BadZipFile, OSError) as exc:
        raise ProjectError(f"Progetto non valido: {exc}") from exc
    doc = ComicDocument.from_dict(data)
    doc.path = str(target)
    _relink_assets(doc, target)
    return doc


def _relink_assets(doc: ComicDocument, project_path: Path) -> None:
    """Risolve i percorsi delle foto: rel_path nell'assets → path originale."""
    assets_dir = project_path.with_suffix(".assets")
    for photo in _iter_images(doc):
        is_background = hasattr(photo, "background_image_path")
        rel_path = photo.background_image_rel_path if is_background else photo.rel_path
        image_path = photo.background_image_path if is_background else photo.path
        candidates: list[Path] = []
        if rel_path:
            candidates.append(project_path.parent / rel_path)
            candidates.append(assets_dir / Path(rel_path).name)
        if image_path:
            candidates.append(Path(image_path))
        for cand in candidates:
            if cand.exists():
                if is_background:
                    photo.background_image_path = str(cand)
                else:
                    photo.path = str(cand)
                break


def default_project_path(title: str) -> str:
    """Percorso suggerito dal titolo del progetto."""
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in title).strip() or "fumetto"
    return str(Path.home() / f"{safe}{PROJECT_SUFFIX}")
