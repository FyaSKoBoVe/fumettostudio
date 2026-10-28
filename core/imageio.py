"""Lettura immagini robusta per foto ad alta risoluzione.

Pillow è usato per la decodifica (affidabile su JPEG/TIFF/PNG e capace di
leggere i metadati EXIF), OpenCV per le elaborazioni successive. La funzione
chiave è ``load_image`` che permette di caricare un'immagine **già ridotta**
(``max_px``) per l'anteprima, oppure a piena risoluzione per l'esportazione.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None  # foto grandi: l'avviso è gestito a livello di app

SUPPORTED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".gif")


class ImageLoadError(RuntimeError):
    """Errore di lettura di un'immagine (file mancante o corrotto)."""


def is_supported(path: str | Path) -> bool:
    """Vero se l'estensione è tra quelle supportate."""
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def load_image(path: str | Path, max_px: int | None = None) -> np.ndarray:
    """Carica un'immagine come array RGB (H, W, 3) uint8.

    Args:
        path: percorso del file.
        max_px: se indicato, ridimensiona (mantenendo le proporzioni) perché il
            lato maggiore non superi questo valore in pixel. Usato per l'anteprima.

    Returns:
        Array NumPy RGB.

    Raises:
        ImageLoadError: se il file non esiste o non è decodificabile.
    """
    p = Path(path)
    if not p.exists():
        raise ImageLoadError(f"File immagine non trovato: {p}")
    try:
        with Image.open(p) as im:
            im = ImageOps.exif_transpose(im)
            im = im.convert("RGB")
            if max_px and max(im.size) > max_px:
                scale = max_px / float(max(im.size))
                new_size = (max(1, int(im.width * scale)), max(1, int(im.height * scale)))
                im = im.resize(new_size, Image.Resampling.LANCZOS)
            arr = np.asarray(im, dtype=np.uint8)
        return np.ascontiguousarray(arr)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:  # pragma: no cover - dipende dal file
        raise ImageLoadError(f"Impossibile leggere l'immagine {p.name}: {exc}") from exc


def image_size(path: str | Path) -> tuple[int, int]:
    """Dimensioni ``(larghezza, altezza)`` senza decodificare i pixel."""
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            return im.size
    except (OSError, ValueError) as exc:
        raise ImageLoadError(f"Impossibile leggere le dimensioni di {Path(path).name}: {exc}") from exc


def load_thumbnail(path: str | Path, max_px: int = 512) -> np.ndarray:
    """Carica una miniatura RGB (per il pannello pagine e i font)."""
    return load_image(path, max_px=max_px)


def save_array(
    arr: np.ndarray,
    path: str | Path,
    dpi: float = 300.0,
    quality: int = 92,
    lossless: bool = False,
    color_mode: str = "rgb",
) -> None:
    """Salva un array RGB/grigio/L in PNG, JPEG o TIFF con i metadati DPI corretti.

    Args:
        arr: immagine (H, W, 3) RGB o (H, W) in scala di grigi.
        path: percorso di destinazione (l'estensione decide il formato).
        dpi: risoluzione da scrivere nei metadati del file.
        quality: qualità JPEG (1-100).
        lossless: per JPEG/TIFF usa compressione senza perdita (TIFF LZW/PNG).
        color_mode: ``rgb`` o ``gray``.
    """
    p = Path(path)
    if arr.ndim == 3:
        img = Image.fromarray(arr, mode="RGB")
    else:
        img = Image.fromarray(arr, mode="L")
    if color_mode == "gray" and img.mode == "RGB":
        img = img.convert("L")
    elif color_mode == "rgb" and img.mode == "L":
        img = img.convert("RGB")

    ext = p.suffix.lower()
    kwargs: dict = {"dpi": (float(dpi), float(dpi))}
    if ext in (".jpg", ".jpeg"):
        if lossless:
            kwargs.update(quality=100, subsampling=0)
        else:
            kwargs.update(quality=int(quality), subsampling=0, optimize=True)
        img.save(p, format="JPEG", **kwargs)
    elif ext in (".tif", ".tiff"):
        kwargs.update(compression="tiff_lzw" if lossless else "tiff_adobe_deflate")
        img.save(p, format="TIFF", **kwargs)
    else:
        img.save(p, format="PNG", **kwargs)


def save_cmyk_tiff(arr: np.ndarray, path: str | Path, dpi: float = 300.0, profile_name: str = "") -> None:
    """Salva un array CMYK (H, W, 4) in TIFF con il profilo ICC incorporato.

    Il TIFF CMYK è il formato che i tipografi si aspettano per un file di stampa
    con separazione dei colori già fatta.
    """
    from core.color import encode_tiff_cmyk

    Path(path).write_bytes(encode_tiff_cmyk(arr, dpi, profile_name))


def encode_jpeg_bytes(arr: np.ndarray, quality: int, dpi: float) -> bytes:
    """Codifica in JPEG (in memoria) con qualità e DPI dati: usato dal PDF."""
    img = Image.fromarray(arr, mode="RGB") if arr.ndim == 3 else Image.fromarray(arr, mode="L").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=int(quality), subsampling=0, optimize=True, dpi=(dpi, dpi))
    return buf.getvalue()


def encode_png_bytes(arr: np.ndarray, dpi: float) -> bytes:
    """Codifica in PNG (senza perdita) in memoria, con DPI nei metadati."""
    img = Image.fromarray(arr, mode="RGB") if arr.ndim == 3 else Image.fromarray(arr, mode="L")
    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(dpi, dpi))
    return buf.getvalue()


def crop_box(arr: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """Ritaglia ``arr`` con ``box=(x0, y0, x1, y1)`` in pixel, con clamp ai bordi."""
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = box
    x0 = max(0, min(w - 1, int(x0)))
    y0 = max(0, min(h - 1, int(y0)))
    x1 = max(x0 + 1, min(w, int(x1)))
    y1 = max(y0 + 1, min(h, int(y1)))
    return arr[y0:y1, x0:x1]


def memory_mb(arr: np.ndarray) -> float:
    """Dimensione in MB di un array."""
    return arr.nbytes / (1024 * 1024)
