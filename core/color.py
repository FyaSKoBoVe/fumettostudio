"""Gestione dei profili colore ICC e conversioni RGB / grigio / CMYK.

La conversione CMYK per la stampa richiede un profilo ICC di destinazione: questo
modulo li cerca in una cartella dell'app (``assets/icc``), nella configurazione
utente, nei percorsi standard di sistema (Ghostscript, colord…) e in quelli
indicati dalle variabili d'ambiente.

La conversione è "di verifica": il PDF prodotto resta RGB (con gli eventuali
profili dichiarati), ma le immagini possono essere convertite con **littleCMS**
(Pillow ``ImageCms``) per anteprime e file CMYK pronti per la tipografia.
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms


def _app_icc_dir() -> Path:
    """Cartella dei profili ICC dell'app (anche dentro il bundle PyInstaller)."""
    import sys

    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "assets" / "icc"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "assets" / "icc"
    return Path(__file__).resolve().parent.parent / "assets" / "icc"


APP_ICC_DIR = _app_icc_dir()

SYSTEM_ICC_DIRS = [
    Path("/usr/share/color/icc/ghostscript"),
    Path("/usr/share/color/icc/colord"),
    Path("/usr/share/color/icc"),
    Path("/usr/local/share/color/icc"),
    Path("/Library/ColorSync/Profiles"),
    Path("/System/Library/ColorSync/Profiles"),
    Path("C:/Windows/System32/spool/drivers/color"),
]


@dataclass
class ICCProfile:
    """Profilo ICC disponibile con il suo ruolo."""

    path: Path
    kind: str  # "rgb" | "cmyk" | "gray"
    name: str

    def describe(self) -> str:
        return f"{self.name} ({self.kind.upper()})"


def _profile_kind(path: Path) -> str | None:
    """Determina il tipo di spazio colore di un profilo (rgb/cmyk/gray)."""
    try:
        prof = ImageCms.getOpenProfile(str(path))
        space = prof.profile.xcolor_space.strip()
    except Exception:  # pragma: no cover - profilo illeggibile
        return None
    if space in ("RGB", "rgb"):
        return "rgb"
    if space in ("CMYK", "cmyk"):
        return "cmyk"
    if space in ("GRAY", "gray", "Gray"):
        return "gray"
    return None


def _guess_kind_from_name(name: str) -> str | None:
    low = name.lower()
    if "cmyk" in low or "swop" in low or "fogra" in low or "coated" in low:
        return "cmyk"
    if "gray" in low or "grey" in low:
        return "gray"
    if "rgb" in low or "srgb" in low or "adobe" in low or "a98" in low:
        return "rgb"
    return None


def discover_profiles() -> list[ICCProfile]:
    """Cerca i profili ICC disponibili nel sistema e nella cartella dell'app."""
    found: dict[str, ICCProfile] = {}
    dirs: list[Path] = [APP_ICC_DIR]
    extra = os.environ.get("FUMETTO_ICC_DIRS", "")
    dirs += [Path(p) for p in extra.split(os.pathsep) if p.strip()]
    dirs += SYSTEM_ICC_DIRS
    for base in dirs:
        if not base.exists():
            continue
        for path in sorted(base.glob("*.icc")) + sorted(base.glob("*.icm")):
            kind = _profile_kind(path) or _guess_kind_from_name(path.stem)
            if kind is None:
                continue
            key = path.stem.lower()
            if key not in found:
                found[key] = ICCProfile(path=path, kind=kind, name=path.stem)
    return sorted(found.values(), key=lambda p: (p.kind, p.name.lower()))


def profiles_by_kind(kind: str) -> list[ICCProfile]:
    """Profili del tipo indicato (rgb, cmyk, gray)."""
    return [p for p in discover_profiles() if p.kind == kind]


