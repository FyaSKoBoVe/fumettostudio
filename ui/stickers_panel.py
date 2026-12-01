"""Galleria degli sticker inclusi nell'applicazione."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.stickers import list_sticker_categories, load_sticker_image, sticker_paths
from models.document import Sticker
from ui.i18n import translate


class StickersPanel(QWidget):
    """Selezione del foglio sticker e inserimento con doppio clic."""

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Label per la combo box
        self.lbl_category = QLabel("Categoria stickers:", self)
        layout.addWidget(self.lbl_category)

        # Combo box dei fogli (popolata dinamicamente)
        self.sheet_combo = QComboBox(self)
        self.sheet_combo.setObjectName("sticker_sheet_combo")
        self.sheet_combo.setMinimumHeight(36)
        self.sheet_combo.setStyleSheet("""
            QComboBox {
                font-size: 14px;
                padding: 6px 12px;
            }
            QComboBox QAbstractItemView {
                font-size: 14px;
                padding: 4px;
            }
        """)
        self._populate_sheets()
        self.sheet_combo.currentIndexChanged.connect(self._load_sheet)
        layout.addWidget(self.sheet_combo)

        # Pulsante: nuova categoria
        self.btn_new_category = QPushButton("+ Nuova categoria", self)
        self.btn_new_category.clicked.connect(self._new_category)
        layout.addWidget(self.btn_new_category)

        # Pulsante: aggiungi sticker
        self.btn_add_sticker = QPushButton("Aggiungi sticker", self)
        self.btn_add_sticker.clicked.connect(self._add_sticker)
        layout.addWidget(self.btn_add_sticker)

        # Pulsanti azione per categoria e sticker selezionati
        actions_row = QHBoxLayout()
        self.btn_delete_category = QPushButton("🗑 Elimina categoria", self)
        self.btn_delete_category.setToolTip("Elimina la categoria selezionata con doppia conferma")
        self.btn_delete_category.clicked.connect(self._delete_category)
        self.btn_delete_category.setStyleSheet("color: #cc3333;")
        actions_row.addWidget(self.btn_delete_category)

        self.btn_delete_stickers = QPushButton("🗑 Elimina sticker selezionati", self)
        self.btn_delete_stickers.setToolTip("Elimina gli sticker selezionati con doppia conferma")
        self.btn_delete_stickers.clicked.connect(self._delete_selected_stickers)
        self.btn_delete_stickers.setStyleSheet("color: #cc3333;")
        actions_row.addWidget(self.btn_delete_stickers)
        layout.addLayout(actions_row)

        # Lista degli stickers (con selezione multipla)
        self.sticker_list = QListWidget(self)
        self.sticker_list.setObjectName("sticker_preview_list")
        self.sticker_list.setViewMode(QListView.IconMode)
        self.sticker_list.setResizeMode(QListView.Adjust)
        self.sticker_list.setMovement(QListView.Static)
        self.sticker_list.setIconSize(QSize(88, 68))
        self.sticker_list.setGridSize(QSize(112, 96))
        self.sticker_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.sticker_list.itemDoubleClicked.connect(self._insert_sticker)
        layout.addWidget(self.sticker_list, 1)

        self._load_sheet(0)

    # -----------------------------------------------------------------
    # Popola la combo box con le categorie presenti su disco
    # -----------------------------------------------------------------
    def _populate_sheets(self) -> None:
        self.sheet_combo.clear()
        for cat in list_sticker_categories():
            self.sheet_combo.addItem(cat, cat)

    # -----------------------------------------------------------------
    # Carica le miniature della categoria selezionata
    # -----------------------------------------------------------------
    def _load_sheet(self, _index: int) -> None:
        sheet_name = self.sheet_combo.currentData()
        self.sticker_list.clear()
        for index, image_path in enumerate(sticker_paths(sheet_name), start=1):
            image = load_sticker_image(image_path)
            pixmap = QPixmap.fromImage(image).scaled(
                self.sticker_list.iconSize(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            item = QListWidgetItem(QIcon(pixmap), f"{index:02d}")
            item.setData(Qt.UserRole, image_path)
            item.setToolTip(f"{sheet_name} — sticker {index}")
            self.sticker_list.addItem(item)

    # -----------------------------------------------------------------
    # Inserimento sticker con doppio clic (stesso codice di prima)
    # -----------------------------------------------------------------
    def _insert_sticker(self, item: QListWidgetItem) -> None:
        image_path = item.data(Qt.UserRole)
        image = load_sticker_image(image_path)
        content = self.controller.page.settings.content_rect()
        width = min(45.0, content.w)
        height = width * image.height() / image.width()
        if height > 45.0:
            width *= 45.0 / height
            height = 45.0
        sticker = Sticker(
            image_path=image_path,
            x=content.center[0] - width / 2.0,
            y=content.center[1] - height / 2.0,
            w=width,
            h=height,
            z=self.controller.page.next_z(self.controller.page.stickers),
        )
        self.controller.add_element(sticker, "Inserisci sticker", select=True)

    # -----------------------------------------------------------------
    # Cancellazione singolo sticker con doppio “Yes”
    # -----------------------------------------------------------------
    def _delete_sticker_from_list(self, item: QListWidgetItem) -> None:
        image_path = item.data(Qt.UserRole)
        reply = QMessageBox.question(
            self, "Conferma cancellazione",
            "Vuoi davvero cancellare questo sticker?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        reply2 = QMessageBox.question(
            self, "Conferma definitiva",
            "Sei sicuro di voler eliminare definitivamente questo sticker?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply2 != QMessageBox.Yes:
            return
        sheet_name = self.sheet_combo.currentData()
        if not sheet_name:
            return
        cat_dir = Path(f"/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/stickers/{sheet_name}")
        file_path = cat_dir / Path(image_path).name
        if file_path.is_file():
            file_path.unlink()
        self._load_sheet(self.sheet_combo.currentIndex())

    # -----------------------------------------------------------------
    # Cancellazione categoria con doppio “Yes”
    # -----------------------------------------------------------------
    def _delete_category(self) -> None:
        sheet_name = self.sheet_combo.currentData()
        if not sheet_name:
            return
        reply = QMessageBox.question(
            self, "Conferma cancellazione categoria",
            f"Vuoi davvero eliminare la categoria '{sheet_name}' e tutti gli stickers in essa contenuti?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        reply2 = QMessageBox.question(
            self, "Conferma definitiva",
            f"Sei sicuro di voler eliminare definitivamente la categoria '{sheet_name}'?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply2 != QMessageBox.Yes:
            return
        cat_dir = Path(f"/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/stickers/{sheet_name}")
        try:
            shutil.rmtree(cat_dir)
        except Exception as e:
            QMessageBox.critical(self, "Errore", f"Impossibile eliminare la categoria:\n{e}")
            return
        self._populate_sheets()
        if self.sheet_combo.count() > 0:
            self.sheet_combo.setCurrentIndex(0)
            self._load_sheet(0)
        else:
            self.sticker_list.clear()

    # -----------------------------------------------------------------
    # Cancellazione multipla sticker selezionati con doppio “Yes”
    # -----------------------------------------------------------------
    def _delete_selected_stickers(self) -> None:
        selected_items = self.sticker_list.selectedItems()
        if not selected_items:
            QMessageBox.information(self, "Nessuna selezione", "Seleziona almeno uno sticker da eliminare.")
            return
        sheet_name = self.sheet_combo.currentData()
        if not sheet_name:
            return
        count = len(selected_items)
        reply = QMessageBox.question(
            self, "Conferma cancellazione sticker",
            f"Vuoi davvero eliminare {count} sticker selezionato{'i' if count > 1 else 'o'}?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        reply2 = QMessageBox.question(
            self, "Conferma definitiva",
            f"Sei sicuro di voler eliminare definitivamente {count} sticker selezionato{'i' if count > 1 else 'o'}?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply2 != QMessageBox.Yes:
            return
        cat_dir = Path(f"/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/stickers/{sheet_name}")
        deleted = 0
        for item in selected_items:
            image_path = item.data(Qt.UserRole)
            file_path = cat_dir / Path(image_path).name
            if file_path.is_file():
                try:
                    file_path.unlink()
                    deleted += 1
                except Exception as e:
                    QMessageBox.critical(self, "Errore", f"Impossibile eliminare {file_path.name}:\n{e}")
        if deleted:
            self._load_sheet(self.sheet_combo.currentIndex())
            QMessageBox.information(self, "Completato", f"Eliminati {deleted} sticker.")

    # -----------------------------------------------------------------
    # Aggiunge una nuova categoria (InputDialog)
    # -----------------------------------------------------------------
    def _new_category(self) -> None:
        ok, ok_pressed = QInputDialog.getText(
            self, "Nuova categoria", "Nome della nuova categoria:"
        )
        if not ok_pressed or not ok or not ok.strip():
            return
        name = ok.strip()
        if name in list_sticker_categories():
            QMessageBox.warning(self, "Errore", f"La categoria '{name}' esiste già.")
            return
        if "/" in name or "\\" in name:
            QMessageBox.warning(self, "Errore", "Il nome non può contenere '/' o '\\'.")
            return
        cat_dir = Path(f"/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/stickers/{name}")
        try:
            cat_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            QMessageBox.warning(self, "Errore", "Impossibile creare la categoria.")
            return
        except Exception as e:
            QMessageBox.critical(self, "Errore", f"Impossibile creare la categoria: {e}")
            return
        self._populate_sheets()
        idx = self.sheet_combo.findText(name)
        if idx >= 0:
            self.sheet_combo.setCurrentIndex(idx)
            self._load_sheet(idx)

    # -----------------------------------------------------------------
    # Aggiunge uno o più stickers dal file system alla categoria selezionata
    # -----------------------------------------------------------------
    def _add_sticker(self) -> None:
        sheet_name = self.sheet_combo.currentData()
        if not sheet_name:
            QMessageBox.warning(self, "Nessuna categoria", "Seleziona una categoria prima di aggiungere uno sticker.")
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            translate("Seleziona immagini dello sticker"),
            "",
            translate("Immagini (*.png *.jpg *.jpeg *.bmp);;Tutte le foto (*.*)"),
        )
        if not files:
            return
        sheet_dir = Path(f"/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/stickers/{sheet_name}")
        for src in files:
            try:
                dst = sheet_dir / Path(src).name
                if dst.is_file():
                    stem = Path(src).stem
                    suffix = Path(src).suffix
                    counter = 1
                    while (sheet_dir / f"{stem}_{counter}{suffix}").is_file():
                        counter += 1
                    dst = sheet_dir / f"{stem}_{counter}{suffix}"
                shutil.copy2(src, dst)
            except Exception as e:
                QMessageBox.critical(self, "Errore", f"Impossibile copiare {src}:\n{e}")
        self._load_sheet(self.sheet_combo.currentIndex())

    # -----------------------------------------------------------------
    # Refresh dell’intero pannello (può essere chiamato esternamente)
    # -----------------------------------------------------------------
    def refresh(self) -> None:
        self._populate_sheets()
        current = self.sheet_combo.currentText()
        if current and self.sheet_combo.count() > 0:
            idx = self.sheet_combo.findText(current)
            if idx >= 0:
                self.sheet_combo.setCurrentIndex(idx)
        self._load_sheet(self.sheet_combo.currentIndex())
