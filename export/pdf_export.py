"""Esportazione PDF multipagina con la stessa composizione usata per la stampa."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice
from reportlab.lib.utils import ImageReader

from models.document import ComicDocument, Page

Progress = Callable[[float, str], None]

PT_PER_MM = 72.0 / 25.4


@dataclass
class PdfOptions:
    """Opzioni dell'esportazione PDF."""

    dpi: int = 300
    include_bleed: bool = True
    crop_marks: bool = True
    color_mode: str = "rgb"  # rgb | gray | cmyk
    icc_profile: str = ""  # profilo CMYK/grigio (vuoto = primo disponibile)
    jpeg_quality: int = 92  # 100 = compressione senza perdita (PNG/Flate)
    lossless: bool = False
    pages: list[int] | None = None  # indici 0-based; None = tutte
    title: str = ""
    author: str = ""
    max_megapixels: float = 200.0


def _page_size_pt(page: Page, opts: PdfOptions) -> tuple[float, float]:
    w, h = page.settings.size()
    bleed = page.settings.bleed_mm if opts.include_bleed else 0.0
    extra = page.settings.margin_mm if opts.crop_marks else 0.0
    return ((w + 2 * bleed + 2 * extra) * PT_PER_MM, (h + 2 * bleed + 2 * extra) * PT_PER_MM)


def export_pdf(
    doc: ComicDocument,
    path: str,
    opts: PdfOptions | None = None,
    progress: Progress | None = None,
) -> str:
    """Esporta l'albo in PDF multipagina.

    Args:
        doc: documento completo.
        path: file PDF di destinazione.
        opts: opzioni (default: tutte le pagine, 300 DPI, bleed e crop marks).
        progress: callback ``(frazione, messaggio)`` per la barra di avanzamento.

    Returns:
        Il percorso del PDF creato.
    """
    from reportlab.pdfgen import canvas as rl_canvas
    from export.image_export import RenderOptions, render_page

    opts = opts or PdfOptions()
    indices = opts.pages if opts.pages is not None else list(range(len(doc.pages)))
    if not indices:
        raise ValueError("Nessuna pagina da esportare.")
    output_dir = os.path.dirname(os.path.abspath(path))
    descriptor, temporary_path = tempfile.mkstemp(prefix=".fumetto_pdf_", suffix=".pdf", dir=output_dir)
    os.close(descriptor)
    try:
        canvas = rl_canvas.Canvas(temporary_path, pagesize=(595, 842), pageCompression=1)
        canvas.setTitle(opts.title or doc.title)
        canvas.setAuthor(opts.author or doc.author)
        canvas.setCreator("Fumetto Studio")
        for n, idx in enumerate(indices):
            page = doc.pages[idx]
            w_pt, h_pt = _page_size_pt(page, opts)
            canvas.setPageSize((w_pt, h_pt))
            render_options = RenderOptions(
                dpi=opts.dpi,
                include_bleed=opts.include_bleed,
                crop_marks=opts.crop_marks,
                color_mode="gray" if opts.color_mode == "gray" else "rgb",
                max_megapixels=opts.max_megapixels,
                jpeg_quality=opts.jpeg_quality,
            )

            def report_progress(fraction: float, message: str) -> None:
                if progress:
                    progress((n + fraction) / len(indices), f"Pagina {n + 1}/{len(indices)}: {message}")

            rendered = render_page(page, render_options, report_progress)
            buffer = QBuffer()
            if not buffer.open(QIODevice.WriteOnly):
                raise RuntimeError("Impossibile preparare l'immagine della pagina PDF.")
            image_format = "PNG" if opts.lossless else "JPEG"
            quality = 100 if opts.lossless else max(40, min(100, opts.jpeg_quality))
            if not rendered.image.save(buffer, image_format, quality):
                buffer.close()
                raise RuntimeError(f"Impossibile codificare la pagina PDF in {image_format}.")
            image_data = bytes(buffer.data())
            buffer.close()
            canvas.drawImage(
                ImageReader(io.BytesIO(image_data)),
                0,
                0,
                width=w_pt,
                height=h_pt,
                preserveAspectRatio=False,
                mask=None,
            )
            canvas.showPage()
        canvas.save()
        os.replace(temporary_path, path)
    finally:
        with contextlib.suppress(OSError):
            os.remove(temporary_path)
    print(f"[pdf] {len(indices)} pagine raster in {opts.dpi} DPI → {path}")
    return path


# --- stime basate su misure reali (calibrate sul campo, non su valori a caso) ---
SECONDS_PER_MEGAPIXEL = 1.35
"""Tempo misurato per ricomporre + applicare un effetto a 1 MP (300/600 DPI)."""
SECONDS_PER_PAGE = 0.35
"""Overhead per pagina (composizione e codifica PDF)."""


def estimate_pdf_size(doc: ComicDocument, opts: PdfOptions | None = None, pages: list[int] | None = None) -> float:
    """Stima in MB del PDF raster alla risoluzione e qualità scelte."""
    opts = opts or PdfOptions()
    indices = pages if pages is not None else list(range(len(doc.pages)))
    from export.image_export import RenderOptions, page_pixel_size

    render_options = RenderOptions(dpi=opts.dpi, include_bleed=opts.include_bleed, crop_marks=opts.crop_marks)
    q = max(40, min(100, opts.jpeg_quality)) / 100.0
    bytes_per_px = 0.06 + 0.55 * q**2  # JPEG: ~0,06–0,6 B/px
    if opts.lossless:
        bytes_per_px = 1.1
    total_bytes = 0.0
    for idx in indices:
        width, height = page_pixel_size(doc.pages[idx], render_options)
        total_bytes += width * height * bytes_per_px + 20_000
    return total_bytes / (1024 * 1024)


def estimate_time_seconds(doc: ComicDocument, opts: PdfOptions | None = None, pages: list[int] | None = None) -> float:
    """Stima del tempo di esportazione (secondi) a partire dai pixel delle pagine."""
    opts = opts or PdfOptions()
    indices = pages if pages is not None else list(range(len(doc.pages)))
    from export.image_export import RenderOptions, page_pixel_size

    render_options = RenderOptions(dpi=opts.dpi, include_bleed=opts.include_bleed, crop_marks=opts.crop_marks)
    mp = 0.0
    for idx in indices:
        width, height = page_pixel_size(doc.pages[idx], render_options)
        mp += width * height / 1e6
    return SECONDS_PER_PAGE * len(indices) + SECONDS_PER_MEGAPIXEL * mp
