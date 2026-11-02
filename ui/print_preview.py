"""Anteprima di stampa: stima di peso/tempo, pagina in anteprima e opzioni PDF."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from export.pdf_export import PdfOptions, estimate_pdf_size, estimate_time_seconds, export_pdf
from models.document import ComicDocument
from ui.render_worker import RenderJob


class PrintPreviewDialog(QDialog):
    """Anteprima di stampa a schermo intero con stima di peso e tempo."""

    def __init__(self, doc: ComicDocument, page_index: int, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.page_index = page_index
        self.setWindowTitle("Anteprima di stampa")
        self.resize(1100, 800)
        lay = QHBoxLayout(self)
        self.preview = QLabel("Preparazione anteprima…")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background: #2c2c2c; color: #dddddd;")
        self.preview.setMinimumSize(420, 520)
        # l'immagine si adatta all'area disponibile invece di imporre la dimensione
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self._last_image: QImage | None = None
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(80)
        self._resize_timer.timeout.connect(self._refresh_pixmap)
        lay.addWidget(self.preview, 1)

        side_widget = QWidget()
        side_widget.setMaximumWidth(420)
        side = QVBoxLayout(side_widget)
        side.setContentsMargins(0, 0, 0, 0)
        self.options_widget, self.opts_getter = self._build_options()
        side.addWidget(self.options_widget)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        side.addWidget(self.info)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        side.addWidget(self.progress)
        row = QHBoxLayout()
        self.btn_print = QPushButton("Stampa…")
        self.btn_print.clicked.connect(self._print)
        self.btn_pdf = QPushButton("Esporta PDF…")
        self.btn_pdf.clicked.connect(self._export_pdf)
        btn_img = QPushButton("Esporta pagina PNG…")
        btn_img.clicked.connect(self._export_png)
        btn_close = QPushButton("Chiudi")
        btn_close.clicked.connect(self.reject)
        row.addWidget(self.btn_print)
        row.addWidget(self.btn_pdf)
        row.addWidget(btn_img)
        row.addWidget(btn_close)
        side.addLayout(row)
        side.addStretch(1)
        lay.addWidget(side_widget)
        self._job: RenderJob | None = None
        self._load_preview()
        self._update_estimate()

    # ------------------------------------------------------------ opzioni
    def _build_options(self):
        box = QWidget()
        form = QFormLayout(box)
        self.dpi = QComboBox()
        for d in (150, 300, 600):
            self.dpi.addItem(f"{d} DPI", d)
        self.dpi.setCurrentIndex(1)
        form.addRow("Risoluzione", self.dpi)
        self.color = QComboBox()
        self.color.addItem("RGB (colore)", "rgb")
        self.color.addItem("Scala di grigi", "gray")
        self.color.addItem("CMYK (profilo di stampa)", "cmyk")
        form.addRow("Modalità colore", self.color)
        # profilo ICC per CMYK/grigio (cercato nel sistema e in assets/icc)
        from core import color as color_mod

        self.icc = QComboBox()
        self.icc.addItem("Automatico (primo disponibile)", "")
        for prof in color_mod.profiles_by_kind("cmyk") + color_mod.profiles_by_kind("gray"):
            self.icc.addItem(prof.describe(), prof.name)
        self.icc.setToolTip("Profilo ICC di destinazione per la stampa (es. FOGRA39 coated)")
        form.addRow("Profilo ICC", self.icc)
        self.icc_note = QLabel("")
        self.icc_note.setWordWrap(True)
        self.icc_note.setStyleSheet("color: #777; font-size: 11px;")
        form.addRow("", self.icc_note)
        self.quality = QSpinBox()
        self.quality.setRange(40, 100)
        self.quality.setValue(92)
        form.addRow("Qualità JPEG", self.quality)
        self.lossless = QCheckBox("Compressione senza perdita")
        form.addRow("", self.lossless)
        self.bleed = QCheckBox("Includi abbondanza (bleed)")
        self.bleed.setChecked(True)
        form.addRow("", self.bleed)
        self.crops = QCheckBox("Segni di taglio")
        self.crops.setChecked(True)
        form.addRow("", self.crops)
        self.selected_only = QCheckBox("Solo la pagina corrente")
        form.addRow("", self.selected_only)
        for w in (self.dpi, self.color, self.icc):
            w.currentIndexChanged.connect(self._update_estimate)
        for w in (self.quality, self.lossless, self.bleed, self.crops, self.selected_only):
            w.toggled.connect(self._update_estimate) if isinstance(w, QCheckBox) else w.valueChanged.connect(
                self._update_estimate
            )
        return box, self._options

    def _options(self) -> PdfOptions:
        pages = [self.page_index] if self.selected_only.isChecked() else None
        return PdfOptions(
            dpi=self.dpi.currentData(),
            include_bleed=self.bleed.isChecked(),
            crop_marks=self.crops.isChecked(),
            color_mode=self.color.currentData(),
            icc_profile=self.icc.currentData() or "",
            jpeg_quality=100 if self.lossless.isChecked() else self.quality.value(),
            lossless=self.lossless.isChecked(),
            pages=pages,
            title=self.doc.title,
            author=self.doc.author,
        )

    # ------------------------------------------------------------ stime
    def _update_estimate(self, *_args) -> None:
        opts = self._options()
        mode = self.color.currentData()
        if mode == "cmyk":
            from core import color as color_mod

            prof = color_mod.find_profile(opts.icc_profile, "cmyk")
            self.icc_note.setText(
                f"Foto convertite con «{prof.name}» (ICC) e riportate in RGB per il PDF: "
                "è una simulazione fedele della stampa (soft proof)."
                if prof
                else "Nessun profilo CMYK trovato: si usa una formula approssimata. "
                "Metti i .icc in assets/icc o imposta FUMETTO_ICC_DIRS."
            )
        elif mode == "gray":
            self.icc_note.setText("Per gli albi in bianco e nero conviene 600 DPI e compressione senza perdita.")
        else:
            self.icc_note.setText("")
        pages = opts.pages or list(range(len(self.doc.pages)))
        size_mb = estimate_pdf_size(self.doc, opts, pages)
        secs = estimate_time_seconds(self.doc, opts, pages)
        self.info.setText(
            f"Pagine: <b>{len(pages)}</b><br>"
            f"Risoluzione: <b>{opts.dpi} DPI</b><br>"
            f"Peso stimato: <b>{size_mb:.1f} MB</b><br>"
            f"Tempo stimato: <b>{secs:.0f} s</b><br><br>"
            f"Le foto vengono ricomposte all'originale; bordi, fumetti e testi restano vettoriali."
        )

    # ------------------------------------------------------------ anteprima
    def _load_preview(self) -> None:
        page = self.doc.pages[self.page_index]
        # anteprima rapida a 96 DPI con lo stesso renderer dell'export PNG
        from export.image_export import RenderOptions

        preview_opts = RenderOptions(
            dpi=96,
            include_bleed=self.bleed.isChecked(),
            crop_marks=self.crops.isChecked(),
            color_mode="rgb",
        )
        self._job = RenderJob(page, preview_opts)
        self._job.done.connect(self._remember_image)
        self._job.done.connect(self._on_preview)
        self._job.failed.connect(lambda m: self.preview.setText(f"Anteprima non disponibile:\n{m}"))
        self._job.start()

    def _remember_image(self, image: QImage) -> None:
        self._last_image = image

    def _on_preview(self, image: QImage) -> None:
        if image.isNull():
            return
        self._refresh_pixmap()

    def _refresh_pixmap(self) -> None:
        """Scala l'immagine dell'anteprima nell'area disponibile."""
        image = self._last_image
        if image is None or image.isNull():
            return
        area = self.preview.contentsRect().size()
        if area.width() < 20 or area.height() < 20:
            return
        # margine di sicurezza: la QLabel deve poter contenere l'intera pixmap
        area = area * 0.98
        pix = image.scaled(area, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(QPixmap.fromImage(pix))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # ri-adatta l'immagine all'area (con debounce: il resize genera molti eventi)
        if self._last_image is not None and not self._resize_timer.isActive():
            self._resize_timer.start()

    # ------------------------------------------------------------ export
    def _print(self) -> None:
        from ui.printing import print_document

        self.btn_print.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        try:
            if print_document(
                self.doc,
                self._options(),
                self,
                lambda fraction, message: self._progress(fraction, message),
            ):
                self.info.setText("Stampa inviata alla stampante.")
        except Exception as exc:
            QMessageBox.critical(self, "Errore di stampa", str(exc))
        finally:
            self.progress.setVisible(False)
            self.btn_print.setEnabled(True)

    def _export_pdf(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Esporta PDF", self.doc.title or "fumetto.pdf", "PDF (*.pdf)")
        if not path:
            return
        opts = self._options()
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.btn_pdf.setEnabled(False)
        try:
            export_pdf(self.doc, path, opts, lambda f, m: self._progress(f, m))
        except Exception as exc:  # pragma: no cover
            QMessageBox.critical(self, "Errore di esportazione", str(exc))
            return
        finally:
            self.btn_pdf.setEnabled(True)
            self.progress.setVisible(False)
        QMessageBox.information(self, "PDF esportato", f"File creato:\n{path}\n({os.path.getsize(path) / 1e6:.1f} MB)")

    def _export_png(self) -> None:
        from export.image_export import RenderOptions, export_page_image

        path, _ = QFileDialog.getSaveFileName(
            self, "Esporta pagina", f"pagina_{self.page_index + 1}.png", "Immagini (*.png *.jpg *.tif)"
        )
        if not path:
            return
        o = self._options()
        ro = RenderOptions(
            dpi=o.dpi,
            include_bleed=o.include_bleed,
            crop_marks=o.crop_marks,
            color_mode=o.color_mode,
            icc_profile=o.icc_profile,
            jpeg_quality=o.jpeg_quality,
        )
        self.progress.setVisible(True)
        try:
            export_page_image(self.doc.pages[self.page_index], path, ro, lambda f, m: self._progress(f, m))
        except Exception as exc:  # pragma: no cover
            QMessageBox.critical(self, "Errore", str(exc))
            return
        finally:
            self.progress.setVisible(False)
        QMessageBox.information(self, "Immagine esportata", f"File creato:\n{path}")

    def _progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(fraction * 100))
        self.progress.setFormat(message)
        QApplication.processEvents()
