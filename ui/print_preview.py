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
from ui.i18n import translate
from ui.render_worker import RenderJob


class PrintPreviewDialog(QDialog):
    """Anteprima di stampa a schermo intero con stima di peso e tempo."""

    def __init__(self, doc: ComicDocument, page_index: int, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.page_index = page_index
        self.setWindowTitle("Anteprima/Esporta")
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
        self._preview_revision = 0
        self._preview_pending = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self._load_preview)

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
        export_row = QHBoxLayout()
        self.btn_pdf = QPushButton("Esporta PDF…")
        self.btn_pdf.clicked.connect(self._export_pdf)
        self.btn_cbz = QPushButton("Esporta CBZ…")
        self.btn_cbz.clicked.connect(self._export_cbz)
        btn_img = QPushButton("Esporta pagina PNG…")
        btn_img.clicked.connect(self._export_png)
        for button in (self.btn_pdf, self.btn_cbz, btn_img):
            export_row.addWidget(button)
        row = QHBoxLayout()
        self.btn_print = QPushButton("Stampa…")
        self.btn_print.clicked.connect(self._print)
        btn_close = QPushButton("Chiudi")
        btn_close.clicked.connect(self.reject)
        row.addWidget(self.btn_print)
        row.addWidget(btn_close)
        side.addLayout(export_row)
        side.addLayout(row)
        side.addStretch(1)
        lay.addWidget(side_widget)
        self._job: RenderJob | None = None
        for control in (self.dpi, self.color, self.bleed, self.crops):
            signal = control.currentIndexChanged if isinstance(control, QComboBox) else control.toggled
            signal.connect(self._queue_preview)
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
        self.color.setProperty("i18nTranslateItems", True)
        self.color.addItem("RGB (colore)", "rgb")
        self.color.addItem("Scala di grigi", "gray")
        self.color.addItem("CMYK (profilo informativo)", "cmyk")
        form.addRow("Modalità colore", self.color)
        # profilo ICC per CMYK/grigio (cercato nel sistema e in assets/icc)
        from core import color as color_mod

        self.icc = QComboBox()
        self.icc.setProperty("i18nTranslateItems", True)
        self.icc.addItem("Automatico (primo disponibile)", "")
        for prof in color_mod.profiles_by_kind("cmyk") + color_mod.profiles_by_kind("gray"):
            self.icc.addItem(prof.describe(), prof.name)
        self.icc.setToolTip(
            "Profilo ICC di riferimento. Anteprima, PDF e stampa condividono il rendering RGB/scala di grigi."
        )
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
                f"Profilo selezionato: «{prof.name}». Anteprima, PDF e stampa usano la composizione RGB "
                "per mantenere la stessa resa visiva."
                if prof
                else "Anteprima, PDF e stampa usano la composizione RGB per mantenere la stessa resa visiva."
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
            f"Anteprima, PDF e stampa condividono la stessa composizione; il PDF è rasterizzato a {opts.dpi} DPI."
        )

    # ------------------------------------------------------------ anteprima
    def _queue_preview(self, *_args) -> None:
        self._preview_revision += 1
        self._preview_timer.start()

    def _load_preview(self) -> None:
        if self._job is not None:
            self._preview_pending = True
            return
        self._preview_pending = False
        page = self.doc.pages[self.page_index]
        from export.image_export import RenderOptions

        preview_opts = RenderOptions(
            dpi=min(300, int(self.dpi.currentData())),
            include_bleed=self.bleed.isChecked(),
            crop_marks=self.crops.isChecked(),
            color_mode="gray" if self.color.currentData() == "gray" else "rgb",
        )
        revision = self._preview_revision
        job = RenderJob(page, preview_opts, self)
        self._job = job
        job.done.connect(lambda image, version=revision: self._on_preview(image, version))
        job.failed.connect(lambda message, version=revision: self._on_preview_failed(message, version))
        job.finished.connect(lambda active_job=job, version=revision: self._preview_finished(active_job, version))
        job.start()

    def _on_preview(self, image: QImage, revision: int) -> None:
        if revision != self._preview_revision:
            return
        if image.isNull():
            return
        self._last_image = image
        self._refresh_pixmap()

    def _on_preview_failed(self, message: str, revision: int) -> None:
        if revision == self._preview_revision:
            self.preview.setText(f"Anteprima non disponibile:\n{message}")

    def _preview_finished(self, job: RenderJob, revision: int) -> None:
        if self._job is job:
            self._job = None
        job.deleteLater()
        if self._preview_pending or revision != self._preview_revision:
            self._preview_timer.stop()
            self._load_preview()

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
        from ui.export_dialogs import export_dialog_path, remember_export_path

        filename = self.doc.title or "fumetto.pdf"
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, translate("Esporta PDF"), export_dialog_path(filename), "PDF (*.pdf)"
        )
        if not path:
            return
        remember_export_path(path)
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

    def _export_cbz(self) -> None:
        from export.cbz_export import CBZOptions, export_cbz
        from ui.export_dialogs import export_dialog_path, remember_export_path

        filename = self.doc.title or "fumetto.cbz"
        if not filename.lower().endswith(".cbz"):
            filename += ".cbz"
        path, _ = QFileDialog.getSaveFileName(
            self, translate("Esporta CBZ"), export_dialog_path(filename), "Comic Book Archive (*.cbz)"
        )
        if not path:
            return
        if not path.lower().endswith(".cbz"):
            path += ".cbz"
        remember_export_path(path)
        pdf_options = self._options()
        options = CBZOptions(
            dpi=pdf_options.dpi,
            color_mode=pdf_options.color_mode,
            jpeg_quality=pdf_options.jpeg_quality,
            lossless=pdf_options.lossless,
            pages=pdf_options.pages,
        )
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.btn_cbz.setEnabled(False)
        try:
            export_cbz(self.doc, path, options, lambda f, m: self._progress(f, m))
        except Exception as exc:  # pragma: no cover
            QMessageBox.critical(self, "Errore di esportazione", str(exc))
            return
        finally:
            self.btn_cbz.setEnabled(True)
            self.progress.setVisible(False)
        QMessageBox.information(
            self,
            "CBZ esportato",
            f"File creato:\n{path}\n({os.path.getsize(path) / 1e6:.1f} MB)",
        )

    def _export_png(self) -> None:
        from export.image_export import RenderOptions, export_page_image
        from ui.export_dialogs import export_dialog_path, remember_export_path

        path, _ = QFileDialog.getSaveFileName(
            self,
            translate("Esporta pagina"),
            export_dialog_path(f"pagina_{self.page_index + 1}.png"),
            translate("Immagini (*.png *.jpg *.tif)"),
        )
        if not path:
            return
        remember_export_path(path)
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
