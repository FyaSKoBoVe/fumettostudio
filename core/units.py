"""Conversioni di unità di misura per la stampa.

Tutte le misure interne del progetto sono espresse in **millimetri**; i pixel
vengono calcolati solo al momento del rendering, conoscendo i DPI di uscita.

Riferimenti:
    * 1 pollice = 25.4 mm
    * 1 punto tipografico (pt, PostScript) = 1/72 di pollice = 25.4/72 mm
    * 1 pica = 12 pt
    * LPI (linee per pollice) = retino tradizionale, 1 LPI = 25.4 linee/mm
"""

from __future__ import annotations

from typing import Final

MM_PER_INCH: Final[float] = 25.4
"""Millimetri in un pollice."""

PT_PER_INCH: Final[float] = 72.0
"""Punti tipografici (PostScript) in un pollice."""

MM_PER_PT: Final[float] = MM_PER_INCH / PT_PER_INCH
"""Millimetri in un punto tipografico (≈ 0.3528 mm)."""

PT_PER_MM: Final[float] = PT_PER_INCH / MM_PER_INCH
"""Punti tipografici in un millimetro (≈ 2.8346 pt)."""

DEFAULT_DPI: Final[int] = 300
"""DPI di stampa predefinito."""

PREVIEW_DPI: Final[int] = 110
"""DPI equivalente usato per l'anteprima a schermo (proxy leggeri)."""


def mm_to_inch(mm: float) -> float:
    """Converte millimetri in pollici."""
    return float(mm) / MM_PER_INCH


def inch_to_mm(inch: float) -> float:
    """Converte pollici in millimetri."""
    return float(inch) * MM_PER_INCH


def mm_to_px(mm: float, dpi: float) -> float:
    """Converte millimetri in pixel a una data risoluzione (risultato float)."""
    return float(mm) * float(dpi) / MM_PER_INCH


def px_to_mm(px: float, dpi: float) -> float:
    """Converte pixel in millimetri a una data risoluzione."""
    if dpi <= 0:
        raise ValueError("dpi deve essere positivo")
    return float(px) * MM_PER_INCH / float(dpi)


def mm_to_px_int(mm: float, dpi: float) -> int:
    """Converte millimetri in pixel interi (arrotondamento al più vicino)."""
    return int(round(mm_to_px(mm, dpi)))


def px_to_inch(px: float, dpi: float) -> float:
    """Converte pixel in pollici."""
    if dpi <= 0:
        raise ValueError("dpi deve essere positivo")
    return float(px) / float(dpi)


def mm_to_pt(mm: float) -> float:
    """Converte millimetri in punti tipografici."""
    return float(mm) * PT_PER_MM


def pt_to_mm(pt: float) -> float:
    """Converte punti tipografici in millimetri."""
    return float(pt) * MM_PER_PT


def pt_to_px(pt: float, dpi: float) -> float:
    """Converte punti tipografici in pixel a una data risoluzione."""
    return mm_to_px(pt_to_mm(pt), dpi)


def px_to_pt(px: float, dpi: float) -> float:
    """Converte pixel in punti tipografici a una data risoluzione."""
    return mm_to_pt(px_to_mm(px, dpi))


def lpi_to_mm(lpi: float) -> float:
    """Periodo del retino in millimetri a partire da un valore in LPI."""
    if lpi <= 0:
        raise ValueError("lpi deve essere positivo")
    return MM_PER_INCH / float(lpi)


def lpi_to_px(lpi: float, dpi: float) -> float:
    """Distanza in pixel tra due linee di retino (LPI) a una data risoluzione."""
    return mm_to_px(lpi_to_mm(lpi), dpi)


def scale_for_dpi(base_dpi: float, target_dpi: float) -> float:
    """Fattore di scala dei parametri in pixel passando da ``base_dpi`` a ``target_dpi``.

    È il cuore del principio "anteprima leggera / export nitido": ogni
    parametro espresso in pixel (spessore bordi, raggio sfocature, retino)
    viene moltiplicato per questo fattore quando si rielabora l'originale.
    """
    if base_dpi <= 0:
        raise ValueError("base_dpi deve essere positivo")
    return float(target_dpi) / float(base_dpi)


def effective_dpi(image_px: int, physical_mm: float) -> float:
    """DPI effettivi di un'immagine larga ``image_px`` pixel stampata su ``physical_mm`` mm."""
    if physical_mm <= 0:
        raise ValueError("physical_mm deve essere positivo")
    return float(image_px) * MM_PER_INCH / float(physical_mm)


def required_px(physical_mm: float, dpi: float) -> int:
    """Pixel necessari per coprire ``physical_mm`` mm a ``dpi`` (arrotondato per eccesso)."""
    return max(1, int(round(mm_to_px(physical_mm, dpi))))


def fmt_mm(value: float, decimals: int = 1) -> str:
    """Formatta un valore in millimetri con l'unità, es. ``'210.0 mm'``."""
    return f"{value:.{decimals}f} mm"
