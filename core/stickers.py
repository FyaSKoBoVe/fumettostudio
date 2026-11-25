"""Libreria degli sticker raster inclusi nell'applicazione."""

from __future__ import annotations

from functools import lru_cache
import shutil
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage

from core.assets import asset_path

STICKER_PREFIX = "stickers/"

_STICKERS_DIR = asset_path(STICKER_PREFIX.lstrip("/"))


def list_sticker_categories() -> tuple[str, ...]:
    """Restituisce i nomi delle categorie (sottocartelle) presenti in assets/stickers/."""
    if not _STICKERS_DIR.is_dir():
        return ()
    return tuple(p.name for p in _STICKERS_DIR.iterdir() if p.is_dir())


def sticker_paths(sheet_name: str) -> list[str]:
    """Percorsi relativi agli asset degli sticker del foglio scelto."""
    categories = list_sticker_categories()
    if sheet_name not in categories:
        raise ValueError(f"Foglio sticker non riconosciuto: {sheet_name}")
    folder = _STICKERS_DIR / sheet_name
    if not folder.is_dir():
        raise FileNotFoundError(f"Cartella sticker non trovata: {folder}")
    return [
        f"stickers/{sheet_name}/{path.name}"
        for path in sorted(folder.glob("*.png"))
    ]


@lru_cache(maxsize=256)
def load_sticker_image(
    relative_path: str,
    color_mode: str = "color",
    contrast: float = 0.0,
    brightness: float = 0.0,
) -> QImage:
    """Carica uno sticker applicando modalità colore, contrasto e luminosità."""
    if color_mode not in ("color", "bw"):
        raise ValueError(f"Modalità colore sticker non riconosciuta: {color_mode}")
    path = asset_path(relative_path)
    image = QImage(str(path))
    if image.isNull():
        raise OSError(f"Impossibile caricare lo sticker: {path}")
    if color_mode == "bw" or abs(contrast) > 0.01 or abs(brightness) > 0.01:
        rgba = image.convertToFormat(QImage.Format_RGBA8888)
        pixels = np.frombuffer(rgba.constBits(), dtype=np.uint8)
        pixels = pixels.reshape((rgba.height(), rgba.bytesPerLine()))[:, : rgba.width() * 4]
        pixels = pixels.reshape((rgba.height(), rgba.width(), 4)).copy()
        rgb = pixels[..., :3].astype(np.float32)
        if color_mode == "bw":
            gray = (
                rgb[..., 0] * 0.299
                + rgb[..., 1] * 0.587
                + rgb[..., 2] * 0.114
            )
            rgb = np.repeat(gray[..., np.newaxis], 3, axis=2)
        rgb = (rgb - 127.5) * (1.0 + contrast / 100.0) + 127.5
        rgb += brightness * 2.55
        pixels[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        image = QImage(
            pixels.data,
            rgba.width(),
            rgba.height(),
            rgba.width() * 4,
            QImage.Format_RGBA8888,
        ).copy()
    return image
