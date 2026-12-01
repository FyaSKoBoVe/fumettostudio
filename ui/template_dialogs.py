"""Dialoghi per i template personalizzati: salva layout, gestisci libreria.

* ``SaveTemplateDialog`` — salva le vignette della pagina corrente come template
  con un nome (opzioni: includere il titolo, sostituire un template esistente).
* ``TemplateManagerDialog`` — elenco dei template (predefiniti e personalizzati)
  con rinomina, duplica, elimina, importa/esporta file ``.fumtpl``.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from core.templates import PageTemplate, TemplateLibrary, template_from_page, template_sort_key
from models.document import Page
from ui.i18n import translate

TEMPLATE_SUFFIX = ".fumtpl"


def template_thumbnail(template: PageTemplate, width: int = 120, ratio: float = 1.414) -> QPixmap:
    """Anteprima schematica di un template (vignette e titolo)."""
    h = int(width * ratio)
    pix = QPixmap(width, h)
    pix.fill(QColor("#ffffff"))
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    if template.title.enabled:
        p.setBrush(QColor("#ffd400"))
        p.setPen(Qt.NoPen)
        p.drawRect(
            int(template.title.x * width),
            int(template.title.y * h),
            int(template.title.w * width),
            max(2, int(template.title.h * h)),
        )
    for spec in template.panels:
        p.setBrush(QColor("#e9edf2"))
        p.setPen(QPen(QColor("#3a3f46"), 1))
        x, y, panel_w, panel_h = spec.x * width, spec.y * h, spec.w * width, spec.h * h
        if spec.polygon:
            p.drawPolygon(
                QPolygonF([QPointF(x + px * panel_w, y + py * panel_h) for px, py in spec.polygon])
            )
        elif (
            abs(spec.skew) > 1e-4
            or abs(spec.skew_top or 0.0) > 1e-4
            or abs(spec.skew_bottom or 0.0) > 1e-4
        ):
            skew_top = spec.skew_top if spec.skew_top is not None else spec.skew
            skew_bottom = spec.skew_bottom if spec.skew_bottom is not None else -spec.skew
            p.drawPolygon(
                QPolygonF(
                    [
                        QPointF(x + skew_top * panel_w, y),
                        QPointF(x + panel_w + skew_top * panel_w, y),
                        QPointF(x + panel_w + skew_bottom * panel_w, y + panel_h),
                        QPointF(x + skew_bottom * panel_w, y + panel_h),
                    ]
                )
            )
        else:
            p.drawRect(int(x), int(y), int(panel_w), int(panel_h))
    p.end()
    return pix


class SaveTemplateDialog(QDialog):
    """Salva il layout della pagina corrente come template con nome."""

    def __init__(self, page: Page, lib: TemplateLibrary, parent=None) -> None:
        super().__init__(parent)
        self.page = page
        self.lib = lib
        self.setWindowTitle("Salva layout come template")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.addWidget(
            QLabel(
                "Il layout delle vignette della pagina corrente viene salvato come template "
                "riutilizzabile (si adatta a qualsiasi formato di pagina)."
            )
        )
        form = QFormLayout()
        self.name = QLineEdit(f"Layout pagina {len(page.panels)} vignette")
        self.name.selectAll()
        form.addRow("Nome template", self.name)
        self.include_title = QCheckBox("Includi il titolo/banner della pagina")
        self.include_title.setChecked(page.title.enabled)
        form.addRow("", self.include_title)
        self.overwrite = QCheckBox("Sostituisci se esiste un template con lo stesso nome")
        form.addRow("", self.overwrite)
        lay.addLayout(form)
        self.info = QLabel("")
        self.info.setStyleSheet("color: #777;")
        lay.addWidget(self.info)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.name.textChanged.connect(self._refresh_info)
        self._refresh_info()
        self._template: PageTemplate | None = None

    def _refresh_info(self) -> None:
        existing = self.lib.find_by_name(self.name.text())
        if existing is not None and not existing.builtin:
            self.info.setText(f"Esiste già «{existing.name}»: spunta «Sostituisci» per aggiornarlo.")
        elif existing is not None and existing.builtin:
            self.info.setText("Attenzione: il nome coincide con un template predefinito (non sovrascrivibile).")
        else:
            self.info.setText(f"{len(self.page.panels)} vignette saranno salvate.")

    def _save(self) -> None:
        name = self.name.text().strip()
        if not name:
            QMessageBox.warning(self, "Nome mancante", "Dai un nome al template.")
            return
        if len(self.page.panels) == 0:
            QMessageBox.warning(self, "Pagina vuota", "La pagina non ha vignette da salvare.")
            return
        existing = self.lib.find_by_name(name)
        if existing is not None and existing.builtin:
            QMessageBox.warning(self, "Nome riservato", "Scegli un nome diverso da quello dei template predefiniti.")
            return
        tpl = template_from_page(self.page, name, include_title=self.include_title.isChecked())
        try:
            self._template = self.lib.add(tpl, overwrite=self.overwrite.isChecked())
        except ValueError as exc:
            QMessageBox.warning(self, "Template esistente", str(exc))
            return
        self.accept()

    def template(self) -> PageTemplate | None:
        """Il template creato (dopo ``accept``)."""
        return self._template


class TemplateManagerDialog(QDialog):
    """Gestione della libreria dei template (rinomina, duplica, elimina, importa/esporta)."""

    def __init__(self, lib: TemplateLibrary, parent=None) -> None:
        super().__init__(parent)
        self.lib = lib
        self.setWindowTitle("Gestione template")
        self.resize(720, 520)
        lay = QHBoxLayout(self)
        self.list = QListWidget()
        self.list.setIconSize(self.list.iconSize() * 1.6)
        self.list.currentRowChanged.connect(self._show_preview)
        lay.addWidget(self.list, 3)

        side = QVBoxLayout()
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(200, 280)
        self.preview.setStyleSheet("background: #f0f0f0; border: 1px solid #ccc;")
        side.addWidget(self.preview)
        self.details = QLabel("")
        self.details.setWordWrap(True)
        side.addWidget(self.details)
        for text, slot in (
            ("Rinomina…", self._rename),
            ("Duplica", self._duplicate),
            ("Elimina", self._delete),
            ("Esporta file…", self._export),
            ("Importa file…", self._import),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            side.addWidget(b)
        side.addStretch(1)
        close = QPushButton("Chiudi")
        close.clicked.connect(self.accept)
        side.addWidget(close)
        lay.addLayout(side, 2)
        self.refresh()

    # ------------------------------------------------------------------
    def refresh(self, select_id: str | None = None) -> None:
        self.list.clear()
        for tpl in sorted(self.lib.all(), key=template_sort_key):
            item = QListWidgetItem(template_thumbnail(tpl, 110), tpl.name)
            item.setData(Qt.UserRole, tpl.id)
            item.setToolTip("Predefinito" if tpl.builtin else "Personalizzato")
            self.list.addItem(item)
        if select_id:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) == select_id:
                    self.list.setCurrentRow(i)
                    break
        if self.list.count():
            self.list.setCurrentRow(max(0, self.list.currentRow()))

    def _current(self) -> PageTemplate | None:
        item = self.list.currentItem()
        if item is None:
            return None
        return self.lib.get(item.data(Qt.UserRole))

    def _show_preview(self, _row: int) -> None:
        tpl = self._current()
        if tpl is None:
            self.preview.clear()
            self.details.setText("")
            return
        self.preview.setPixmap(template_thumbnail(tpl, 190))
        kind = "predefinito" if tpl.builtin else "personalizzato"
        self.details.setText(
            f"<b>{tpl.name}</b><br>{kind} · {len(tpl.panels)} vignette"
            f"{' · con titolo' if tpl.title.enabled else ''}<br><i>{tpl.description}</i>"
        )

    def _rename(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        if tpl.builtin:
            QMessageBox.information(
                self, "Template predefinito", "I template predefiniti non si rinominano: puoi duplicarli."
            )
            return
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "Rinomina template", "Nuovo nome:", text=tpl.name)
        if ok and name.strip():
            self.lib.rename(tpl.id, name)
            self.refresh(tpl.id)

    def _duplicate(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        clone = self.lib.duplicate(tpl.id)
        self.refresh(clone.id)

    def _delete(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        if tpl.builtin:
            QMessageBox.information(self, "Template predefinito", "I template predefiniti non si eliminano.")
            return
        reply = QMessageBox.question(self, "Elimina template", f"Eliminare «{tpl.name}»?")
        if reply == QMessageBox.Yes:
            self.lib.remove(tpl.id)
            self.refresh()

    def _export(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate("Esporta template"),
            f"{tpl.name}{TEMPLATE_SUFFIX}",
            translate(f"Template Fumetto (*{TEMPLATE_SUFFIX})"),
        )
        if path:
            self.lib.export_file(tpl.id, path)
            QMessageBox.information(self, "Template esportato", path)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            translate("Importa template"),
            "",
            translate(f"Template Fumetto (*{TEMPLATE_SUFFIX} *.json)"),
        )
        if not path:
            return
        try:
            imported = self.lib.import_file(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Importazione non riuscita", str(exc))
            return
        self.refresh(imported[0].id if imported else None)
        QMessageBox.information(self, "Template importati", f"{len(imported)} template importati.")
