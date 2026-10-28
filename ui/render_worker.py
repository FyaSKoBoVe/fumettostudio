"""Lavori di rendering pagina in un thread (anteprima di stampa)."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from export.image_export import RenderOptions, render_page
from models.document import Page


class RenderJob(QThread):
    """Renderizza una pagina a bassa risoluzione per l'anteprima."""

    done = Signal(QImage)
    failed = Signal(str)

    def __init__(self, page: Page, options: RenderOptions, parent=None) -> None:
        super().__init__(parent)
        self.page = page
        self.options = options

    def run(self) -> None:  # eseguito nel thread
        try:
            result = render_page(self.page, self.options)
            self.done.emit(result.image)
        except Exception as exc:  # pragma: no cover - difensivo
            self.failed.emit(str(exc))