def find_profile(preferred: str = "", kind: str = "cmyk") -> ICCProfile | None:
    """Trova un profilo per nome preferito oppure il primo disponibile del tipo."""
    profiles = profiles_by_kind(kind)
    if not profiles:
        return None
    if preferred:
        for p in profiles:
            if preferred.lower() in p.name.lower():
                return p
    return profiles[0]


def srgb_profile() -> ICCProfile | None:
    """Profilo RGB di riferimento (sRGB se disponibile nel sistema)."""
    return find_profile("srgb", "rgb")


def _np_to_image(arr: np.ndarray) -> Image.Image:
    """Array RGB/grigio → immagine Pillow."""
    if arr.ndim == 2:
        return Image.fromarray(arr, mode="L")
    return Image.fromarray(arr.astype(np.uint8), mode="RGB")


def _image_to_np(img: Image.Image, keep_mode: bool = False):
    """Immagine Pillow → array NumPy (RGB, L o CMYK 4 canali)."""
    return np.asarray(img)


def convert_rgb(
    arr: np.ndarray,
    target: str = "rgb",
    profile_name: str = "",
    intent: ImageCms.Intent = ImageCms.Intent.RELATIVE_COLORIMETRIC,
) -> np.ndarray:
    """Converte un array RGB verso RGB/grigio/CMYK con profilo ICC.

    Args:
        arr: array RGB (H, W, 3) uint8.
        target: ``rgb`` (conversione a un altro profilo RGB), ``gray``, ``cmyk``.
        profile_name: nome (o parte del nome) del profilo di destinazione.
        intent: intento di rendering littleCMS (default colorimetrico relativo).

    Returns:
        Array convertito: RGB (H, W, 3), grigio (H, W) o CMYK (H, W, 4).
        Se il profilo non è disponibile si usa una conversione **approssimata**
        (formula sottrattiva) e l'array resta a 3 o 4 canali.
    """
    target = (target or "rgb").lower()
    if target == "rgb" and not profile_name:
        return arr
    img = _np_to_image(arr)
    src = srgb_profile()
    dst = find_profile(profile_name, target if target in ("cmyk", "gray", "rgb") else "cmyk")
    if target == "gray":
        if dst is None:
            gray = np.asarray(img.convert("L"))
            return gray
        try:
            transform = ImageCms.buildTransform(
                ImageCms.getOpenProfile(str(src.path)) if src else ImageCms.createProfile("sRGB"),
                ImageCms.getOpenProfile(str(dst.path)),
                "RGB",
                "L",
                renderingIntent=intent,
            )
            return np.asarray(ImageCms.applyTransform(img, transform))
        except Exception as exc:  # pragma: no cover - profilo difettoso
            print(f"[icc] conversione grigio non riuscita: {exc}")
            return np.asarray(img.convert("L"))
    if target == "cmyk":
        if dst is None:
            return rgb_to_cmyk_naive(arr)
        try:
            transform = ImageCms.buildTransform(
                ImageCms.getOpenProfile(str(src.path)) if src else ImageCms.createProfile("sRGB"),
                ImageCms.getOpenProfile(str(dst.path)),
                "RGB",
                "CMYK",
                renderingIntent=intent,
            )
            return np.asarray(ImageCms.applyTransform(img, transform))
        except Exception as exc:  # pragma: no cover
            print(f"[icc] conversione CMYK non riuscita: {exc}")
            return rgb_to_cmyk_naive(arr)
    # rgb con profilo diverso da sRGB
    if dst is None or dst.kind != "rgb":
        return arr
    try:
        transform = ImageCms.buildTransform(
            ImageCms.getOpenProfile(str(src.path)) if src else ImageCms.createProfile("sRGB"),
            ImageCms.getOpenProfile(str(dst.path)),
            "RGB",
            "RGB",
            renderingIntent=intent,
        )
        return np.asarray(ImageCms.applyTransform(img, transform))
    except Exception:  # pragma: no cover
        return arr


