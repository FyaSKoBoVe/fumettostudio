"""Formati pagina predefiniti (rifilati, in millimetri) e helper relativi.

Ogni formato è memorizzato come ``(larghezza_mm, altezza_mm)`` in orientamento
**verticale**; l'orientamento orizzontale si ottiene scambiando i due valori.
"""

from __future__ import annotations

from dataclasses import dataclass

from .units import inch_to_mm

SizeMM = tuple[float, float]


@dataclass(frozen=True)
class PageFormat:
    """Descrizione di un formato pagina.

    Attributes:
        key: identificatore stabile (usato nel file di progetto).
        label: nome mostrato nell'interfaccia.
        width_mm: larghezza in mm in orientamento verticale.
        height_mm: altezza in mm in orientamento verticale.
        description: nota descrittiva per l'utente.
    """

    key: str
    label: str
    width_mm: float
    height_mm: float
    description: str = ""

    @property
    def portrait(self) -> SizeMM:
        """Dimensioni ``(larghezza, altezza)`` in verticale."""
        return (self.width_mm, self.height_mm)

    @property
    def landscape(self) -> SizeMM:
        """Dimensioni ``(larghezza, altezza)`` in orizzontale."""
        return (self.height_mm, self.width_mm)

    def size(self, orientation: str = "portrait") -> SizeMM:
        """Restituisce le dimensioni per l'orientamento richiesto."""
        return self.landscape if orientation == "landscape" else self.portrait


PAGE_FORMATS: dict[str, PageFormat] = {
    "a4": PageFormat("a4", "A4 (210 × 297 mm)", 210.0, 297.0, "Standard europeo, il più comune per fanzine e albi."),
    "a5": PageFormat("a5", "A5 (148 × 210 mm)", 148.0, 210.0, "Formato tascabile / manga economico."),
    "a3": PageFormat("a3", "A3 (297 × 420 mm)", 297.0, 420.0, "Tavole grandi, portfolio."),
    "us_comic": PageFormat(
        "us_comic",
        "Comic USA (6.625 × 10.25 in)",
        6.625 * 25.4,
        10.25 * 25.4,
        "Formato classico del fumetto americano (≈ 168.3 × 260.4 mm).",
    ),
    "manga_b6": PageFormat(
        "manga_b6",
        "Manga B6 (128 × 182 mm)",
        128.0,
        182.0,
        "Formato tankōbon giapponese, letto da destra a sinistra.",
    ),
    "square": PageFormat("square", "Quadrato (210 × 210 mm)", 210.0, 210.0, "Webtoon / graphic novel quadrata."),
    "custom": PageFormat("custom", "Personalizzato (mm)", 210.0, 297.0, "Dimensioni definite a mano in millimetri."),
}

DEFAULT_FORMAT: str = "a4"


def format_for(key: str) -> PageFormat:
    """Restituisce il formato ``key`` o quello A4 se sconosciuto."""
    return PAGE_FORMATS.get(key, PAGE_FORMATS[DEFAULT_FORMAT])


def size_mm(key: str, orientation: str = "portrait", custom: SizeMM | None = None) -> SizeMM:
    """Dimensioni in mm per formato, orientamento e (se ``custom``) dimensioni proprie."""
    if key == "custom" and custom is not None:
        w, h = custom
        return (h, w) if orientation == "landscape" else (w, h)
    return format_for(key).size(orientation)


def size_in(key: str, orientation: str = "portrait") -> tuple[float, float]:
    """Dimensioni in pollici (utile per i PDF)."""
    w, h = format_for(key).size(orientation)
    return (w / 25.4, h / 25.4)


def preset_sizes_mm() -> dict[str, SizeMM]:
    """Dizionario ``key -> dimensioni verticali`` utile per l'interfaccia."""
    return {k: f.portrait for k, f in PAGE_FORMATS.items()}


__all__ = [
    "DEFAULT_FORMAT",
    "PAGE_FORMATS",
    "PageFormat",
    "SizeMM",
    "format_for",
    "inch_to_mm",
    "preset_sizes_mm",
    "size_in",
    "size_mm",
]
