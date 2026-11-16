"""Esportazione CBZ: archivio ZIP con una immagine per pagina."""

from __future__ import annotations

import contextlib
import os
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice

from models.document import ComicDocument

Progress = Callable[[float, str], None]


@dataclass
class CBZOptions:
    """Opzioni dell'esportazione per lettori di fumetti."""

    dpi: int = 150
    color_mode: str = "rgb"
    jpeg_quality: int = 92
    lossless: bool = False
    pages: list[int] | None = None
    max_megapixels: float = 200.0


def export_cbz(
    doc: ComicDocument,
    path: str,
    opts: CBZOptions | None = None,
    progress: Progress | None = None,
) -> str:
    """Esporta le pagine selezionate in un archivio CBZ ordinato."""
    from export.image_export import RenderOptions, render_page

    opts = opts or CBZOptions()
    indices = opts.pages if opts.pages is not None else list(range(len(doc.pages)))
    if not indices:
        raise ValueError("Nessuna pagina da esportare.")

    output_dir = os.path.dirname(os.path.abspath(path))
    descriptor, temporary_path = tempfile.mkstemp(prefix=".fumetto_cbz_", suffix=".cbz", dir=output_dir)
    os.close(descriptor)
    image_format = "PNG" if opts.lossless else "JPEG"
    extension = "png" if opts.lossless else "jpg"
    render_options = RenderOptions(
        dpi=opts.dpi,
        include_bleed=False,
        crop_marks=False,
        color_mode="gray" if opts.color_mode == "gray" else "rgb",
        max_megapixels=opts.max_megapixels,
        jpeg_quality=opts.jpeg_quality,
    )
    try:
        with zipfile.ZipFile(temporary_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for page_number, page_index in enumerate(indices, start=1):
                page = doc.pages[page_index]

                def report_progress(fraction: float, message: str) -> None:
                    if progress:
                        progress(
                            (page_number - 1 + fraction) / len(indices),
                            f"Pagina {page_number}/{len(indices)}: {message}",
                        )

                rendered = render_page(page, render_options, report_progress)
                rendered.image.setDotsPerMeterX(round(opts.dpi / 0.0254))
                rendered.image.setDotsPerMeterY(round(opts.dpi / 0.0254))
                buffer = QBuffer()
                if not buffer.open(QIODevice.WriteOnly):
                    raise RuntimeError(f"Impossibile preparare l'immagine della pagina {page_number}.")
                quality = 100 if opts.lossless else max(40, min(100, opts.jpeg_quality))
                if not rendered.image.save(buffer, image_format, quality):
                    buffer.close()
                    raise RuntimeError(f"Impossibile codificare la pagina {page_number} in {image_format}.")
                archive.writestr(f"page_{page_number:04d}.{extension}", bytes(buffer.data()))
                buffer.close()
                if progress:
                    progress(page_number / len(indices), f"Pagina {page_number}/{len(indices)} completata")
        os.replace(temporary_path, path)
    finally:
        with contextlib.suppress(OSError):
            os.remove(temporary_path)
    return path