def rgb_to_cmyk_naive(arr: np.ndarray) -> np.ndarray:
    """Conversione RGB → CMYK approssimata (senza profili), utile come ripiego."""
    rgb = arr.astype(np.float32) / 255.0
    k = 1.0 - rgb.max(axis=2)
    denom = np.maximum(1e-6, 1.0 - k)
    c = (1.0 - rgb[..., 0] - k) / denom
    m = (1.0 - rgb[..., 1] - k) / denom
    y = (1.0 - rgb[..., 2] - k) / denom
    out = np.dstack([c, m, y, k])
    return np.clip(out * 255.0, 0, 255).astype(np.uint8)


def cmyk_to_rgb_naive(arr: np.ndarray) -> np.ndarray:
    """Conversione CMYK → RGB approssimata (per anteprime)."""
    cmyk = arr.astype(np.float32) / 255.0
    c, m, y, k = cmyk[..., 0], cmyk[..., 1], cmyk[..., 2], cmyk[..., 3]
    r = (1 - c) * (1 - k)
    g = (1 - m) * (1 - k)
    b = (1 - y) * (1 - k)
    return np.clip(np.dstack([r, g, b]) * 255.0, 0, 255).astype(np.uint8)


def cmyk_to_rgb(arr: np.ndarray, profile_name: str = "") -> np.ndarray:
    """Converte un array CMYK in RGB **con lo stesso profilo** (round-trip ICC).

    Serve per il "soft proof": convertire in CMYK con il profilo di stampa e
    riportare in RGB mantiene i colori come appariranno su quella carta.
    """
    if arr.ndim != 3 or arr.shape[2] != 4:
        return arr
    # Nota: Pillow usa canali CMYK "invertiti" (0 = inchiostro pieno) sia in
    # ingresso sia in uscita, quindi i valori prodotti da ``convert_rgb`` sono
    # già nel formato atteso qui: nessuna inversione.
    src = find_profile(profile_name, "cmyk")
    dst = srgb_profile()
    img = Image.fromarray(arr, mode="CMYK")
    if src is None:
        return cmyk_to_rgb_naive(arr)
    try:
        transform = ImageCms.buildTransform(
            ImageCms.getOpenProfile(str(src.path)),
            ImageCms.getOpenProfile(str(dst.path)) if dst else ImageCms.createProfile("sRGB"),
            "CMYK",
            "RGB",
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        )
        return np.asarray(ImageCms.applyTransform(img, transform))
    except Exception as exc:  # pragma: no cover
        print(f"[icc] round-trip CMYK→RGB non riuscito: {exc}")
        return cmyk_to_rgb_naive(arr)


def encode_tiff_cmyk(arr: np.ndarray, dpi: float, profile_name: str = "") -> bytes:
    """Codifica un array CMYK in TIFF (con eventuale profilo ICC incorporato)."""
    img = Image.fromarray(arr, mode="CMYK") if arr.shape[2] == 4 else Image.fromarray(arr).convert("CMYK")
    dst = find_profile(profile_name, "cmyk")
    buf = io.BytesIO()
    kwargs = {"dpi": (float(dpi), float(dpi)), "compression": "tiff_lzw"}
    if dst is not None:
        kwargs["icc_profile"] = dst.path.read_bytes()
    img.save(buf, format="TIFF", **kwargs)
    return buf.getvalue()


def describe_available() -> str:
    """Riepilogo dei profili trovati (per il log e la finestra «Informazioni»)."""
    profiles = discover_profiles()
    if not profiles:
        return "Nessun profilo ICC trovato: la conversione CMYK sarà approssimata."
    by_kind: dict[str, list[str]] = {}
    for p in profiles:
        by_kind.setdefault(p.kind, []).append(p.name)
    parts = [f"{k}: {', '.join(v[:4])}" for k, v in sorted(by_kind.items())]
    return "Profili ICC disponibili — " + " · ".join(parts)
