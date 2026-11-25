"""Stampa diretta delle pagine del documento tramite Qt PrintSupport."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QPageLayout, QPageSize, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter

from export.image_export import RenderOptions, render_page
from export.pdf_export import PdfOptions
from models.document import ComicDocument, Page

Progress = Callable[[float, str], None]


def _configure_page(printer: QPrinter, page: Page, options: PdfOptions) -> bool:
    width_mm, height_mm = page.settings.size()
    bleed = page.settings.bleed_mm if options.include_bleed else 0.0
    margins = page.settings.margin_mm if options.crop_marks else 0.0
    width_mm += 2 * (bleed + margins)
    height_mm += 2 * (bleed + margins)
    orientation = QPageLayout.Portrait if width_mm <= height_mm else QPageLayout.Landscape
    # Usa FuzzyMatch invece di ExactMatch per permettere alla stampante di adattare
    # il formato personalizzato alle sue capacità. Mantieni i margini predefiniti
    # della stampante invece di forzarli a zero.
    size = QPageSize(
        QSizeF(min(width_mm, height_mm), max(width_mm, height_mm)),
        QPageSize.Millimeter,
        f"Fumetto {width_mm:g} x {height_mm:g} mm",
        QPageSize.SizeMatchPolicy.FuzzyMatch,
    )
    default_margins = printer.pageLayout().margins()
    layout = QPageLayout(size, orientation, default_margins)
    return printer.setPageLayout(layout)


def _page_indices(doc: ComicDocument, options: PdfOptions) -> list[int]:
    indices = options.pages if options.pages is not None else list(range(len(doc.pages)))
    valid = [index for index in indices if 0 <= index < len(doc.pages)]
    if not valid:
        raise ValueError("Nessuna pagina selezionata per la stampa.")
    return valid


def _requested_indices(printer: QPrinter, indices: list[int]) -> list[int]:
    if printer.printRange() == QPrinter.PageRange:
        first = max(1, printer.fromPage())
        last = min(len(indices) and max(indices) + 1, printer.toPage())
        selected = [index for index in indices if first <= index + 1 <= last]
    elif printer.printRange() == QPrinter.CurrentPage:
        current = printer.fromPage() - 1
        selected = [index for index in indices if index == current]
    else:
        selected = list(indices)
    if printer.pageOrder() == QPrinter.LastPageFirst:
        selected.reverse()
    return selected


def _draw_page(painter: QPainter, printer: QPrinter, image) -> None:
    target = printer.paperRect(QPrinter.DevicePixel)
    if target.isEmpty() or image.isNull():
        raise RuntimeError("Il dispositivo di stampa non ha un formato pagina valido.")
    scaled = image.size().scaled(target.size().toSize(), Qt.KeepAspectRatio)
    destination = QRectF(
        target.x() + (target.width() - scaled.width()) / 2.0,
        target.y() + (target.height() - scaled.height()) / 2.0,
        scaled.width(),
        scaled.height(),
    )
    painter.drawImage(destination, image)


def print_document(
    doc: ComicDocument,
    options: PdfOptions | None = None,
    parent=None,
    progress: Progress | None = None,
) -> bool:
    """Apre la finestra di stampa e invia le pagine selezionate alla stampante.

    Ritorna ``False`` se l'utente annulla la finestra di stampa; gli errori
    durante rendering o invio vengono sollevati al chiamante.
    """
    opts = options or PdfOptions(dpi=300, include_bleed=False, crop_marks=False)
    indices = _page_indices(doc, opts)
    printer = QPrinter(QPrinter.HighResolution)
    printer.setResolution(opts.dpi)
    printer.setDocName(doc.title or "Fumetto Studio")
    _configure_page(printer, doc.pages[indices[0]], opts)

    dialog = QPrintDialog(printer, parent)
    dialog.setWindowTitle("Stampa fumetto")
    dialog.setMinMax(1, len(doc.pages))
    if opts.pages is not None and len(indices) == 1:
        page_number = indices[0] + 1
        dialog.setFromTo(page_number, page_number)
        dialog.setPrintRange(QPrinter.PageRange)
    if dialog.exec() != QPrintDialog.Accepted:
        return False

    pages = _requested_indices(printer, indices)
    if not pages:
        raise ValueError("L'intervallo scelto non contiene pagine da stampare.")
    if not _configure_page(printer, doc.pages[pages[0]], opts):
        raise RuntimeError("La stampante selezionata non accetta il formato della pagina.")

    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("Impossibile avviare la stampa sul dispositivo selezionato.")
    try:
        for position, page_index in enumerate(pages):
            page = doc.pages[page_index]
            if position:
                if not _configure_page(printer, page, opts):
                    raise RuntimeError(f"La stampante non accetta il formato della pagina {page_index + 1}.")
                if not printer.newPage():
                    raise RuntimeError(f"Impossibile creare la pagina {page_index + 1} nella stampa.")
            render_options = RenderOptions(
                dpi=opts.dpi,
                include_bleed=opts.include_bleed,
                crop_marks=opts.crop_marks,
                color_mode="gray" if opts.color_mode == "gray" else "rgb",
                max_megapixels=opts.max_megapixels,
            )
            rendered = render_page(page, render_options)
            _draw_page(painter, printer, rendered.image)
            if progress:
                progress((position + 1) / len(pages), f"Pagina {position + 1}/{len(pages)} inviata")
    finally:
        painter.end()
    return True
